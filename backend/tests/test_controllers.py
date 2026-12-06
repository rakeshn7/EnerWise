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


def test_mpc_analytical_gradient_matches_finite_difference_solution():
    import numpy as np
    from scipy.optimize import minimize
    from app.simulation.engine import simulate_thermal_step

    building, settings = _sample_building_and_settings()
    mpc = ModelPredictiveController(building, settings)
    disturbances = [
        DisturbanceForecast(
            step_hour=i,
            timestamp=f"2026-06-15T{10+i:02d}:00:00+00:00",
            outdoor_temp_c=27.0 + 1.1 * i,
            humidity_pct=50.0,
            occupancy_count=2800 if i >= 2 else 600,
            tariff_per_kwh=0.28 if i >= 3 else 0.10,
            is_operating=True,
        )
        for i in range(6)
    ]

    analytical_res = mpc.optimize(
        current_indoor_temp_c=23.2,
        current_setpoint_c=22.5,
        disturbances=disturbances,
    )

    # Reference brute-force numerical SciPy optimization calling simulate_thermal_step directly
    vents = mpc._compute_ventilation_schedule(disturbances)
    t_min, t_max = settings.temp_min_c, settings.temp_max_c
    band_mid = 0.5 * (t_min + t_max)
    sp_low = max(settings.hvac_min_setpoint_c, t_min - 0.5)
    sp_high = min(settings.hvac_max_setpoint_c, t_max)

    def ref_obj(u: np.ndarray) -> float:
        temp, prev_sp, total = 23.2, 22.5, 0.0
        for i, d in enumerate(disturbances):
            sp_i = float(u[i])
            next_t, hvac_kw, _, total_kw, _ = simulate_thermal_step(
                indoor_temp_c=temp,
                outdoor_temp_c=d.outdoor_temp_c,
                setpoint_c=sp_i,
                ventilation_pct=vents[i],
                occupancy_count=d.occupancy_count,
                building=building,
                settings=settings,
                is_operating=d.is_operating,
                dt_hours=1.0,
                round_outputs=False,
            )
            low_v = max(0.0, t_min - next_t)
            high_v = max(0.0, next_t - t_max)
            total += (
                d.tariff_per_kwh * total_kw
                + 0.045 * hvac_kw
                + 120.0 * (low_v**2 + high_v**2)
                + 0.8 * (next_t - band_mid) ** 2
                + 1.5 * (sp_i - prev_sp) ** 2
            )
            temp, prev_sp = next_t, sp_i
        return float(total)

    x0 = np.full(6, min(sp_high, max(sp_low, band_mid + 0.4)), dtype=float)
    ref_res = minimize(
        ref_obj,
        x0,
        method="L-BFGS-B",
        bounds=[(sp_low, sp_high)] * 6,
        options={"maxiter": 150, "ftol": 1e-6, "eps": 1e-4},
    )

    assert analytical_res.objective_value <= ref_res.fun + 0.05
    assert abs(analytical_res.recommended_setpoint_c - round(float(ref_res.x[0]), 2)) <= 0.05


def test_mpc_fallback_without_rbc_baseline_populates_valid_metrics(monkeypatch):
    from types import SimpleNamespace
    import numpy as np

    building, settings = _sample_building_and_settings()
    mpc = ModelPredictiveController(building, settings)
    disturbances = [
        DisturbanceForecast(
            step_hour=i,
            timestamp=f"2026-06-15T{12+i:02d}:00:00+00:00",
            outdoor_temp_c=31.0,
            humidity_pct=50.0,
            occupancy_count=1800,
            tariff_per_kwh=0.22,
            is_operating=True,
        )
        for i in range(4)
    ]

    def failing_minimize(*args, **kwargs):
        return SimpleNamespace(x=np.array([np.nan] * 4), success=False, nit=0, message="Mock solver failure")

    monkeypatch.setattr("app.optimization.mpc.minimize", failing_minimize)

    res = mpc.optimize(
        current_indoor_temp_c=23.5,
        current_setpoint_c=22.5,
        disturbances=disturbances,
        include_rbc_baseline=False,
    )

    assert res.fallback_triggered is True
    assert res.actual_mode == "MPC_FALLBACK_TO_RBC"
    assert res.predicted_energy_kwh > 0.0
    assert res.baseline_rbc_energy_kwh == res.predicted_energy_kwh
    assert res.estimated_cost > 0.0
    assert len(res.trajectory) == 4
