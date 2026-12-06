import json
from datetime import timedelta
from typing import List, Optional, Tuple

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.controllers.hybrid import HybridControlService
from app.controllers.rbc import RuleBasedController
from app.core.cache import cache_service
from app.core.security import ensure_utc, utc_now
from app.models.advanced import BuildingEvent, SafetyValidationLog
from app.models.building import Building, BuildingSettings
from app.models.energy import EnergyConsumptionRecord
from app.models.operations import (
    HVACControlAction,
    OptimizationRun,
    SimulationSession,
    SystemAlert,
)
from app.models.telemetry import OccupancyRecord, SensorReading, WeatherRecord
from app.optimization.mpc import ModelPredictiveController
from app.safety.shield import DeterministicSafetyShield, ProposedHVACAction, SensorSnapshot
from app.services.calculations import (
    compute_co2_emissions_kg,
    compute_energy_cost,
    compute_energy_kwh,
)
from app.services.events_service import compute_event_aware_disturbances
from app.simulation.engine import (
    ThermalRCBuildingSimulator,
    compute_zone_weighted_ventilation,
    simulate_thermal_step,
)
from app.simulation.interface import SimulationAction


def get_or_create_simulation_session(
    db: Session, building: Building, settings: BuildingSettings
) -> SimulationSession:
    session = db.scalar(
        select(SimulationSession).where(SimulationSession.building_id == building.id)
    )
    if session is not None:
        return session

    latest_reading = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    now_hour = utc_now().replace(minute=0, second=0, microsecond=0)
    session = SimulationSession(
        building_id=building.id,
        status="stopped",
        speed_multiplier=settings.simulation_speed,
        seed=42,
        current_sim_time=ensure_utc(latest_reading.recorded_at) if latest_reading else now_hour,
        current_indoor_temp_c=(
            latest_reading.indoor_temp_c
            if latest_reading
            else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
        ),
        current_setpoint_c=(
            latest_reading.hvac_setpoint_c
            if latest_reading
            else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
        ),
        step_count=0,
    )
    db.add(session)
    db.flush()
    return session


