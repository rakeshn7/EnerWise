import json
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.controllers.hybrid import HybridControlService
from app.controllers.rbc import RuleBasedController
from app.core.rate_limit import expensive_op_limiter
from app.core.security import ensure_utc, utc_now
from app.database.session import get_db
from app.models.advanced import ControlApprovalRequest, SafetyValidationLog
from app.models.operations import HVACControlAction, OptimizationRun, SystemAlert
from app.models.telemetry import SensorReading
from app.models.user import User
from app.optimization.mpc import ModelPredictiveController, MPCTrajectoryPoint
from app.safety.shield import DeterministicSafetyShield, ProposedHVACAction, SensorSnapshot
from app.schemas.operations import (
    HVACControlActionResponse,
    OptimizationRunRequest,
    OptimizationRunResponse,
    OptimizationTrajectoryStep,
)
from app.services.events_service import (
    compute_event_aware_disturbances,
    ensure_default_events_seeded,
)
from app.simulation.engine import simulate_thermal_step

router = APIRouter(prefix="/optimization", tags=["Optimization"])


def _parse_trajectory(raw_json: str) -> List[OptimizationTrajectoryStep]:
    try:
        items = json.loads(raw_json)
        return [OptimizationTrajectoryStep(**item) for item in items]
    except Exception:
        return []


