import json
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.controllers.hybrid import HybridControlService
from app.core.security import ensure_utc, utc_now
from app.models.advanced import VerificationRun
from app.models.building import Building, BuildingSettings
from app.models.energy import EnergyForecast
from app.services.calculations import (
    compute_co2_emissions_kg,
    compute_energy_cost,
    compute_energy_kwh,
    compute_peak_demand_kw,
)
from app.services.events_service import compute_event_aware_disturbances
from app.simulation.engine import ThermalRCBuildingSimulator, simulate_thermal_step
from app.simulation.interface import SimulationAction


def compute_savings_metrics(
    rbc_energy_kwh: float,
    ai_energy_kwh: float,
    rbc_cost: float,
    ai_cost: float,
    rbc_peak_kw: float,
    ai_peak_kw: float,
    rbc_co2_kg: float,
    ai_co2_kg: float,
) -> Dict[str, float]:
    """Compute honest comparative savings, safely handling zero denominators and negative deltas."""
    energy_savings = round(rbc_energy_kwh - ai_energy_kwh, 3)
    energy_savings_pct = (
        round((energy_savings / rbc_energy_kwh) * 100.0, 2)
        if rbc_energy_kwh > 1e-9
        else 0.0
    )
    cost_savings = round(rbc_cost - ai_cost, 3)
    peak_reduction = round(rbc_peak_kw - ai_peak_kw, 3)
    co2_reduction = round(rbc_co2_kg - ai_co2_kg, 3)
    return {
        "energy_savings_kwh": energy_savings,
        "energy_savings_pct": energy_savings_pct,
        "cost_savings": cost_savings,
        "peak_demand_reduction_kw": peak_reduction,
        "co2_reduction_kg": co2_reduction,
    }


def validate_comparison_fairness(
    baseline_building_id: int,
    reporting_building_id: int,
    baseline_duration_hours: int,
    reporting_duration_hours: int,
    baseline_initial_temp_c: float,
    reporting_initial_temp_c: float,
    baseline_seed: int,
    reporting_seed: int,
) -> Tuple[bool, str]:
    """Ensure two counterfactual runs share identical boundary conditions before claiming savings."""
    reasons: List[str] = []
    if baseline_building_id != reporting_building_id:
        reasons.append("Runs reference different buildings.")
    if baseline_duration_hours != reporting_duration_hours:
        reasons.append(
            f"Simulation durations differ ({baseline_duration_hours}h vs {reporting_duration_hours}h)."
        )
    if abs(baseline_initial_temp_c - reporting_initial_temp_c) > 0.25:
        reasons.append(
            f"Initial indoor temperatures differ ({baseline_initial_temp_c:.1f} °C vs {reporting_initial_temp_c:.1f} °C)."
        )
    if baseline_seed != reporting_seed:
        reasons.append(
            f"Random disturbance seeds differ ({baseline_seed} vs {reporting_seed})."
        )
    if reasons:
        return False, "Incomparable simulation runs rejected: " + " ".join(reasons)
    return True, (
        "Fair counterfactual comparison verified: identical building model, duration, "
        "initial indoor temperature, random seed, weather, occupancy/events, and tariffs."
    )


