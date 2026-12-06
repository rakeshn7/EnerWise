import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.rbc import RuleBasedController
from app.core.config import get_settings
from app.core.logging import logger
from app.core.security import hash_password, utc_now
from app.forecasting.forecaster import EnergyDemandForecaster
from app.models.building import Building, BuildingSettings, BuildingZone
from app.models.energy import (
    ElectricityTariff,
    EnergyConsumptionRecord,
    EnergyForecast,
)
from app.models.operations import (
    HVACControlAction,
    OptimizationRun,
    SimulationSession,
    SystemAlert,
)
from app.models.telemetry import OccupancyRecord, SensorReading, WeatherRecord
from app.models.user import User
from app.optimization.mpc import ModelPredictiveController
from app.services.calculations import (
    compute_co2_emissions_kg,
    compute_energy_cost,
    compute_energy_kwh,
    select_tou_tariff,
)
from app.simulation.engine import ThermalRCBuildingSimulator, simulate_thermal_step
from app.simulation.interface import SimulationAction, SimulationObservation


DEFAULT_AIRPORT_ZONES = [
    ("Main Terminal Concourse", "T1-CONC", "terminal_concourse", 1600, 18000.0, 21.0, 24.5, 35.0),
    ("Security Screening Hall", "T1-SEC", "security_checkpoint", 900, 8500.0, 20.5, 23.5, 45.0),
    ("Departure Gates A1-A18", "T1-GATE", "boarding_gates", 1100, 14500.0, 21.0, 24.5, 35.0),
    ("Baggage Claim & Customs", "T1-BAG", "baggage_claim", 600, 7000.0, 21.5, 25.0, 30.0),
]

DEFAULT_HOTEL_ZONES = [
    ("Guest Rooms Wing", "HT-ROOM", "guest_rooms", 420, 10500.0, 21.0, 24.0, 30.0),
    ("Grand Atrium Lobby", "HT-LOBBY", "lobby", 160, 2800.0, 21.0, 24.5, 35.0),
    ("All-Day Dining Restaurant", "HT-REST", "restaurant", 140, 2200.0, 20.5, 23.5, 45.0),
    ("Executive Conference Center", "HT-CONF", "conference_rooms", 130, 3000.0, 21.0, 24.0, 40.0),
]


def _build_zone_specs_from_templates(building: Building) -> List[tuple]:
    zone_templates = (
        DEFAULT_AIRPORT_ZONES if building.building_type == "airport" else DEFAULT_HOTEL_ZONES
    )
    count = max(1, building.num_zones)
    selected_tpls = [zone_templates[idx % len(zone_templates)] for idx in range(count)]
    tpl_cap_total = max(1, sum(int(tpl[3]) for tpl in selected_tpls))
    tpl_area_total = max(1.0, sum(float(tpl[4]) for tpl in selected_tpls))
    default_temp_min = 21.0
    default_temp_max = 24.5 if building.building_type == "airport" else 24.0
    default_vent_min = 35.0 if building.building_type == "airport" else 30.0

    caps = [
        max(10, int(round(building.capacity * (int(tpl[3]) / tpl_cap_total))))
        for tpl in selected_tpls
    ]
    if building.capacity >= count * 10:
        caps[0] = max(10, caps[0] + (int(building.capacity) - sum(caps)))

    areas = [
        round(building.floor_area_sqm * (float(tpl[4]) / tpl_area_total), 1)
        for tpl in selected_tpls
    ]
    if areas:
        areas[0] = round(max(10.0, areas[0] + (float(building.floor_area_sqm) - sum(areas))), 1)

    temp_min_shift = float(building.comfort_temp_min_c) - default_temp_min
    temp_max_shift = float(building.comfort_temp_max_c) - default_temp_max
    vent_shift = float(building.min_ventilation_pct) - default_vent_min

    specs = []
    for idx, tpl in enumerate(selected_tpls):
        suffix = f"-{idx + 1}" if idx >= len(zone_templates) else ""
        t_min = round(max(16.0, min(26.0, float(tpl[5]) + temp_min_shift)), 1)
        t_max = round(max(t_min + 1.0, min(29.0, float(tpl[6]) + temp_max_shift)), 1)
        v_min = round(max(15.0, min(90.0, float(tpl[7]) + vent_shift)), 1)
        specs.append(
            (
                f"{tpl[0]}{suffix}",
                f"{tpl[1]}{suffix}",
                tpl[2],
                caps[idx],
                areas[idx],
                t_min,
                t_max,
                v_min,
            )
        )
    return specs


