from typing import Sequence, Tuple


def compute_energy_kwh(power_kw: float, interval_minutes: int = 60) -> float:
    """Convert average electrical power (kW) over an interval into energy (kWh)."""
    safe_power = max(0.0, float(power_kw))
    hours = max(0.0, float(interval_minutes)) / 60.0
    return round(safe_power * hours, 4)


def compute_energy_cost(energy_kwh: float, tariff_per_kwh: float) -> float:
    """Energy cost = Electricity consumed in kWh * Tariff per kWh."""
    return round(max(0.0, float(energy_kwh)) * max(0.0, float(tariff_per_kwh)), 4)


def compute_co2_emissions_kg(
    energy_kwh: float, emission_factor_kg_per_kwh: float
) -> float:
    """CO2 emissions = Electricity consumed in kWh * Grid emission factor."""
    return round(
        max(0.0, float(energy_kwh)) * max(0.0, float(emission_factor_kg_per_kwh)), 4
    )


def compute_peak_demand_kw(power_readings_kw: Sequence[float]) -> float:
    """Maximum observed electrical power in kW during the selected period."""
    if not power_readings_kw:
        return 0.0
    return round(float(max(power_readings_kw)), 4)


def select_tou_tariff(
    hour: int,
    base_rate: float,
    peak_rate: float,
    off_peak_rate: float,
) -> Tuple[float, str]:
    """Return (rate_per_kwh, period_type) for the given UTC/building hour."""
    normalized_hour = int(hour) % 24
    if normalized_hour >= 22 or normalized_hour < 6:
        return round(float(off_peak_rate), 4), "off_peak"
    if 14 <= normalized_hour < 21:
        return round(float(peak_rate), 4), "on_peak"
    return round(float(base_rate), 4), "mid_peak"
