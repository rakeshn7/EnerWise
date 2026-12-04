import math
from dataclasses import dataclass
from typing import List, Optional

from app.controllers.rbc import RuleBasedController
from app.models.building import Building, BuildingSettings


@dataclass(frozen=True)
class SensorSnapshot:
    indoor_temp_c: Optional[float]
    outdoor_temp_c: Optional[float]
    humidity_pct: Optional[float]
    occupancy_count: Optional[int]
    hour_of_day: int
    tariff_per_kwh: float
    current_setpoint_c: float


@dataclass(frozen=True)
class ProposedHVACAction:
    source_controller: str
    setpoint_c: Optional[float]
    ventilation_pct: Optional[float]
    predicted_hvac_power_kw: Optional[float] = None


@dataclass
class SafetyValidationResult:
    source_controller: str
    proposed_setpoint_c: float
    proposed_ventilation_pct: float
    final_setpoint_c: float
    final_ventilation_pct: float
    decision: str  # PERMITTED | CORRECTED | REJECTED | FALLBACK_TO_RBC
    comfort_ok: bool
    ventilation_ok: bool
    equipment_ok: bool
    rate_of_change_ok: bool
    sensor_valid: bool
    reason: str


def _is_finite_number(value: Optional[float]) -> bool:
    return value is not None and isinstance(value, (int, float)) and math.isfinite(float(value))


