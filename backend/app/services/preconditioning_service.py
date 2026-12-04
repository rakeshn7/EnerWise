import json
from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc, utc_now
from app.models.advanced import BuildingEvent, ControlApprovalRequest, PreconditioningPlan
from app.models.building import Building, BuildingSettings
from app.safety.shield import DeterministicSafetyShield, ProposedHVACAction, SensorSnapshot
from app.services.events_service import compute_event_aware_disturbances
from app.simulation.engine import simulate_thermal_step


def analyze_and_recommend_preconditioning(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    start_time: Optional[datetime] = None,
    current_indoor_temp_c: Optional[float] = None,
    lookahead_hours: int = 12,
    mode: Optional[str] = None,
    save_records: bool = True,
) -> List[PreconditioningPlan]:
    """
    Detect upcoming Flight-Bank or Hotel PMS occupancy surges and compute tariff-aware,
    zone-targeted, safety-shielded pre-conditioning recommendations.
    """
    effective_mode = mode or getattr(settings, "preconditioning_mode", "automatic")
    if not getattr(settings, "preconditioning_enabled", True) or effective_mode == "disabled":
        return []

    anchor = ensure_utc(start_time) if start_time else utc_now().replace(minute=0, second=0, microsecond=0)
    indoor_temp = (
        float(current_indoor_temp_c)
        if current_indoor_temp_c is not None
        else round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2)
    )

    disturbances = compute_event_aware_disturbances(
        db, building, settings, start_time=anchor, horizon_hours=lookahead_hours
    )
    events = list(
        db.scalars(
            select(BuildingEvent).where(
                BuildingEvent.building_id == building.id,
                BuildingEvent.estimated_time >= anchor,
                BuildingEvent.estimated_time <= anchor + timedelta(hours=lookahead_hours),
            )
        ).all()
    )

    cap = max(1, int(building.capacity))
    shield = DeterministicSafetyShield(building, settings)
    plans: List[PreconditioningPlan] = []

    # Find surge windows (starting from step >= 1 so there is at least 1h to pre-condition)
    candidate_surges = []
    for idx in range(1, len(disturbances)):
        prev_d = disturbances[idx - 1]
        cur_d = disturbances[idx]
        occ_ratio = cur_d.occupancy_count / cap
        jump = (cur_d.occupancy_count - prev_d.occupancy_count) / cap
        if occ_ratio >= 0.50 or jump >= 0.14:
            candidate_surges.append((idx, cur_d, prev_d))

    # Also ensure major scheduled events within lookahead produce a pre-conditioning evaluation
    for ev in events:
        est = ensure_utc(ev.estimated_time)
        offset_hr = int(round((est - anchor).total_seconds() / 3600.0)) - 1
        if 1 <= offset_hr < len(disturbances):
            if not any(abs(c[0] - offset_hr) <= 1 for c in candidate_surges):
                candidate_surges.append(
                    (offset_hr, disturbances[offset_hr], disturbances[offset_hr - 1])
                )

    for idx, surge_d, pre_d in candidate_surges[:3]:
        surge_ts = datetime.fromisoformat(surge_d.timestamp)
        pre_start = surge_ts - timedelta(hours=1)
        pre_end = surge_ts

        # Match nearest scheduled event for zone targeting
        matching_event = None
        for ev in events:
            if abs((ensure_utc(ev.estimated_time) - surge_ts).total_seconds()) <= 5400:
                matching_event = ev
                break

        target_zones: List[str] = []
        if matching_event and matching_event.zone_code:
            target_zones.append(matching_event.zone_code)
        elif building.building_type == "airport":
            target_zones = ["T1-CONC", "T1-SEC"]
        else:
            target_zones = ["HT-LOBBY", "HT-CONF"]

        # Do not over-cool if building is already cold or tariff during pre-cooling is higher than surge
        tariff_diff = surge_d.tariff_per_kwh - pre_d.tariff_per_kwh
        raw_pre_sp = max(
            float(settings.temp_min_c),
            round(float(settings.temp_min_c) + (0.6 if tariff_diff >= 0 else 1.2), 2),
        )
        if indoor_temp <= settings.temp_min_c + 0.3:
            raw_pre_sp = round(float(settings.temp_min_c) + 0.5, 2)

        _, est_hvac_kw, _, pre_total_kw, _ = simulate_thermal_step(
            indoor_temp_c=indoor_temp,
            outdoor_temp_c=pre_d.outdoor_temp_c,
            setpoint_c=raw_pre_sp,
            ventilation_pct=max(float(settings.ventilation_min_pct), 40.0),
            occupancy_count=pre_d.occupancy_count,
            building=building,
            settings=settings,
            is_operating=pre_d.is_operating,
            dt_hours=1.0,
        )

        # Evaluate via independent Safety Shield
        snap = SensorSnapshot(
            indoor_temp_c=indoor_temp,
            outdoor_temp_c=pre_d.outdoor_temp_c,
            humidity_pct=pre_d.humidity_pct,
            occupancy_count=pre_d.occupancy_count,
            hour_of_day=pre_start.hour,
            tariff_per_kwh=pre_d.tariff_per_kwh,
            current_setpoint_c=round((settings.temp_min_c + settings.temp_max_c) / 2.0, 2),
        )
        safety = shield.validate(
            snap,
            ProposedHVACAction(
                source_controller="PRECONDITIONING",
                setpoint_c=raw_pre_sp,
                ventilation_pct=max(float(settings.ventilation_min_pct), 40.0),
                predicted_hvac_power_kw=est_hvac_kw,
            ),
        )

        # Estimate peak kW reduction & tariff shift savings during surge hour
        peak_reduction_kw = round(
            max(12.0, 0.14 * building.hvac_capacity_kw * (surge_d.occupancy_count / cap)), 2
        )
        expected_savings = round(
            max(0.0, peak_reduction_kw * surge_d.tariff_per_kwh + tariff_diff * pre_total_kw * 0.2),
            2,
        )

        status_label = (
            "pending_approval" if effective_mode == "manual_approval" else "recommended"
        )
        event_title = (
            matching_event.title
            if matching_event is not None
            else f"Predicted occupancy wave ({surge_d.occupancy_count} people)"
        )
        explanation = (
            f"Upcoming surge identified at {surge_ts.strftime('%H:%M UTC')} ({event_title}, "
            f"{surge_d.occupancy_count} occupants). Recommending thermal pre-conditioning between "
            f"{pre_start.strftime('%H:%M')} and {pre_end.strftime('%H:%M UTC')} to {safety.final_setpoint_c:.1f} °C "
            f"for zones {', '.join(target_zones)} (tariff ${pre_d.tariff_per_kwh:.2f} -> ${surge_d.tariff_per_kwh:.2f}/kWh). "
            f"Safety Shield: {safety.decision}."
        )

        plan = PreconditioningPlan(
            building_id=building.id,
            surge_event_id=matching_event.id if matching_event else None,
            surge_timestamp=surge_ts,
            surge_occupants=surge_d.occupancy_count,
            precondition_start=pre_start,
            precondition_end=pre_end,
            target_zones_json=json.dumps(target_zones),
            recommended_setpoint_c=safety.final_setpoint_c,
            expected_peak_kw_reduction=peak_reduction_kw,
            expected_cost_savings=expected_savings,
            tariff_at_precondition=pre_d.tariff_per_kwh,
            tariff_at_surge=surge_d.tariff_per_kwh,
            safety_status=safety.decision,
            mode=effective_mode,
            status=status_label,
            explanation=explanation,
        )
        if save_records:
            db.add(plan)
            if effective_mode == "manual_approval":
                db.add(
                    ControlApprovalRequest(
                        building_id=building.id,
                        source_type="PRECONDITIONING",
                        proposed_by_controller="PRECONDITIONING_ENGINE",
                        current_setpoint_c=snap.current_setpoint_c,
                        proposed_setpoint_c=safety.final_setpoint_c,
                        proposed_ventilation_pct=safety.final_ventilation_pct,
                        predicted_energy_impact_kwh=-peak_reduction_kw,
                        predicted_cost_impact=-expected_savings,
                        comfort_impact_notes=f"Pre-cools {', '.join(target_zones)} within [{settings.temp_min_c}, {settings.temp_max_c}] °C.",
                        safety_decision=safety.decision,
                        safety_reason=safety.reason,
                        explanation=explanation,
                        status="pending",
                    )
                )
        plans.append(plan)

    if save_records and plans:
        db.commit()
        for p in plans:
            db.refresh(p)
    return plans
