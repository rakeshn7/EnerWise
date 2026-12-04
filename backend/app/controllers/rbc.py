from dataclasses import dataclass

from app.models.building import Building, BuildingSettings
from app.simulation.engine import is_hour_operating


@dataclass
class RBCDecision:
    controller_type: str
    current_setpoint_c: float
    recommended_setpoint_c: float
    applied_setpoint_c: float
    hvac_mode: str
    ventilation_pct: float
    comfort_constraint_ok: bool
    ventilation_constraint_ok: bool
    equipment_constraint_ok: bool
    safety_status: str
    reason: str


class RuleBasedController:
    """Conventional deterministic Rule-Based HVAC Controller (baseline)."""

    def __init__(
        self,
        building: Building,
        settings: BuildingSettings,
        low_occupancy_threshold: float = 0.25,
        high_occupancy_threshold: float = 0.70,
    ) -> None:
        self.building = building
        self.settings = settings
        self.low_occupancy_threshold = low_occupancy_threshold
        self.high_occupancy_threshold = high_occupancy_threshold

    def decide(
        self,
        indoor_temp_c: float,
        outdoor_temp_c: float,
        occupancy_count: int,
        hour_of_day: int,
        tariff_per_kwh: float = 0.16,
        current_setpoint_c: float = 22.5,
    ) -> RBCDecision:
        cap = max(1, int(self.building.capacity))
        occ_ratio = max(0.0, occupancy_count / cap)
        is_operating = is_hour_operating(
            hour_of_day,
            self.building.operating_start_hour,
            self.building.operating_end_hour,
        )

        t_min = float(self.settings.temp_min_c)
        t_max = float(self.settings.temp_max_c)
        mid_sp = round((t_min + t_max) / 2.0, 2)
        vent_min = float(self.settings.ventilation_min_pct)

        if indoor_temp_c > t_max:
            raw_sp = max(float(self.settings.hvac_min_setpoint_c), t_min + 0.2)
            vent_pct = min(100.0, max(vent_min, 45.0 + 35.0 * min(1.0, occ_ratio)))
            hvac_mode = "cooling"
            reason = (
                f"Indoor temperature ({indoor_temp_c:.1f} °C) exceeded upper comfort limit "
                f"({t_max:.1f} °C); increasing cooling to {raw_sp:.1f} °C."
            )
        elif indoor_temp_c < t_min:
            raw_sp = min(float(self.settings.hvac_max_setpoint_c), t_min + 0.8)
            vent_pct = vent_min
            hvac_mode = "heating"
            reason = (
                f"Indoor temperature ({indoor_temp_c:.1f} °C) fell below lower comfort limit "
                f"({t_min:.1f} °C); reducing cooling / warming toward {raw_sp:.1f} °C."
            )
        elif not is_operating or occ_ratio < self.low_occupancy_threshold:
            raw_sp = min(t_max, t_max - 0.3)
            vent_pct = vent_min
            hvac_mode = "eco_standby" if indoor_temp_c <= raw_sp else "cooling"
            reason = (
                f"Low occupancy ({occ_ratio * 100:.0f}% of capacity) or non-peak schedule; "
                f"relaxing cooling setpoint to {raw_sp:.1f} °C while maintaining {vent_min:.0f}% ventilation."
            )
        elif occ_ratio >= self.high_occupancy_threshold:
            raw_sp = max(t_min, t_min + 0.7)
            vent_pct = min(100.0, max(vent_min, 35.0 + 45.0 * min(1.0, occ_ratio)))
            hvac_mode = "cooling"
            reason = (
                f"High occupancy ({occ_ratio * 100:.0f}% of capacity); increasing cooling and "
                f"fresh-air ventilation to {vent_pct:.0f}% to handle internal heat gains."
            )
        else:
            raw_sp = mid_sp
            vent_pct = min(100.0, max(vent_min, 30.0 + 25.0 * occ_ratio))
            hvac_mode = "cooling" if outdoor_temp_c > raw_sp else "eco_standby"
            reason = (
                f"Normal occupancy ({occ_ratio * 100:.0f}% of capacity); holding midpoint comfort "
                f"setpoint at {raw_sp:.1f} °C (tariff ${tariff_per_kwh:.2f}/kWh)."
            )

        # Enforce hard safety & equipment bounds
        clamped_sp = round(
            max(
                float(self.settings.hvac_min_setpoint_c),
                min(float(self.settings.hvac_max_setpoint_c), raw_sp),
            ),
            2,
        )
        clamped_vent = round(max(vent_min, min(100.0, vent_pct)), 1)
        was_clamped = abs(clamped_sp - raw_sp) > 1e-3

        return RBCDecision(
            controller_type="RBC",
            current_setpoint_c=round(float(current_setpoint_c), 2),
            recommended_setpoint_c=round(raw_sp, 2),
            applied_setpoint_c=clamped_sp,
            hvac_mode=hvac_mode,
            ventilation_pct=clamped_vent,
            comfort_constraint_ok=(t_min <= clamped_sp <= t_max),
            ventilation_constraint_ok=(clamped_vent >= vent_min),
            equipment_constraint_ok=(
                self.settings.hvac_min_setpoint_c
                <= clamped_sp
                <= self.settings.hvac_max_setpoint_c
            ),
            safety_status="CLAMPED" if was_clamped else "PASSED",
            reason=reason,
        )