class DeterministicSafetyShield:
    """
    Independent deterministic safety layer that validates every proposed HVAC action
    (from MPC, RL, Hybrid, Pre-Conditioning, or Human Manual Override).
    Never depends on any ML/RL policy to judge safety.
    """

    def __init__(self, building: Building, settings: BuildingSettings) -> None:
        self.building = building
        self.settings = settings
        self.rbc = RuleBasedController(building, settings)

    def _validate_sensors(self, snap: SensorSnapshot) -> tuple[bool, List[str]]:
        issues: List[str] = []
        if not _is_finite_number(snap.indoor_temp_c) or not (
            -10.0 <= float(snap.indoor_temp_c) <= 55.0  # type: ignore[arg-type]
        ):
            issues.append(f"Invalid indoor temperature reading: {snap.indoor_temp_c}")
        if not _is_finite_number(snap.outdoor_temp_c) or not (
            -40.0 <= float(snap.outdoor_temp_c) <= 60.0  # type: ignore[arg-type]
        ):
            issues.append(f"Invalid outdoor temperature reading: {snap.outdoor_temp_c}")
        if not _is_finite_number(snap.humidity_pct) or not (
            0.0 <= float(snap.humidity_pct) <= 100.0  # type: ignore[arg-type]
        ):
            issues.append(f"Invalid humidity reading: {snap.humidity_pct}")
        if snap.occupancy_count is None or int(snap.occupancy_count) < 0:
            issues.append(f"Invalid occupancy reading: {snap.occupancy_count}")
        return len(issues) == 0, issues

    def validate(
        self, snap: SensorSnapshot, proposal: ProposedHVACAction
    ) -> SafetyValidationResult:
        sensor_valid, sensor_issues = self._validate_sensors(snap)

        t_min = float(self.settings.temp_min_c)
        t_max = float(self.settings.temp_max_c)
        eq_min = float(self.settings.hvac_min_setpoint_c)
        eq_max = float(self.settings.hvac_max_setpoint_c)
        vent_min = float(self.settings.ventilation_min_pct)
        max_step = float(getattr(self.settings, "max_setpoint_step_c", 2.5))
        max_hvac_kw = min(
            float(self.building.hvac_capacity_kw), float(self.settings.hvac_max_power_kw)
        )

        # Safe fallback setpoint if sensors or proposed values are invalid
        safe_mid = round((t_min + t_max) / 2.0, 2)
        if not sensor_valid:
            return SafetyValidationResult(
                source_controller=proposal.source_controller,
                proposed_setpoint_c=(
                    float(proposal.setpoint_c) if _is_finite_number(proposal.setpoint_c) else safe_mid
                ),
                proposed_ventilation_pct=(
                    float(proposal.ventilation_pct)
                    if _is_finite_number(proposal.ventilation_pct)
                    else vent_min
                ),
                final_setpoint_c=safe_mid,
                final_ventilation_pct=round(vent_min, 1),
                decision="FALLBACK_TO_RBC",
                comfort_ok=False,
                ventilation_ok=True,
                equipment_ok=True,
                rate_of_change_ok=True,
                sensor_valid=False,
                reason=f"Rejected action and reverted to safe setpoint ({safe_mid:.1f} °C): {'; '.join(sensor_issues)}.",
            )

        assert snap.indoor_temp_c is not None
        assert snap.outdoor_temp_c is not None
        assert snap.occupancy_count is not None

        if not _is_finite_number(proposal.setpoint_c) or not _is_finite_number(
            proposal.ventilation_pct
        ):
            rbc_dec = self.rbc.decide(
                indoor_temp_c=float(snap.indoor_temp_c),
                outdoor_temp_c=float(snap.outdoor_temp_c),
                occupancy_count=int(snap.occupancy_count),
                hour_of_day=snap.hour_of_day,
                tariff_per_kwh=snap.tariff_per_kwh,
                current_setpoint_c=snap.current_setpoint_c,
            )
            return SafetyValidationResult(
                source_controller=proposal.source_controller,
                proposed_setpoint_c=safe_mid,
                proposed_ventilation_pct=vent_min,
                final_setpoint_c=rbc_dec.applied_setpoint_c,
                final_ventilation_pct=rbc_dec.ventilation_pct,
                decision="FALLBACK_TO_RBC",
                comfort_ok=rbc_dec.comfort_constraint_ok,
                ventilation_ok=rbc_dec.ventilation_constraint_ok,
                equipment_ok=rbc_dec.equipment_constraint_ok,
                rate_of_change_ok=True,
                sensor_valid=True,
                reason="Proposed setpoint or ventilation was non-finite/missing; safely fell back to deterministic Rule-Based Control.",
            )

        prop_sp = float(proposal.setpoint_c)  # type: ignore[arg-type]
        prop_vent = float(proposal.ventilation_pct)  # type: ignore[arg-type]
        corrections: List[str] = []

        # 1. Hard bounds = intersection of comfort band and HVAC equipment limits
        allowed_low = max(t_min, eq_min)
        allowed_high = min(t_max, eq_max)
        if allowed_low > allowed_high:
            allowed_low, allowed_high = eq_min, eq_max

        comfort_ok = t_min <= prop_sp <= t_max
        equip_sp_ok = eq_min <= prop_sp <= eq_max
        rate_ok = abs(prop_sp - snap.current_setpoint_c) <= max_step + 1e-6

        # 2. Check predicted HVAC equipment power limit
        equip_power_ok = True
        if proposal.predicted_hvac_power_kw is not None:
            if not _is_finite_number(proposal.predicted_hvac_power_kw) or (
                float(proposal.predicted_hvac_power_kw) > max_hvac_kw + 1e-3
            ):
                equip_power_ok = False

        equipment_ok = equip_sp_ok and equip_power_ok
        ventilation_ok = vent_min <= prop_vent <= 100.0

        final_sp = prop_sp
        if not comfort_ok or not equip_sp_ok:
            final_sp = max(allowed_low, min(allowed_high, final_sp))
            corrections.append(
                f"Setpoint {prop_sp:.1f} °C clamped to comfort/equipment bounds [{allowed_low:.1f}, {allowed_high:.1f}] °C"
            )

        if not rate_ok:
            step_low = max(allowed_low, snap.current_setpoint_c - max_step)
            step_high = min(allowed_high, snap.current_setpoint_c + max_step)
            final_sp = max(step_low, min(step_high, final_sp))
            corrections.append(
                f"Setpoint change capped to +/-{max_step:.1f} °C per interval from {snap.current_setpoint_c:.1f} °C"
            )

        if not equip_power_ok:
            # Relax cooling setpoint slightly upward if cooling demand exceeded equipment kW
            final_sp = min(allowed_high, max(final_sp, snap.current_setpoint_c + 0.5))
            corrections.append(
                f"Predicted HVAC load ({proposal.predicted_hvac_power_kw:.1f} kW) exceeded equipment limit ({max_hvac_kw:.1f} kW); raised setpoint to {final_sp:.1f} °C"
            )

        final_vent = prop_vent
        if not ventilation_ok:
            final_vent = max(vent_min, min(100.0, final_vent))
            corrections.append(
                f"Ventilation {prop_vent:.0f}% clamped to minimum {vent_min:.0f}%–100%"
            )

        final_sp = round(final_sp, 2)
        final_vent = round(final_vent, 1)

        if not corrections:
            return SafetyValidationResult(
                source_controller=proposal.source_controller,
                proposed_setpoint_c=round(prop_sp, 2),
                proposed_ventilation_pct=round(prop_vent, 1),
                final_setpoint_c=final_sp,
                final_ventilation_pct=final_vent,
                decision="PERMITTED",
                comfort_ok=True,
                ventilation_ok=True,
                equipment_ok=True,
                rate_of_change_ok=True,
                sensor_valid=True,
                reason=(
                    f"Action permitted: {final_sp:.1f} °C and {final_vent:.0f}% ventilation satisfy "
                    f"thermal comfort ({t_min:.1f}–{t_max:.1f} °C), minimum ventilation ({vent_min:.0f}%), "
                    f"and equipment bounds."
                ),
            )

        return SafetyValidationResult(
            source_controller=proposal.source_controller,
            proposed_setpoint_c=round(prop_sp, 2),
            proposed_ventilation_pct=round(prop_vent, 1),
            final_setpoint_c=final_sp,
            final_ventilation_pct=final_vent,
            decision="CORRECTED",
            comfort_ok=comfort_ok,
            ventilation_ok=ventilation_ok,
            equipment_ok=equipment_ok,
            rate_of_change_ok=rate_ok,
            sensor_valid=True,
            reason="Safety shield corrected action: " + "; ".join(corrections) + ".",
        )