def run_counterfactual_verification(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    reporting_controller: str = "HYBRID",
    duration_hours: int = 24,
    seed: int = 42,
    start_time: Optional[datetime] = None,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> VerificationRun:
    """
    IPMVP-style Dual Simulation Twin:
      - Twin A: Conventional Rule-Based Controller (RBC)
      - Twin B: Proposed AI Controller (MPC / RL / HYBRID) guarded by Deterministic Safety Shield
    Both run independently over identical weather, occupancy, event surges, and tariffs.
    """
    anchor = (
        ensure_utc(start_time)
        if start_time
        else utc_now().replace(minute=0, second=0, microsecond=0)
    )
    initial_temp = round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)

    comparable, comp_note = validate_comparison_fairness(
        building.id,
        building.id,
        duration_hours,
        duration_hours,
        initial_temp,
        initial_temp,
        seed,
        seed,
    )

    disturbances = compute_event_aware_disturbances(
        db, building, settings, start_time=anchor, horizon_hours=duration_hours
    )

    sim_rbc = ThermalRCBuildingSimulator(building, settings)
    sim_ai = ThermalRCBuildingSimulator(building, settings)
    sim_rbc.reset(seed=seed, start_time=anchor, initial_indoor_temp_c=initial_temp)
    sim_ai.reset(seed=seed, start_time=anchor, initial_indoor_temp_c=initial_temp)

    hybrid_ctrl = HybridControlService(building, settings)

    rbc_temp = initial_temp
    ai_temp = initial_temp
    rbc_sp = initial_temp
    ai_sp = initial_temp

    rbc_powers: List[float] = []
    ai_powers: List[float] = []
    rbc_temps: List[float] = []
    ai_temps: List[float] = []
    rbc_cost_sum = 0.0
    ai_cost_sum = 0.0
    rbc_comfort_viol = 0
    ai_comfort_viol = 0
    rbc_vent_viol = 0
    ai_vent_viol = 0
    rbc_cycling = 0.0
    ai_cycling = 0.0
    hourly_rows: List[Dict[str, Any]] = []
    next_mpc_warm_u: Optional[List[float]] = None
    observed_ai_controllers: set[str] = set()
    total_steps = len(disturbances)

    for idx, d in enumerate(disturbances):
        ts = datetime.fromisoformat(d.timestamp)
        remaining_dist = disturbances[idx : min(total_steps, idx + settings.mpc_horizon_hours)]

        # Twin A: Rule-Based Control
        rbc_dec = hybrid_ctrl.decide_step(
            requested_mode="RBC",
            indoor_temp_c=rbc_temp,
            outdoor_temp_c=d.outdoor_temp_c,
            humidity_pct=d.humidity_pct,
            occupancy_count=d.occupancy_count,
            current_setpoint_c=rbc_sp,
            timestamp=ts,
            tariff_per_kwh=d.tariff_per_kwh,
            predicted_demand_kw=building.base_load_kw,
        )
        rbc_next_temp, _, _, rbc_total_kw, _ = simulate_thermal_step(
            indoor_temp_c=rbc_temp,
            outdoor_temp_c=d.outdoor_temp_c,
            setpoint_c=rbc_dec.safety_result.final_setpoint_c,
            ventilation_pct=rbc_dec.safety_result.final_ventilation_pct,
            occupancy_count=d.occupancy_count,
            building=building,
            settings=settings,
            is_operating=d.is_operating,
            dt_hours=1.0,
        )
        rbc_cycling += abs(rbc_dec.safety_result.final_setpoint_c - rbc_sp)
        rbc_sp = rbc_dec.safety_result.final_setpoint_c
        rbc_temp = rbc_next_temp

        # Twin B: AI Controller (MPC / RL / HYBRID)
        warm_u = None
        if next_mpc_warm_u and len(next_mpc_warm_u) == len(remaining_dist):
            warm_u = next_mpc_warm_u
        ai_dec = hybrid_ctrl.decide_step(
            requested_mode=reporting_controller,
            indoor_temp_c=ai_temp,
            outdoor_temp_c=d.outdoor_temp_c,
            humidity_pct=d.humidity_pct,
            occupancy_count=d.occupancy_count,
            current_setpoint_c=ai_sp,
            timestamp=ts,
            tariff_per_kwh=d.tariff_per_kwh,
            predicted_demand_kw=building.base_load_kw,
            disturbances=remaining_dist,
            warm_start_u=warm_u,
            include_mpc_details=False,
        )
        observed_ai_controllers.add(ai_dec.actual_controller)
        if ai_dec.mpc_result and ai_dec.mpc_result.optimal_u and len(ai_dec.mpc_result.optimal_u) > 1:
            shifted = ai_dec.mpc_result.optimal_u[1:]
            next_mpc_warm_u = [*shifted, shifted[-1]]
        else:
            next_mpc_warm_u = None

        ai_next_temp, _, _, ai_total_kw, _ = simulate_thermal_step(
            indoor_temp_c=ai_temp,
            outdoor_temp_c=d.outdoor_temp_c,
            setpoint_c=ai_dec.safety_result.final_setpoint_c,
            ventilation_pct=ai_dec.safety_result.final_ventilation_pct,
            occupancy_count=d.occupancy_count,
            building=building,
            settings=settings,
            is_operating=d.is_operating,
            dt_hours=1.0,
        )
        ai_cycling += abs(ai_dec.safety_result.final_setpoint_c - ai_sp)
        ai_sp = ai_dec.safety_result.final_setpoint_c
        ai_temp = ai_next_temp

        if progress_callback is not None:
            progress_callback(idx + 1, total_steps)

        rbc_kwh = compute_energy_kwh(rbc_total_kw, 60)
        ai_kwh = compute_energy_kwh(ai_total_kw, 60)
        rbc_hr_cost = compute_energy_cost(rbc_kwh, d.tariff_per_kwh)
        ai_hr_cost = compute_energy_cost(ai_kwh, d.tariff_per_kwh)

        rbc_powers.append(rbc_total_kw)
        ai_powers.append(ai_total_kw)
        rbc_temps.append(rbc_next_temp)
        ai_temps.append(ai_next_temp)
        rbc_cost_sum += rbc_hr_cost
        ai_cost_sum += ai_hr_cost

        if rbc_next_temp < settings.temp_min_c - 0.1 or rbc_next_temp > settings.temp_max_c + 0.1:
            rbc_comfort_viol += 1
        if ai_next_temp < settings.temp_min_c - 0.1 or ai_next_temp > settings.temp_max_c + 0.1:
            ai_comfort_viol += 1
        if rbc_dec.safety_result.final_ventilation_pct < settings.ventilation_min_pct:
            rbc_vent_viol += 1
        if ai_dec.safety_result.final_ventilation_pct < settings.ventilation_min_pct:
            ai_vent_viol += 1

        hourly_rows.append(
            {
                "hour_index": idx,
                "timestamp": d.timestamp,
                "occupancy_count": d.occupancy_count,
                "outdoor_temp_c": d.outdoor_temp_c,
                "tariff_per_kwh": d.tariff_per_kwh,
                "rbc_power_kw": rbc_total_kw,
                "ai_power_kw": ai_total_kw,
                "rbc_cost": rbc_hr_cost,
                "ai_cost": ai_hr_cost,
                "rbc_indoor_temp_c": rbc_next_temp,
                "ai_indoor_temp_c": ai_next_temp,
                "ai_safety_decision": ai_dec.safety_result.decision,
            }
        )

    rbc_energy_total = round(sum(rbc_powers), 2)
    ai_energy_total = round(sum(ai_powers), 2)
    rbc_peak = compute_peak_demand_kw(rbc_powers)
    ai_peak = compute_peak_demand_kw(ai_powers)
    rbc_cost_total = round(rbc_cost_sum, 2)
    ai_cost_total = round(ai_cost_sum, 2)
    rbc_co2 = compute_co2_emissions_kg(rbc_energy_total, settings.grid_emission_factor_kg_per_kwh)
    ai_co2 = compute_co2_emissions_kg(ai_energy_total, settings.grid_emission_factor_kg_per_kwh)

    savings = compute_savings_metrics(
        rbc_energy_total,
        ai_energy_total,
        rbc_cost_total,
        ai_cost_total,
        rbc_peak,
        ai_peak,
        rbc_co2,
        ai_co2,
    )

    latest_fc = db.scalar(
        select(EnergyForecast)
        .where(EnergyForecast.building_id == building.id)
        .order_by(desc(EnergyForecast.generated_at))
        .limit(1)
    )

    effective_label = ", ".join(sorted(observed_ai_controllers)) or reporting_controller
    fallback_note = ""
    if reporting_controller.upper() == "HYBRID" and observed_ai_controllers == {"MPC"}:
        fallback_note = " (SAC RL policy not yet trained; Hybrid executed constrained MPC across all steps.)"

    methodology_notes = (
        f"IPMVP-Inspired Counterfactual Simulation Twin (Note: Simulation-based verification inspired by "
        f"IPMVP Option D concepts; not formal IPMVP certification). Baseline Controller: Conventional Rule-Based Control (RBC). "
        f"Reporting Controller: {reporting_controller} (Effective Step Mode: {effective_label}) guarded by Deterministic Safety Shield."
        f"{fallback_note} "
        f"Measurement Boundary: Whole-building simulated electrical load (HVAC + baseline non-HVAC) over {duration_hours} hours "
        f"with identical weather, event-aware occupancy, equipment constraints, and time-of-use tariffs."
    )

    run = VerificationRun(
        building_id=building.id,
        duration_hours=duration_hours,
        baseline_controller="RBC",
        reporting_controller=reporting_controller,
        seed=seed,
        start_time=anchor,
        comparable=comparable,
        comparability_notes=comp_note,
        rbc_energy_kwh=rbc_energy_total,
        ai_energy_kwh=ai_energy_total,
        energy_savings_kwh=savings["energy_savings_kwh"],
        energy_savings_pct=savings["energy_savings_pct"],
        rbc_peak_kw=rbc_peak,
        ai_peak_kw=ai_peak,
        peak_demand_reduction_kw=savings["peak_demand_reduction_kw"],
        rbc_cost=rbc_cost_total,
        ai_cost=ai_cost_total,
        cost_savings=savings["cost_savings"],
        rbc_co2_kg=rbc_co2,
        ai_co2_kg=ai_co2,
        co2_reduction_kg=savings["co2_reduction_kg"],
        rbc_avg_temp_c=round(sum(rbc_temps) / len(rbc_temps), 2),
        ai_avg_temp_c=round(sum(ai_temps) / len(ai_temps), 2),
        rbc_comfort_violations=rbc_comfort_viol,
        ai_comfort_violations=ai_comfort_viol,
        rbc_vent_violations=rbc_vent_viol,
        ai_vent_violations=ai_vent_viol,
        rbc_cycling_score=round(rbc_cycling, 2),
        ai_cycling_score=round(ai_cycling, 2),
        forecast_mae_kw=latest_fc.mae_kw if latest_fc else None,
        methodology_notes=methodology_notes,
        hourly_comparison_json=json.dumps(hourly_rows),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def serialize_verification_run(run: VerificationRun) -> Dict[str, Any]:
    """Serialize a persisted VerificationRun ORM row into response fields."""
    return {
        "id": run.id,
        "building_id": run.building_id,
        "duration_hours": run.duration_hours,
        "baseline_controller": run.baseline_controller,
        "reporting_controller": run.reporting_controller,
        "seed": run.seed,
        "start_time": run.start_time,
        "comparable": run.comparable,
        "comparability_notes": run.comparability_notes,
        "rbc_energy_kwh": run.rbc_energy_kwh,
        "ai_energy_kwh": run.ai_energy_kwh,
        "energy_savings_kwh": run.energy_savings_kwh,
        "energy_savings_pct": run.energy_savings_pct,
        "rbc_peak_kw": run.rbc_peak_kw,
        "ai_peak_kw": run.ai_peak_kw,
        "peak_demand_reduction_kw": run.peak_demand_reduction_kw,
        "rbc_cost": run.rbc_cost,
        "ai_cost": run.ai_cost,
        "cost_savings": run.cost_savings,
        "rbc_co2_kg": run.rbc_co2_kg,
        "ai_co2_kg": run.ai_co2_kg,
        "co2_reduction_kg": run.co2_reduction_kg,
        "rbc_avg_temp_c": run.rbc_avg_temp_c,
        "ai_avg_temp_c": run.ai_avg_temp_c,
        "rbc_comfort_violations": run.rbc_comfort_violations,
        "ai_comfort_violations": run.ai_comfort_violations,
        "rbc_vent_violations": run.rbc_vent_violations,
        "ai_vent_violations": run.ai_vent_violations,
        "rbc_cycling_score": run.rbc_cycling_score,
        "ai_cycling_score": run.ai_cycling_score,
        "forecast_mae_kw": run.forecast_mae_kw,
        "methodology_notes": run.methodology_notes,
        "hourly_comparison": json.loads(run.hourly_comparison_json or "[]"),
        "created_at": run.created_at,
    }