def advance_simulation_steps(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    steps: int = 1,
    speed_multiplier: float = 1.0,
    seed: Optional[int] = None,
) -> Tuple[SimulationSession, List[SensorReading]]:
    session = get_or_create_simulation_session(db, building, settings)
    if seed is not None:
        session.seed = seed
    session.speed_multiplier = speed_multiplier
    session.status = "running"
    session.started_at = utc_now()

    latest_reading = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id, SensorReading.zone_key == "building")
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    latest_action = db.scalar(
        select(HVACControlAction)
        .where(HVACControlAction.building_id == building.id)
        .order_by(desc(HVACControlAction.created_at))
        .limit(1)
    )
    building_events = list(
        db.scalars(
            select(BuildingEvent)
            .where(BuildingEvent.building_id == building.id)
            .order_by(BuildingEvent.estimated_time)
        ).all()
    )
    base_time = ensure_utc(session.current_sim_time)
    if latest_reading is not None:
        latest_ts = ensure_utc(latest_reading.recorded_at)
        if latest_ts > base_time:
            base_time = latest_ts

    sim = ThermalRCBuildingSimulator(building, settings)
    sim.reset(
        seed=session.seed + session.step_count,
        start_time=base_time,
        initial_indoor_temp_c=session.current_indoor_temp_c,
    )
    sim.warm_zone_states(
        base_time,
        setpoint_c=session.current_setpoint_c,
        ventilation_pct=latest_action.ventilation_pct if latest_action else settings.ventilation_min_pct,
        events=building_events,
    )

    rbc = RuleBasedController(building, settings)
    mpc = ModelPredictiveController(building, settings)
    hybrid = HybridControlService(building, settings)
    shield = DeterministicSafetyShield(building, settings)
    created_readings: List[SensorReading] = []

    rbc_temp = session.current_indoor_temp_c
    rbc_sp = session.current_setpoint_c

    horizon_steps = max(1, min(12, settings.mpc_horizon_hours))
    all_disturbances = (
        compute_event_aware_disturbances(
            db,
            building,
            settings,
            start_time=base_time,
            horizon_hours=max(1, steps) + horizon_steps,
        )
        if settings.active_controller_mode in {"MPC", "RL", "HYBRID"}
        else []
    )

    for step_idx in range(steps):
        sim_time = ensure_utc(sim._current_time)
        current_temp = sim._indoor_temp_c

        if settings.active_controller_mode in {"MPC", "RL", "HYBRID"}:
            disturbances = all_disturbances[step_idx : step_idx + horizon_steps]
            try:
                d0 = disturbances[0]
                h_dec = hybrid.decide_step(
                    requested_mode=settings.active_controller_mode,
                    indoor_temp_c=current_temp,
                    outdoor_temp_c=d0.outdoor_temp_c,
                    humidity_pct=d0.humidity_pct,
                    occupancy_count=d0.occupancy_count,
                    current_setpoint_c=session.current_setpoint_c,
                    timestamp=sim_time,
                    tariff_per_kwh=d0.tariff_per_kwh,
                    predicted_demand_kw=building.base_load_kw,
                    disturbances=disturbances,
                )
                opt_res = h_dec.mpc_result
                chosen_sp = h_dec.safety_result.final_setpoint_c
                chosen_vent = h_dec.safety_result.final_ventilation_pct
                controller_label = h_dec.actual_controller
                safety_status = h_dec.safety_result.decision
                reason = h_dec.reasoning
                fallback_triggered = h_dec.safety_result.decision == "FALLBACK_TO_RBC"
                fallback_reason = (
                    h_dec.safety_result.reason if fallback_triggered else None
                )
            except ValueError:
                opt_res = mpc.optimize(
                    current_indoor_temp_c=current_temp,
                    current_setpoint_c=session.current_setpoint_c,
                    disturbances=disturbances,
                )
                chosen_sp = opt_res.recommended_setpoint_c
                chosen_vent = opt_res.ventilation_pct
                controller_label = opt_res.actual_mode
                safety_status = opt_res.safety_status
                reason = opt_res.explanation
                fallback_triggered = opt_res.fallback_triggered
                fallback_reason = opt_res.fallback_reason
        else:
            d0 = sim.predict_disturbances(sim_time, 1)[0]
            rbc_decision = rbc.decide(
                indoor_temp_c=current_temp,
                outdoor_temp_c=d0.outdoor_temp_c,
                occupancy_count=d0.occupancy_count,
                hour_of_day=(sim_time + timedelta(hours=1)).hour,
                tariff_per_kwh=d0.tariff_per_kwh,
                current_setpoint_c=session.current_setpoint_c,
            )
            chosen_sp = rbc_decision.applied_setpoint_c
            chosen_vent = rbc_decision.ventilation_pct
            controller_label = "RBC"
            safety_status = rbc_decision.safety_status
            reason = rbc_decision.reason
            fallback_triggered = False
            fallback_reason = None
            opt_res = None

        # Always pass simulation step setpoint through independent Safety Shield
        d_now = sim.predict_disturbances(sim_time, 1)[0]
        shield_res = shield.validate(
            SensorSnapshot(
                indoor_temp_c=current_temp,
                outdoor_temp_c=d_now.outdoor_temp_c,
                humidity_pct=d_now.humidity_pct,
                occupancy_count=d_now.occupancy_count,
                hour_of_day=(sim_time + timedelta(hours=1)).hour,
                tariff_per_kwh=d_now.tariff_per_kwh,
                current_setpoint_c=session.current_setpoint_c,
            ),
            ProposedHVACAction(
                source_controller=controller_label,
                setpoint_c=chosen_sp,
                ventilation_pct=chosen_vent,
            ),
        )
        chosen_sp = shield_res.final_setpoint_c
        chosen_vent = shield_res.final_ventilation_pct
        if shield_res.decision in {"CORRECTED", "FALLBACK_TO_RBC"}:
            safety_status = shield_res.decision
        db.add(
            SafetyValidationLog(
                building_id=building.id,
                source_controller=controller_label,
                proposed_setpoint_c=shield_res.proposed_setpoint_c,
                proposed_ventilation_pct=shield_res.proposed_ventilation_pct,
                final_setpoint_c=shield_res.final_setpoint_c,
                final_ventilation_pct=shield_res.final_ventilation_pct,
                decision=shield_res.decision,
                comfort_ok=shield_res.comfort_ok,
                ventilation_ok=shield_res.ventilation_ok,
                equipment_ok=shield_res.equipment_ok,
                rate_of_change_ok=shield_res.rate_of_change_ok,
                sensor_valid=shield_res.sensor_valid,
                reason=shield_res.reason,
            )
        )

        step_res = sim.step(
            SimulationAction(setpoint_c=chosen_sp, ventilation_pct=chosen_vent),
            events=building_events,
        )
        obs = step_res.observation

        # Counterfactual RBC baseline for honest energy verification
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

        # Avoid duplicate timestamps if called concurrently
        existing = db.scalar(
            select(SensorReading).where(
                SensorReading.building_id == building.id,
                SensorReading.zone_key == "building",
                SensorReading.recorded_at == obs.recorded_at,
            )
        )
        if existing is not None:
            continue

        sr = SensorReading(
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
        db.add(sr)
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
                controller_mode=settings.active_controller_mode,
                baseline_rbc_energy_kwh=rbc_energy_kwh,
                baseline_rbc_cost=rbc_cost,
                baseline_rbc_co2_kg=rbc_co2,
                is_simulated=True,
            )
        )

        opt_run_id: Optional[int] = None
        if opt_res is not None:
            run_row = OptimizationRun(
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
            db.add(run_row)
            db.flush()
            opt_run_id = run_row.id

        agg_vent_pct = compute_zone_weighted_ventilation(step_res.zone_readings, building, settings)
        db.add(
            HVACControlAction(
                building_id=building.id,
                optimization_run_id=opt_run_id,
                controller_type=controller_label,
                current_setpoint_c=session.current_setpoint_c,
                recommended_setpoint_c=chosen_sp,
                applied_setpoint_c=obs.hvac_setpoint_c,
                hvac_mode=obs.hvac_status,
                ventilation_pct=agg_vent_pct,
                predicted_demand_kw=obs.total_power_kw,
                estimated_cost=energy_cost,
                comfort_constraint_ok=(
                    settings.temp_min_c - 0.3 <= obs.indoor_temp_c <= settings.temp_max_c + 0.3
                ),
                ventilation_constraint_ok=(agg_vent_pct >= settings.ventilation_min_pct),
                equipment_constraint_ok=(
                    settings.hvac_min_setpoint_c <= obs.hvac_setpoint_c <= settings.hvac_max_setpoint_c
                ),
                safety_status=safety_status,
                reason=reason,
            )
        )

        # Safety & Demand Alert Checks
        if settings.notify_comfort_breach and (
            obs.indoor_temp_c > settings.temp_max_c + 0.5
            or obs.indoor_temp_c < settings.temp_min_c - 0.5
        ):
            db.add(
                SystemAlert(
                    building_id=building.id,
                    severity="warning",
                    category="comfort",
                    title="Thermal Comfort Band Exceeded",
                    message=(
                        f"Indoor temperature reached {obs.indoor_temp_c:.1f} °C outside configured "
                        f"range ({settings.temp_min_c:.1f}–{settings.temp_max_c:.1f} °C)."
                    ),
                )
            )
        if settings.notify_high_demand and obs.total_power_kw >= settings.high_demand_threshold_kw:
            db.add(
                SystemAlert(
                    building_id=building.id,
                    severity="warning",
                    category="demand",
                    title="High Peak Electrical Demand Detected",
                    message=(
                        f"Total demand reached {obs.total_power_kw:.1f} kW "
                        f"(threshold: {settings.high_demand_threshold_kw:.1f} kW)."
                    ),
                )
            )
        if settings.notify_safety_fallback and fallback_triggered:
            db.add(
                SystemAlert(
                    building_id=building.id,
                    severity="warning",
                    category="fallback",
                    title="MPC Fell Back to Rule-Based Control",
                    message=fallback_reason or "Safety fallback activated.",
                )
            )

        session.current_sim_time = obs.recorded_at
        session.current_indoor_temp_c = obs.indoor_temp_c
        session.current_setpoint_c = obs.hvac_setpoint_c
        session.step_count += 1
        created_readings.append(sr)

    db.commit()
    for sr in created_readings:
        db.refresh(sr)
    db.refresh(session)

    cache_service.delete(f"monitoring:current:{building.id}")
    cache_service.delete(f"analytics:summary:{building.id}")
    return session, created_readings
