from datetime import datetime, timedelta, timezone

import pytest

from app.forecasting.forecaster import EnergyDemandForecaster, compute_forecast_metrics
from app.models.building import Building, BuildingSettings
from app.simulation.engine import ThermalRCBuildingSimulator
from app.simulation.interface import SimulationAction


def test_forecast_metrics_handles_zero_and_nonzero_actuals_safely():
    actual = [100.0, 200.0, 0.0, 300.0]
    predicted = [110.0, 190.0, 15.0, 285.0]
    metrics = compute_forecast_metrics(actual, predicted)

    assert metrics["mae_kw"] is not None
    assert metrics["rmse_kw"] is not None
    assert metrics["mape_pct"] is not None
    # Near-zero actual (0.0) should not produce infinity or NaN
    assert metrics["mape_pct"] < 100.0

    zero_metrics = compute_forecast_metrics([0.0, 0.0], [5.0, 10.0])
    assert zero_metrics["mape_pct"] is None


def test_forecaster_supports_6_12_24_horizons_and_transparent_fallback():
    building = Building(
        id=1,
        name="Test Hotel",
        building_type="hotel",
        location="Mumbai",
        capacity=800,
        num_zones=4,
        floor_area_sqm=16000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=30.0,
        hvac_capacity_kw=400.0,
        hvac_cop=3.4,
        thermal_resistance=2.8,
        thermal_capacitance=18.0,
        base_load_kw=90.0,
    )
    settings = BuildingSettings(
        building_id=1,
        temp_min_c=21.0,
        temp_max_c=24.5,
        humidity_min_pct=35.0,
        humidity_max_pct=60.0,
        ventilation_min_pct=30.0,
        hvac_min_setpoint_c=18.0,
        hvac_max_setpoint_c=27.0,
        hvac_max_power_kw=400.0,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.24,
        off_peak_tariff_per_kwh=0.11,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="MPC",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
    )

    sim = ThermalRCBuildingSimulator(building, settings)
    t0 = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc)
    sim.reset(seed=99, start_time=t0)

    # First check sparse-data fallback (< 48 rows)
    sparse_history = []
    for _ in range(10):
        step = sim.step(SimulationAction(setpoint_c=22.5, ventilation_pct=35.0))
        sparse_history.append(step.observation)

    forecaster = EnergyDemandForecaster(building, settings)
    fallback_res = forecaster.forecast(sparse_history, horizon_hours=6)
    assert fallback_res.model_name == "transparent_physics_fallback"
    assert len(fallback_res.points) == 6

    # Now generate >= 72 hourly observations to trigger ML regression (LightGBM / sklearn)
    rich_history = list(sparse_history)
    for _ in range(66):
        step = sim.step(SimulationAction(setpoint_c=22.5, ventilation_pct=35.0))
        rich_history.append(step.observation)

    for horizon in (6, 12, 24):
        ml_res = forecaster.forecast(rich_history, horizon_hours=horizon)
        assert len(ml_res.points) == horizon
        assert ml_res.model_name in {"lightgbm_regressor", "hist_gradient_boosting"}
        assert all(p.predicted_kw > 0 for p in ml_res.points)
        assert all(p.lower_bound_kw <= p.predicted_kw <= p.upper_bound_kw for p in ml_res.points)
        assert ml_res.mae_kw is not None
        assert ml_res.rmse_kw is not None
