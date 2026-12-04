import pytest

from app.controllers.rbc import RuleBasedController
from app.models.building import Building, BuildingSettings
from app.optimization.mpc import ModelPredictiveController
from app.simulation.interface import DisturbanceForecast


def _sample_building_and_settings() -> tuple[Building, BuildingSettings]:
    building = Building(
        id=1,
        name="Metro Terminal",
        building_type="airport",
        location="Bengaluru",
        capacity=4000,
        num_zones=4,
        floor_area_sqm=40000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=30.0,
        hvac_capacity_kw=800.0,
        hvac_cop=3.4,
        thermal_resistance=2.8,
        thermal_capacitance=18.0,
        base_load_kw=200.0,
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
        hvac_max_power_kw=800.0,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.28,
        off_peak_tariff_per_kwh=0.10,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="MPC",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
    )
    return building, settings


def test_rbc_relaxes_setpoint_on_low_occupancy_and_cools_on_high_temp():
    building, settings = _sample_building_and_settings()
    rbc = RuleBasedController(building, settings)

    low_occ = rbc.decide(
        indoor_temp_c=23.2,
        outdoor_temp_c=28.0,
        occupancy_count=300,
        hour_of_day=3,
        tariff_per_kwh=0.10,
    )
    assert low_occ.recommended_setpoint_c >= 23.5
    assert low_occ.ventilation_pct >= settings.ventilation_min_pct
    assert low_occ.safety_status == "PASSED"

    overheat = rbc.decide(
        indoor_temp_c=26.2,
        outdoor_temp_c=33.0,
        occupancy_count=3200,
        hour_of_day=16,
        tariff_per_kwh=0.28,
    )
    assert overheat.recommended_setpoint_c <= settings.temp_min_c + 0.5
    assert overheat.hvac_mode == "cooling"
    assert "exceeded" in overheat.reason.lower() or "upper" in overheat.reason.lower()


def test_mpc_optimizes_within_constraints_and_respects_bounds():
    building, settings = _sample_building_and_settings()
    mpc = ModelPredictiveController(building, settings)

    disturbances = [
        DisturbanceForecast(
            step_hour=i,
            timestamp=f"2026-06-15T{12+i:02d}:00:00+00:00",
            outdoor_temp_c=30.0 + 0.5 * i,
            humidity_pct=52.0,
            occupancy_count=2400 if i >= 2 else 900,
            tariff_per_kwh=0.28 if i >= 2 else 0.10,
            is_operating=True,
        )
        for i in range(6)
    ]

    result = mpc.optimize(
        current_indoor_temp_c=23.0,
        current_setpoint_c=22.5,
        disturbances=disturbances,
    )

    assert result.actual_mode == "MPC"
    assert not result.fallback_triggered
    assert settings.hvac_min_setpoint_c <= result.recommended_setpoint_c <= settings.hvac_max_setpoint_c
    assert result.comfort_constraint_ok
    assert result.ventilation_constraint_ok
    assert result.equipment_constraint_ok
    assert len(result.trajectory) == 6
    assert result.estimated_cost <= result.baseline_rbc_cost + 1e-3


def test_mpc_falls_back_safely_to_rbc_on_solver_failure_and_labels_honestly():
    building, settings = _sample_building_and_settings()
    mpc = ModelPredictiveController(building, settings)

    disturbances = [
        DisturbanceForecast(
            step_hour=0,
            timestamp="2026-06-15T12:00:00+00:00",
            outdoor_temp_c=31.0,
            humidity_pct=50.0,
            occupancy_count=1500,
            tariff_per_kwh=0.16,
            is_operating=True,
        )
    ]

    result = mpc.optimize(
        current_indoor_temp_c=23.5,
        current_setpoint_c=22.5,
        disturbances=disturbances,
        simulate_solver_failure=True,
    )

    assert result.fallback_triggered is True
    assert result.actual_mode == "MPC_FALLBACK_TO_RBC"
    assert result.fallback_reason is not None
    assert "fallback" in result.explanation.lower()