def create_default_zones_and_settings(db: Session, building: Building) -> BuildingSettings:
    for name, zone_code, zone_type, cap, area, t_min, t_max, v_min in _build_zone_specs_from_templates(
        building
    ):
        db.add(
            BuildingZone(
                building_id=building.id,
                name=name,
                zone_code=zone_code,
                zone_type=zone_type,
                capacity=cap,
                floor_area_sqm=area,
                target_temp_min_c=t_min,
                target_temp_max_c=t_max,
                min_ventilation_pct=v_min,
            )
        )

    settings = BuildingSettings(
        building_id=building.id,
        temp_min_c=building.comfort_temp_min_c,
        temp_max_c=building.comfort_temp_max_c,
        humidity_min_pct=35.0,
        humidity_max_pct=60.0,
        ventilation_min_pct=building.min_ventilation_pct,
        hvac_min_setpoint_c=18.0,
        hvac_max_setpoint_c=27.0,
        hvac_max_power_kw=building.hvac_capacity_kw,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.25,
        off_peak_tariff_per_kwh=0.11,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="MPC",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
        high_demand_threshold_kw=round(building.hvac_capacity_kw * 0.85 + building.base_load_kw, 1),
    )
    db.add(settings)

    tariffs = [
        ElectricityTariff(
            building_id=building.id,
            name="Night Off-Peak Tariff",
            period_type="off_peak",
            start_hour=22,
            end_hour=6,
            rate_per_kwh=0.11,
        ),
        ElectricityTariff(
            building_id=building.id,
            name="Standard Mid-Peak Tariff",
            period_type="mid_peak",
            start_hour=6,
            end_hour=14,
            rate_per_kwh=0.16,
        ),
        ElectricityTariff(
            building_id=building.id,
            name="Afternoon On-Peak Tariff",
            period_type="on_peak",
            start_hour=14,
            end_hour=21,
            rate_per_kwh=0.25,
        ),
    ]
    db.add_all(tariffs)
    db.flush()
    return settings


