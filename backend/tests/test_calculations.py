import pytest

from app.services.calculations import (
    compute_co2_emissions_kg,
    compute_energy_cost,
    compute_energy_kwh,
    compute_peak_demand_kw,
    select_tou_tariff,
)


def test_power_to_energy_conversion_distinguishes_kw_and_kwh():
    # 400 kW sustained for 60 minutes = 400 kWh; for 15 minutes = 100 kWh
    assert compute_energy_kwh(400.0, interval_minutes=60) == pytest.approx(400.0)
    assert compute_energy_kwh(400.0, interval_minutes=15) == pytest.approx(100.0)
    assert compute_energy_kwh(-10.0, interval_minutes=60) == pytest.approx(0.0)


def test_energy_cost_formula():
    # Energy cost = Electricity consumed in kWh * Tariff per kWh
    assert compute_energy_cost(250.0, 0.24) == pytest.approx(60.0)
    assert compute_energy_cost(0.0, 0.18) == pytest.approx(0.0)


def test_co2_emissions_formula():
    # CO2 emissions = Electricity consumed in kWh * Grid emission factor
    assert compute_co2_emissions_kg(500.0, 0.42) == pytest.approx(210.0)


def test_peak_demand_kw():
    assert compute_peak_demand_kw([120.5, 480.2, 310.0]) == pytest.approx(480.2)
    assert compute_peak_demand_kw([]) == pytest.approx(0.0)


def test_time_of_use_tariff_periods():
    rate_off, period_off = select_tou_tariff(
        hour=2, base_rate=0.16, peak_rate=0.24, off_peak_rate=0.11
    )
    assert rate_off == pytest.approx(0.11)
    assert period_off == "off_peak"

    rate_peak, period_peak = select_tou_tariff(
        hour=17, base_rate=0.16, peak_rate=0.24, off_peak_rate=0.11
    )
    assert rate_peak == pytest.approx(0.24)
    assert period_peak == "on_peak"

    rate_mid, period_mid = select_tou_tariff(
        hour=10, base_rate=0.16, peak_rate=0.24, off_peak_rate=0.11
    )
    assert rate_mid == pytest.approx(0.16)
    assert period_mid == "mid_peak"
