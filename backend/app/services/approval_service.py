from typing import Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.security import utc_now
from app.models.advanced import ControlApprovalRequest, SafetyValidationLog
from app.models.building import Building, BuildingSettings
from app.models.operations import HVACControlAction
from app.models.telemetry import SensorReading
from app.models.user import User
from app.safety.shield import DeterministicSafetyShield, ProposedHVACAction, SensorSnapshot


def review_approval_request(
    db: Session,
    req: ControlApprovalRequest,
    building: Building,
    settings: BuildingSettings,
    reviewer: User,
    approved: bool,
    override_setpoint_c: Optional[float] = None,
    decision_notes: Optional[str] = None,
) -> ControlApprovalRequest:
    """
    Process human approval or manual override.
    CRITICAL SAFETY RULE: Even human-approved or manually overridden setpoints MUST
    pass through DeterministicSafetyShield and cannot bypass hard comfort/equipment bounds.
    """
    req.reviewed_by_user_id = reviewer.id
    req.reviewer_email = reviewer.email
    req.reviewed_at = utc_now()
    req.decision_notes = decision_notes

    if not approved:
        req.status = "rejected"
        db.commit()
        db.refresh(req)
        return req

    target_sp = (
        float(override_setpoint_c)
        if override_setpoint_c is not None
        else float(req.proposed_setpoint_c)
    )
    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    snap = SensorSnapshot(
        indoor_temp_c=latest.indoor_temp_c if latest else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2),
        outdoor_temp_c=latest.outdoor_temp_c if latest else 28.0,
        humidity_pct=latest.humidity_pct if latest else 50.0,
        occupancy_count=latest.occupancy_count if latest else int(building.capacity * 0.4),
        hour_of_day=utc_now().hour,
        tariff_per_kwh=latest.tariff_per_kwh if latest else settings.electricity_tariff_per_kwh,
        current_setpoint_c=req.current_setpoint_c,
    )

    shield = DeterministicSafetyShield(building, settings)
    source = "HUMAN_OVERRIDE" if override_setpoint_c is not None else req.proposed_by_controller
    safety = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller=source,
            setpoint_c=target_sp,
            ventilation_pct=req.proposed_ventilation_pct,
        ),
    )

    db.add(
        SafetyValidationLog(
            building_id=building.id,
            source_controller=source,
            proposed_setpoint_c=safety.proposed_setpoint_c,
            proposed_ventilation_pct=safety.proposed_ventilation_pct,
            final_setpoint_c=safety.final_setpoint_c,
            final_ventilation_pct=safety.final_ventilation_pct,
            decision=safety.decision,
            comfort_ok=safety.comfort_ok,
            ventilation_ok=safety.ventilation_ok,
            equipment_ok=safety.equipment_ok,
            rate_of_change_ok=safety.rate_of_change_ok,
            sensor_valid=safety.sensor_valid,
            reason=safety.reason,
        )
    )

    req.override_setpoint_c = safety.final_setpoint_c if override_setpoint_c is not None else None
    req.safety_decision = safety.decision
    req.safety_reason = safety.reason
    req.status = "overridden" if override_setpoint_c is not None else "approved"

    db.add(
        HVACControlAction(
            building_id=building.id,
            controller_type=source,
            current_setpoint_c=req.current_setpoint_c,
            recommended_setpoint_c=target_sp,
            applied_setpoint_c=safety.final_setpoint_c,
            hvac_mode="cooling" if safety.final_setpoint_c <= snap.indoor_temp_c else "eco_standby",
            ventilation_pct=safety.final_ventilation_pct,
            predicted_demand_kw=max(0.0, float(building.base_load_kw)),
            estimated_cost=0.0,
            comfort_constraint_ok=safety.comfort_ok,
            ventilation_constraint_ok=safety.ventilation_ok,
            equipment_constraint_ok=safety.equipment_ok,
            safety_status=safety.decision,
            reason=f"Operator {reviewer.email} {req.status}: {safety.reason}",
        )
    )

    db.commit()
    db.refresh(req)
    return req