def populate_initial_building_history(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    hours: int = 72,
    seed: int = 42,
) -> None:
    """Populate reproducible hourly history using MPC vs RBC counterfactual simulation."""
    existing = db.scalar(
        select(SensorReading.id).where(SensorReading.building_id == building.id).limit(1)
    )
    if existing is not None:
        return

    end_time = utc_now().replace(minute=0, second=0, microsecond=0)
    start_time = end_time - timedelta(hours=hours)

    sim = ThermalRCBuildingSimulator(building, settings)
    sim.reset(seed=seed, start_time=start_time)

    rbc = RuleBasedController(building, settings)
    mpc = ModelPredictiveController(building, settings)

    rbc_temp = round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
    rbc_sp = rbc_temp
    history_obs: List[SimulationObservation] = []

    for step_idx in range(hours):
        current_time = start_time + timedelta(hours=step_idx)
        disturbances = sim.predict_disturbances(current_time, 6)
        current_indoor = sim._indoor_temp_c

        if step_idx % 3 == 0:
            mpc_res = mpc.optimize(
                current_indoor_temp_c=current_indoor,
                current_setpoint_c=rbc_sp,
                disturbances=disturbances,
            )
            chosen_sp = mpc_res.recommended_setpoint_c
            chosen_vent = mpc_res.ventilation_pct
        else:
            # Smooth continuation using MPC's near-term setpoint preference
            d0 = disturbances[0]
            cap = max(1, int(building.capacity))
            occ_ratio = d0.occupancy_count / cap
            if d0.tariff_per_kwh >= settings.peak_tariff_per_kwh - 0.01:
                chosen_sp = min(settings.temp_max_c, settings.temp_max_c - 0.15)
            elif occ_ratio < 0.25:
                chosen_sp = min(settings.temp_max_c, settings.temp_max_c - 0.25)
            else:
                chosen_sp = round((settings.temp_min_c + settings.temp_max_c) / 2.0 + 0.35, 2)
            chosen_vent = round(
                min(100.0, max(settings.ventilation_min_pct, settings.ventilation_min_pct + 35.0 * occ_ratio)),
                1,
            )

        step_res = sim.step(SimulationAction(setpoint_c=chosen_sp, ventilation_pct=chosen_vent))
        obs = step_res.observation
        history_obs.append(obs)

        # Counterfactual RBC simulation on the exact same outdoor/occupancy disturbance
        rbc_dec = rbc.decide(
            indoor_temp_c=rbc_temp,
            outdoor_temp_c=obs.outdoor_temp_c,
            occupancy_count=obs.occupancy_count,
            hour_of_day=obs.recorded_at.hour,
            tariff_per_kwh=obs.tariff_per_kwh,
            current_setpoint_c=rbc_sp,
        )
        rbc_next_temp, _, _, rbc_total_kw, _ = simulate_thermal_step(
            indoor_temp_c=rbc_temp,
            outdoor_temp_c=obs.outdoor_temp_c,
            setpoint_c=rbc_dec.applied_setpoint_c,
            ventilation_pct=rbc_dec.ventilation_pct,
            occupancy_count=obs.occupancy_count,
            building=building,
            settings=settings,
            is_operating=obs.is_operating,
            dt_hours=1.0,
        )
        rbc_temp = rbc_next_temp
        rbc_sp = rbc_dec.applied_setpoint_c

        energy_kwh = compute_energy_kwh(obs.total_power_kw, 60)
        energy_cost = compute_energy_cost(energy_kwh, obs.tariff_per_kwh)
        co2_kg = compute_co2_emissions_kg(
            energy_kwh, settings.grid_emission_factor_kg_per_kwh
        )

        rbc_energy_kwh = compute_energy_kwh(rbc_total_kw, 60)
        rbc_cost = compute_energy_cost(rbc_energy_kwh, obs.tariff_per_kwh)
        rbc_co2 = compute_co2_emissions_kg(
            rbc_energy_kwh, settings.grid_emission_factor_kg_per_kwh
        )

        db.add(
            SensorReading(
                building_id=building.id,
                zone_key="building",
                recorded_at=obs.recorded_at,
                indoor_temp_c=obs.indoor_temp_c,
                outdoor_temp_c=obs.outdoor_temp_c,
                humidity_pct=obs.humidity_pct,
                co2_ppm=obs.co2_ppm,
                occupancy_count=obs.occupancy_count,
                hvac_setpoint_c=obs.hvac_setpoint_c,
                hvac_status=obs.hvac_status,
                hvac_power_kw=obs.hvac_power_kw,
                total_power_kw=obs.total_power_kw,
                tariff_per_kwh=obs.tariff_per_kwh,
                is_simulated=True,
            )
        )
        db.add(
            OccupancyRecord(
                building_id=building.id,
                recorded_at=obs.recorded_at,
                occupancy_count=obs.occupancy_count,
                occupancy_ratio=round(obs.occupancy_count / max(1, building.capacity), 3),
                event_type=step_res.event_type,
                event_label=step_res.event_label,
                is_forecast=False,
                is_simulated=True,
            )
        )
        db.add(
            WeatherRecord(
                building_id=building.id,
                recorded_at=obs.recorded_at,
                outdoor_temp_c=obs.outdoor_temp_c,
                humidity_pct=obs.humidity_pct,
                is_forecast=False,
                is_simulated=True,
            )
        )
        db.add(
            EnergyConsumptionRecord(
                building_id=building.id,
                recorded_at=obs.recorded_at,
                interval_minutes=60,
                power_kw=obs.total_power_kw,
                energy_kwh=energy_kwh,
                hvac_power_kw=obs.hvac_power_kw,
                non_hvac_power_kw=obs.non_hvac_power_kw,
                tariff_per_kwh=obs.tariff_per_kwh,
                energy_cost=energy_cost,
                grid_emission_factor=settings.grid_emission_factor_kg_per_kwh,
                co2_emissions_kg=co2_kg,
                controller_mode="MPC",
                baseline_rbc_energy_kwh=rbc_energy_kwh,
                baseline_rbc_cost=rbc_cost,
                baseline_rbc_co2_kg=rbc_co2,
                is_simulated=True,
            )
        )

    # Create initial simulation session (stopped, ready to start on Live Monitoring)
    last_obs = history_obs[-1]
    db.add(
        SimulationSession(
            building_id=building.id,
            status="stopped",
            speed_multiplier=1.0,
            seed=seed,
            current_sim_time=last_obs.recorded_at,
            current_indoor_temp_c=last_obs.indoor_temp_c,
            current_setpoint_c=last_obs.hvac_setpoint_c,
            step_count=hours,
        )
    )

    # Run an initial forecast & MPC optimization so Dashboard & pages have real stored results
    forecaster = EnergyDemandForecaster(building, settings)
    fc_out = forecaster.forecast(history_obs, horizon_hours=12)
    batch_id = str(uuid.uuid4())
    for pt in fc_out.points:
        db.add(
            EnergyForecast(
                building_id=building.id,
                run_batch_id=batch_id,
                horizon_hours=fc_out.horizon_hours,
                model_name=fc_out.model_name,
                generated_at=utc_now(),
                target_timestamp=pt.target_timestamp,
                predicted_kw=pt.predicted_kw,
                lower_bound_kw=pt.lower_bound_kw,
                upper_bound_kw=pt.upper_bound_kw,
                predicted_outdoor_temp_c=pt.predicted_outdoor_temp_c,
                predicted_occupancy=pt.predicted_occupancy,
                tariff_per_kwh=pt.tariff_per_kwh,
                mae_kw=fc_out.mae_kw,
                rmse_kw=fc_out.rmse_kw,
                mape_pct=fc_out.mape_pct,
            )
        )

    disturbances = sim.predict_disturbances(last_obs.recorded_at, settings.mpc_horizon_hours)
    opt_res = mpc.optimize(
        current_indoor_temp_c=last_obs.indoor_temp_c,
        current_setpoint_c=last_obs.hvac_setpoint_c,
        disturbances=disturbances,
    )
    opt_run = OptimizationRun(
        building_id=building.id,
        requested_mode="MPC",
        actual_mode=opt_res.actual_mode,
        fallback_triggered=opt_res.fallback_triggered,
        fallback_reason=opt_res.fallback_reason,
        horizon_hours=opt_res.horizon_hours,
        solver_status=opt_res.solver_status,
        objective_value=opt_res.objective_value,
        predicted_energy_kwh=opt_res.predicted_energy_kwh,
        baseline_rbc_energy_kwh=opt_res.baseline_rbc_energy_kwh,
        estimated_cost=opt_res.estimated_cost,
        baseline_rbc_cost=opt_res.baseline_rbc_cost,
        estimated_savings_kwh=opt_res.estimated_savings_kwh,
        estimated_savings_cost=opt_res.estimated_savings_cost,
        estimated_co2_saved_kg=opt_res.estimated_co2_saved_kg,
        recommended_setpoint_c=opt_res.recommended_setpoint_c,
        explanation=opt_res.explanation,
        trajectory_json=json.dumps([vars(t) for t in opt_res.trajectory]),
    )
    db.add(opt_run)
    db.flush()

    db.add(
        HVACControlAction(
            building_id=building.id,
            optimization_run_id=opt_run.id,
            controller_type=opt_res.actual_mode,
            current_setpoint_c=opt_res.current_setpoint_c,
            recommended_setpoint_c=opt_res.recommended_setpoint_c,
            applied_setpoint_c=opt_res.recommended_setpoint_c,
            hvac_mode=opt_res.hvac_mode,
            ventilation_pct=opt_res.ventilation_pct,
            predicted_demand_kw=round(opt_res.predicted_energy_kwh / max(1, opt_res.horizon_hours), 2),
            estimated_cost=round(opt_res.estimated_cost / max(1, opt_res.horizon_hours), 2),
            comfort_constraint_ok=opt_res.comfort_constraint_ok,
            ventilation_constraint_ok=opt_res.ventilation_constraint_ok,
            equipment_constraint_ok=opt_res.equipment_constraint_ok,
            safety_status=opt_res.safety_status,
            reason=opt_res.explanation,
        )
    )

    # Seed realistic facility alerts
    if building.building_type == "airport":
        db.add(
            SystemAlert(
                building_id=building.id,
                severity="info",
                category="simulation",
                title="Evening Flight Wave Pre-Cooling Scheduled",
                message=(
                    "MPC scheduled pre-cooling ahead of the 17:00–21:00 high-tariff evening departure wave "
                    "to reduce peak chiller electricity costs while keeping terminal temperatures within 21.0–24.5 °C."
                ),
            )
        )
    else:
        db.add(
            SystemAlert(
                building_id=building.id,
                severity="info",
                category="safety",
                title="All Comfort & Ventilation Safety Checks Passed",
                message=(
                    "Guest room wing and conference center zones are operating within configured thermal "
                    "limits and minimum fresh-air ventilation thresholds."
                ),
            )
        )

    from app.models.advanced import SafetyValidationLog
    from app.services.events_service import ensure_default_events_seeded
    from app.services.preconditioning_service import analyze_and_recommend_preconditioning
    from app.services.verification_service import run_counterfactual_verification

    db.add(
        SafetyValidationLog(
            building_id=building.id,
            source_controller=opt_res.actual_mode,
            proposed_setpoint_c=opt_res.recommended_setpoint_c,
            proposed_ventilation_pct=opt_res.ventilation_pct,
            final_setpoint_c=opt_res.recommended_setpoint_c,
            final_ventilation_pct=opt_res.ventilation_pct,
            decision="PERMITTED",
            comfort_ok=opt_res.comfort_constraint_ok,
            ventilation_ok=opt_res.ventilation_constraint_ok,
            equipment_ok=opt_res.equipment_constraint_ok,
            rate_of_change_ok=True,
            sensor_valid=True,
            reason=(
                f"Initial safety shield check passed ({opt_res.recommended_setpoint_c:.1f} °C, "
                f"{opt_res.ventilation_pct:.0f}% ventilation)."
            ),
        )
    )
    db.flush()
    ensure_default_events_seeded(db, building)
    analyze_and_recommend_preconditioning(
        db,
        building,
        settings,
        start_time=last_obs.recorded_at,
        current_indoor_temp_c=last_obs.indoor_temp_c,
        lookahead_hours=12,
        mode="automatic",
    )
    run_counterfactual_verification(
        db,
        building,
        settings,
        reporting_controller="MPC",
        duration_hours=12,
        seed=seed,
        start_time=last_obs.recorded_at,
    )

    db.flush()