@router.post(
    "/run",
    response_model=OptimizationRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute RBC or constrained MPC HVAC optimization",
)
def run_optimization(
    payload: OptimizationRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not expensive_op_limiter.allow(f"optimization:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Optimization rate limit exceeded. Please wait briefly before retrying.",
        )
    settings = get_building_settings_or_create(db, building)

    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    anchor_time = ensure_utc(latest.recorded_at) if latest else utc_now()
    current_temp = (
        latest.indoor_temp_c
        if latest
        else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
    )
    current_sp = (
        latest.hvac_setpoint_c
        if latest
        else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
    )

    horizon = payload.horizon_hours or settings.mpc_horizon_hours
    ensure_default_events_seeded(db, building)
    disturbances = compute_event_aware_disturbances(
        db, building, settings, start_time=anchor_time, horizon_hours=horizon
    )

    if payload.controller_mode == "RBC":
        rbc = RuleBasedController(building, settings)
        temp = current_temp
        sp_prev = current_sp
        trajectory: List[MPCTrajectoryPoint] = []
        total_kwh = 0.0
        total_cost = 0.0
        first_decision = None
        first_status = "eco_standby"

        for d in disturbances:
            hr = datetime.fromisoformat(d.timestamp).hour
            dec = rbc.decide(
                indoor_temp_c=temp,
                outdoor_temp_c=d.outdoor_temp_c,
                occupancy_count=d.occupancy_count,
                hour_of_day=hr,
                tariff_per_kwh=d.tariff_per_kwh,
                current_setpoint_c=sp_prev,
            )
            if first_decision is None:
                first_decision = dec
            next_temp, _, _, total_kw, hvac_status = simulate_thermal_step(
                indoor_temp_c=temp,
                outdoor_temp_c=d.outdoor_temp_c,
                setpoint_c=dec.applied_setpoint_c,
                ventilation_pct=dec.ventilation_pct,
                occupancy_count=d.occupancy_count,
                building=building,
                settings=settings,
                is_operating=d.is_operating,
                dt_hours=1.0,
            )
            if len(trajectory) == 0:
                first_status = hvac_status
            total_kwh += total_kw
            total_cost += total_kw * d.tariff_per_kwh
            trajectory.append(
                MPCTrajectoryPoint(
                    step_hour=d.step_hour,
                    timestamp=d.timestamp,
                    outdoor_temp_c=d.outdoor_temp_c,
                    occupancy_count=d.occupancy_count,
                    tariff_per_kwh=d.tariff_per_kwh,
                    rbc_setpoint_c=dec.applied_setpoint_c,
                    mpc_setpoint_c=dec.applied_setpoint_c,
                    rbc_indoor_temp_c=next_temp,
                    mpc_indoor_temp_c=next_temp,
                    rbc_power_kw=total_kw,
                    mpc_power_kw=total_kw,
                    ventilation_pct=dec.ventilation_pct,
                )
            )
            temp = next_temp
            sp_prev = dec.applied_setpoint_c

        assert first_decision is not None
        actual_mode = "RBC"
        fallback_triggered = False
        fallback_reason = None
        solver_status = "DETERMINISTIC_RULES"
        objective_value = round(total_cost, 3)
        pred_kwh = round(total_kwh, 3)
        base_kwh = pred_kwh
        est_cost = round(total_cost, 3)
        base_cost = est_cost
        savings_kwh = 0.0
        savings_cost = 0.0
        co2_saved = 0.0
        rec_sp = first_decision.applied_setpoint_c
        vent_pct = first_decision.ventilation_pct
        hvac_mode = first_status
        comfort_ok = first_decision.comfort_constraint_ok
        vent_ok = first_decision.ventilation_constraint_ok
        equip_ok = first_decision.equipment_constraint_ok
        safety_status = first_decision.safety_status
        explanation = f"Rule-Based Baseline Controller active: {first_decision.reason}"
    elif payload.controller_mode in {"RL", "HYBRID"}:
        hybrid = HybridControlService(building, settings)
        d0 = disturbances[0]
        try:
            h_dec = hybrid.decide_step(
                requested_mode=payload.controller_mode,
                indoor_temp_c=current_temp,
                outdoor_temp_c=d0.outdoor_temp_c,
                humidity_pct=d0.humidity_pct,
                occupancy_count=d0.occupancy_count,
                current_setpoint_c=current_sp,
                timestamp=anchor_time,
                tariff_per_kwh=d0.tariff_per_kwh,
                predicted_demand_kw=latest.total_power_kw if latest else building.base_load_kw,
                disturbances=disturbances,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

        if payload.controller_mode == "HYBRID" and h_dec.mpc_result is not None:
            mpc_ref = h_dec.mpc_result
            actual_mode = h_dec.actual_controller
            fallback_triggered = h_dec.safety_result.decision == "FALLBACK_TO_RBC"
            fallback_reason = (
                h_dec.safety_result.reason if fallback_triggered else None
            )
            solver_status = (
                "HYBRID_MPC_SAC" if actual_mode == "HYBRID" else mpc_ref.solver_status
            )
            objective_value = mpc_ref.objective_value
            pred_kwh = mpc_ref.predicted_energy_kwh
            base_kwh = mpc_ref.baseline_rbc_energy_kwh
            est_cost = mpc_ref.estimated_cost
            base_cost = mpc_ref.baseline_rbc_cost
            savings_kwh = mpc_ref.estimated_savings_kwh
            savings_cost = mpc_ref.estimated_savings_cost
            co2_saved = mpc_ref.estimated_co2_saved_kg
            rec_sp = h_dec.safety_result.final_setpoint_c
            vent_pct = h_dec.safety_result.final_ventilation_pct
            hvac_mode = h_dec.hvac_mode
            comfort_ok = h_dec.safety_result.comfort_ok
            vent_ok = h_dec.safety_result.ventilation_ok
            equip_ok = h_dec.safety_result.equipment_ok
            safety_status = h_dec.safety_result.decision
            explanation = f"{h_dec.reasoning} ({h_dec.safety_result.reason})"
            trajectory = mpc_ref.trajectory
            if trajectory:
                trajectory[0].mpc_setpoint_c = rec_sp
        else:
            # Standalone RL: evaluate actual SAC trajectory vs RBC baseline without redundant MPC solve
            mpc_helper = ModelPredictiveController(building, settings)
            rbc_sps, rbc_temps, rbc_powers, _ = mpc_helper._simulate_rbc_trajectory(
                current_temp, current_sp, disturbances
            )
            rl_temp = current_temp
            rl_sp_prev = current_sp
            rl_powers: List[float] = []
            rl_trajectory: List[MPCTrajectoryPoint] = []
            for idx_step, d_step in enumerate(disturbances):
                step_ts = datetime.fromisoformat(d_step.timestamp)
                step_dec = (
                    h_dec
                    if idx_step == 0
                    else hybrid.decide_step(
                        requested_mode="RL",
                        indoor_temp_c=rl_temp,
                        outdoor_temp_c=d_step.outdoor_temp_c,
                        humidity_pct=d_step.humidity_pct,
                        occupancy_count=d_step.occupancy_count,
                        current_setpoint_c=rl_sp_prev,
                        timestamp=step_ts,
                        tariff_per_kwh=d_step.tariff_per_kwh,
                        predicted_demand_kw=rl_powers[-1] if rl_powers else building.base_load_kw,
                    )
                )
                step_sp = step_dec.safety_result.final_setpoint_c
                step_vent = step_dec.safety_result.final_ventilation_pct
                next_t, _, _, step_kw, _ = simulate_thermal_step(
                    indoor_temp_c=rl_temp,
                    outdoor_temp_c=d_step.outdoor_temp_c,
                    setpoint_c=step_sp,
                    ventilation_pct=step_vent,
                    occupancy_count=d_step.occupancy_count,
                    building=building,
                    settings=settings,
                    is_operating=d_step.is_operating,
                    dt_hours=1.0,
                )
                rl_powers.append(step_kw)
                rl_trajectory.append(
                    MPCTrajectoryPoint(
                        step_hour=d_step.step_hour,
                        timestamp=d_step.timestamp,
                        outdoor_temp_c=d_step.outdoor_temp_c,
                        occupancy_count=d_step.occupancy_count,
                        tariff_per_kwh=d_step.tariff_per_kwh,
                        rbc_setpoint_c=rbc_sps[idx_step],
                        mpc_setpoint_c=step_sp,
                        rbc_indoor_temp_c=rbc_temps[idx_step],
                        mpc_indoor_temp_c=next_t,
                        rbc_power_kw=rbc_powers[idx_step],
                        mpc_power_kw=step_kw,
                        ventilation_pct=step_vent,
                    )
                )
                rl_temp = next_t
                rl_sp_prev = step_sp

            from app.services.calculations import compute_co2_emissions_kg

            actual_mode = h_dec.actual_controller
            fallback_triggered = h_dec.safety_result.decision == "FALLBACK_TO_RBC"
            fallback_reason = h_dec.safety_result.reason if fallback_triggered else None
            solver_status = "SAC_POLICY" if actual_mode == "RL" else "FALLBACK_TO_RBC"
            pred_kwh = round(sum(rl_powers), 3)
            base_kwh = round(sum(rbc_powers), 3)
            est_cost = round(sum(p * d.tariff_per_kwh for p, d in zip(rl_powers, disturbances)), 3)
            base_cost = round(sum(p * d.tariff_per_kwh for p, d in zip(rbc_powers, disturbances)), 3)
            objective_value = est_cost
            savings_kwh = round(base_kwh - pred_kwh, 3)
            savings_cost = round(base_cost - est_cost, 3)
            co2_saved = compute_co2_emissions_kg(savings_kwh, settings.grid_emission_factor_kg_per_kwh)
            rec_sp = h_dec.safety_result.final_setpoint_c
            vent_pct = h_dec.safety_result.final_ventilation_pct
            hvac_mode = h_dec.hvac_mode
            comfort_ok = h_dec.safety_result.comfort_ok
            vent_ok = h_dec.safety_result.ventilation_ok
            equip_ok = h_dec.safety_result.equipment_ok
            safety_status = h_dec.safety_result.decision
            explanation = f"{h_dec.reasoning} ({h_dec.safety_result.reason})"
            trajectory = rl_trajectory
    else:
        mpc = ModelPredictiveController(building, settings)
        res = mpc.optimize(
            current_indoor_temp_c=current_temp,
            current_setpoint_c=current_sp,
            disturbances=disturbances,
        )
        actual_mode = res.actual_mode
        fallback_triggered = res.fallback_triggered
        fallback_reason = res.fallback_reason
        solver_status = res.solver_status
        objective_value = res.objective_value
        pred_kwh = res.predicted_energy_kwh
        base_kwh = res.baseline_rbc_energy_kwh
        est_cost = res.estimated_cost
        base_cost = res.baseline_rbc_cost
        savings_kwh = res.estimated_savings_kwh
        savings_cost = res.estimated_savings_cost
        co2_saved = res.estimated_co2_saved_kg
        rec_sp = res.recommended_setpoint_c
        vent_pct = res.ventilation_pct
        hvac_mode = res.hvac_mode
        comfort_ok = res.comfort_constraint_ok
        vent_ok = res.ventilation_constraint_ok
        equip_ok = res.equipment_constraint_ok
        safety_status = res.safety_status
        explanation = res.explanation
        trajectory = res.trajectory

    # Independent Deterministic Safety Shield validation & audit logging on every run
    d0 = disturbances[0]
    snap = SensorSnapshot(
        indoor_temp_c=current_temp,
        outdoor_temp_c=d0.outdoor_temp_c,
        humidity_pct=d0.humidity_pct,
        occupancy_count=d0.occupancy_count,
        hour_of_day=anchor_time.hour,
        tariff_per_kwh=d0.tariff_per_kwh,
        current_setpoint_c=current_sp,
    )
    shield = DeterministicSafetyShield(building, settings)
    shield_res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller=actual_mode,
            setpoint_c=rec_sp,
            ventilation_pct=vent_pct,
        ),
    )
    rec_sp = shield_res.final_setpoint_c
    vent_pct = shield_res.final_ventilation_pct
    comfort_ok = shield_res.comfort_ok
    vent_ok = shield_res.ventilation_ok
    equip_ok = shield_res.equipment_ok
    if shield_res.decision in {"CORRECTED", "FALLBACK_TO_RBC"}:
        safety_status = shield_res.decision

    db.add(
        SafetyValidationLog(
            building_id=building.id,
            source_controller=actual_mode,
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

    if getattr(settings, "require_human_approval", False) and payload.controller_mode != "RBC":
        db.add(
            ControlApprovalRequest(
                building_id=building.id,
                source_type="HYBRID_OPT",
                proposed_by_controller=actual_mode,
                current_setpoint_c=current_sp,
                proposed_setpoint_c=rec_sp,
                proposed_ventilation_pct=vent_pct,
                predicted_energy_impact_kwh=-savings_kwh,
                predicted_cost_impact=-savings_cost,
                comfort_impact_notes=f"Keeps building within {settings.temp_min_c}-{settings.temp_max_c} °C.",
                safety_decision=shield_res.decision,
                safety_reason=shield_res.reason,
                explanation=explanation,
                status="pending",
            )
        )

    if payload.apply_to_building:
        settings.active_controller_mode = payload.controller_mode
        settings.mpc_horizon_hours = horizon

    traj_dicts = [vars(t) for t in trajectory]
    opt_run = OptimizationRun(
        building_id=building.id,
        requested_mode=payload.controller_mode,
        actual_mode=actual_mode,
        fallback_triggered=fallback_triggered,
        fallback_reason=fallback_reason,
        horizon_hours=horizon,
        solver_status=solver_status,
        objective_value=objective_value,
        predicted_energy_kwh=pred_kwh,
        baseline_rbc_energy_kwh=base_kwh,
        estimated_cost=est_cost,
        baseline_rbc_cost=base_cost,
        estimated_savings_kwh=savings_kwh,
        estimated_savings_cost=savings_cost,
        estimated_co2_saved_kg=co2_saved,
        recommended_setpoint_c=rec_sp,
        explanation=explanation,
        trajectory_json=json.dumps(traj_dicts),
    )
    db.add(opt_run)
    db.flush()

    db.add(
        HVACControlAction(
            building_id=building.id,
            optimization_run_id=opt_run.id,
            controller_type=actual_mode,
            current_setpoint_c=current_sp,
            recommended_setpoint_c=rec_sp,
            applied_setpoint_c=rec_sp,
            hvac_mode=hvac_mode,
            ventilation_pct=vent_pct,
            predicted_demand_kw=round(pred_kwh / max(1, horizon), 2),
            estimated_cost=round(est_cost / max(1, horizon), 2),
            comfort_constraint_ok=comfort_ok,
            ventilation_constraint_ok=vent_ok,
            equipment_constraint_ok=equip_ok,
            safety_status=safety_status,
            reason=explanation,
        )
    )

    if fallback_triggered and settings.notify_safety_fallback:
        db.add(
            SystemAlert(
                building_id=building.id,
                severity="warning",
                category="fallback",
                title="MPC Safety Fallback Activated",
                message=fallback_reason or "MPC fell back to Rule-Based Control.",
            )
        )

    db.commit()
    db.refresh(opt_run)

    return OptimizationRunResponse(
        id=opt_run.id,
        building_id=opt_run.building_id,
        requested_mode=opt_run.requested_mode,
        actual_mode=opt_run.actual_mode,
        fallback_triggered=opt_run.fallback_triggered,
        fallback_reason=opt_run.fallback_reason,
        horizon_hours=opt_run.horizon_hours,
        solver_status=opt_run.solver_status,
        objective_value=opt_run.objective_value,
        predicted_energy_kwh=opt_run.predicted_energy_kwh,
        baseline_rbc_energy_kwh=opt_run.baseline_rbc_energy_kwh,
        estimated_cost=opt_run.estimated_cost,
        baseline_rbc_cost=opt_run.baseline_rbc_cost,
        estimated_savings_kwh=opt_run.estimated_savings_kwh,
        estimated_savings_cost=opt_run.estimated_savings_cost,
        estimated_co2_saved_kg=opt_run.estimated_co2_saved_kg,
        current_setpoint_c=current_sp,
        recommended_setpoint_c=opt_run.recommended_setpoint_c,
        comfort_constraint_ok=comfort_ok,
        ventilation_constraint_ok=vent_ok,
        equipment_constraint_ok=equip_ok,
        safety_status=safety_status,
        explanation=opt_run.explanation,
        trajectory=[OptimizationTrajectoryStep(**t) for t in traj_dicts],
        created_at=ensure_utc(opt_run.created_at),
    )


@router.get(
    "/history/{building_id}",
    response_model=dict,
    summary="Retrieve recent optimization runs and HVAC control actions",
)
def get_optimization_history(
    building_id: int,
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )

    runs = db.scalars(
        select(OptimizationRun)
        .where(OptimizationRun.building_id == building_id)
        .order_by(desc(OptimizationRun.created_at), desc(OptimizationRun.id))
        .limit(limit)
    ).all()
    actions = db.scalars(
        select(HVACControlAction)
        .where(HVACControlAction.building_id == building_id)
        .order_by(desc(HVACControlAction.created_at), desc(HVACControlAction.id))
        .limit(limit)
    ).all()

    action_by_run = {a.optimization_run_id: a for a in actions if a.optimization_run_id}

    formatted_runs = []
    for run in runs:
        act = action_by_run.get(run.id)
        formatted_runs.append(
            OptimizationRunResponse(
                id=run.id,
                building_id=run.building_id,
                requested_mode=run.requested_mode,
                actual_mode=run.actual_mode,
                fallback_triggered=run.fallback_triggered,
                fallback_reason=run.fallback_reason,
                horizon_hours=run.horizon_hours,
                solver_status=run.solver_status,
                objective_value=run.objective_value,
                predicted_energy_kwh=run.predicted_energy_kwh,
                baseline_rbc_energy_kwh=run.baseline_rbc_energy_kwh,
                estimated_cost=run.estimated_cost,
                baseline_rbc_cost=run.baseline_rbc_cost,
                estimated_savings_kwh=run.estimated_savings_kwh,
                estimated_savings_cost=run.estimated_savings_cost,
                estimated_co2_saved_kg=run.estimated_co2_saved_kg,
                current_setpoint_c=act.current_setpoint_c if act else run.recommended_setpoint_c,
                recommended_setpoint_c=run.recommended_setpoint_c,
                comfort_constraint_ok=act.comfort_constraint_ok if act else True,
                ventilation_constraint_ok=act.ventilation_constraint_ok if act else True,
                equipment_constraint_ok=act.equipment_constraint_ok if act else True,
                safety_status=act.safety_status if act else "PASSED",
                explanation=run.explanation,
                trajectory=_parse_trajectory(run.trajectory_json),
                created_at=ensure_utc(run.created_at),
            ).model_dump(mode="json")
        )

    return {
        "building_id": building_id,
        "runs": formatted_runs,
        "control_actions": [
            HVACControlActionResponse.model_validate(a).model_dump(mode="json")
            for a in actions
        ],
    }