def seed_database(db: Session) -> None:
    """Create initial demo user, Airport, and Hotel environments idempotently."""
    settings = get_settings()
    if not settings.ENABLE_DEMO_SEED:
        return

    demo_user = db.scalar(select(User).where(User.email == settings.DEMO_USER_EMAIL))
    if demo_user is None:
        demo_user = User(
            email=settings.DEMO_USER_EMAIL,
            full_name="Alex Mercer (Facility Manager)",
            hashed_password=hash_password(settings.DEMO_USER_PASSWORD),
            role="facility_manager",
            is_active=True,
        )
        db.add(demo_user)
        db.flush()
        logger.info("Seeded demo user: %s", settings.DEMO_USER_EMAIL)

    existing_buildings = db.scalars(select(Building)).all()
    if not existing_buildings:
        airport = Building(
            name="Skyline International Airport — Terminal 1",
            building_type="airport",
            location="Bengaluru, IN",
            capacity=4200,
            num_zones=4,
            floor_area_sqm=48000.0,
            operating_start_hour=0,
            operating_end_hour=23,
            comfort_temp_min_c=21.0,
            comfort_temp_max_c=24.5,
            min_ventilation_pct=35.0,
            hvac_capacity_kw=950.0,
            hvac_cop=3.5,
            thermal_resistance=2.9,
            thermal_capacitance=20.0,
            base_load_kw=220.0,
            is_shared_demo=True,
            created_by=demo_user.id,
        )
        hotel = Building(
            name="Grand Meridian Commercial Hotel",
            building_type="hotel",
            location="Mumbai, IN",
            capacity=850,
            num_zones=4,
            floor_area_sqm=18500.0,
            operating_start_hour=0,
            operating_end_hour=23,
            comfort_temp_min_c=21.0,
            comfort_temp_max_c=24.0,
            min_ventilation_pct=30.0,
            hvac_capacity_kw=450.0,
            hvac_cop=3.3,
            thermal_resistance=2.6,
            thermal_capacitance=16.5,
            base_load_kw=95.0,
            is_shared_demo=True,
            created_by=demo_user.id,
        )
        db.add_all([airport, hotel])
        db.flush()

        airport_settings = create_default_zones_and_settings(db, airport)
        hotel_settings = create_default_zones_and_settings(db, hotel)

        populate_initial_building_history(db, airport, airport_settings, hours=72, seed=42)
        populate_initial_building_history(db, hotel, hotel_settings, hours=72, seed=108)
        db.commit()
        logger.info("Seeded default Airport and Hotel buildings with 72h simulated telemetry.")
    else:
        changed = False
        for b in existing_buildings:
            if b.created_by == demo_user.id and not b.is_shared_demo and (
                "Skyline International Airport" in b.name
                or "Grand Meridian Commercial Hotel" in b.name
            ):
                b.is_shared_demo = True
                changed = True
            # Upgrade legacy uniform-split demo zones idempotently without modifying user-edited zones
            is_known_demo = (
                "Skyline International Airport" in b.name
                or "Grand Meridian Commercial Hotel" in b.name
            )
            if is_known_demo and len(b.zones) == 4:
                distinct_caps = {z.capacity for z in b.zones}
                distinct_areas = {round(z.floor_area_sqm, 1) for z in b.zones}
                if len(distinct_caps) == 1 and len(distinct_areas) == 1:
                    specs = {
                        spec[1]: spec for spec in _build_zone_specs_from_templates(b)
                    }
                    if all(z.zone_code in specs for z in b.zones):
                        for z in b.zones:
                            _, _, _, cap, area, t_min, t_max, v_min = specs[z.zone_code]
                            z.capacity = cap
                            z.floor_area_sqm = area
                            z.target_temp_min_c = t_min
                            z.target_temp_max_c = t_max
                            z.min_ventilation_pct = v_min
                        changed = True
        if changed:
            db.commit()
