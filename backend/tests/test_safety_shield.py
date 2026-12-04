import math

import pytest

from app.models.building import Building, BuildingSettings
from app.safety.shield import (
    DeterministicSafetyShield,
    ProposedHVACAction,
    SensorSnapshot,
)


def _sample_building_settings() -> tuple[Building, BuildingSettings]:
    b = Building(
        id=1,
        name="Test Terminal",
        building_type="airport",
        location="Bengaluru",
        capacity=4000,
        num_zones=4,
        floor_area_sqm=40000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=35.0,
        hvac_capacity_kw=900.0,
        hvac_cop=3.4,
        thermal_resistance=2.8,
        thermal_capacitance=18.0,
        base_load_kw=200.0,
    )
    s = BuildingSettings(
        building_id=1,
        temp_min_c=21.0,
        temp_max_c=24.5,
        humidity_min_pct=35.0,
        humidity_max_pct=60.0,
        ventilation_min_pct=35.0,
        hvac_min_setpoint_c=18.0,
        hvac_max_setpoint_c=27.0,
        hvac_max_power_kw=900.0,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.25,
        off_peak_tariff_per_kwh=0.11,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="HYBRID",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
        max_setpoint_step_c=2.0,
    )
    return b, s


def test_safety_shield_permits_valid_action():
    b, s = _sample_building_settings()
    shield = DeterministicSafetyShield(b, s)
    snap = SensorSnapshot(
        indoor_temp_c=23.0,
        outdoor_temp_c=30.0,
        humidity_pct=50.0,
        occupancy_count=1500,
        hour_of_day=12,
        tariff_per_kwh=0.16,
        current_setpoint_c=22.5,
    )
    res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller="MPC",
            setpoint_c=23.2,
            ventilation_pct=48.0,
            predicted_hvac_power_kw=320.0,
        ),
    )
    assert res.decision == "PERMITTED"
    assert res.final_setpoint_c == pytest.approx(23.2)
    assert res.final_ventilation_pct == pytest.approx(48.0)
    assert res.comfort_ok and res.ventilation_ok and res.equipment_ok and res.rate_of_change_ok


def test_safety_shield_corrects_unsafe_setpoint_ventilation_and_step_change():
    b, s = _sample_building_settings()
    shield = DeterministicSafetyShield(b, s)
    snap = SensorSnapshot(
        indoor_temp_c=23.0,
        outdoor_temp_c=31.0,
        humidity_pct=52.0,
        occupancy_count=2000,
        hour_of_day=14,
        tariff_per_kwh=0.25,
        current_setpoint_c=22.5,
    )
    # Extreme cold setpoint 14.0°C (below comfort & equipment min & >2.0°C step) + low vent 10%
    res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller="RL",
            setpoint_c=14.0,
            ventilation_pct=10.0,
            predicted_hvac_power_kw=400.0,
        ),
    )
    assert res.decision == "CORRECTED"
    assert res.final_setpoint_c >= max(s.temp_min_c, snap.current_setpoint_c - s.max_setpoint_step_c)
    assert res.final_ventilation_pct >= s.ventilation_min_pct
    assert "corrected" in res.reason.lower() or "clamped" in res.reason.lower()


def test_safety_shield_rejects_nan_or_invalid_sensor_and_falls_back_to_rbc():
    b, s = _sample_building_settings()
    shield = DeterministicSafetyShield(b, s)

    # NaN action -> rejected + RBC fallback
    snap_ok = SensorSnapshot(
        indoor_temp_c=23.5,
        outdoor_temp_c=29.0,
        humidity_pct=48.0,
        occupancy_count=1200,
        hour_of_day=10,
        tariff_per_kwh=0.16,
        current_setpoint_c=22.5,
    )
    nan_res = shield.validate(
        snap_ok,
        ProposedHVACAction(
            source_controller="RL",
            setpoint_c=float("nan"),
            ventilation_pct=40.0,
        ),
    )
    assert nan_res.decision == "FALLBACK_TO_RBC"
    assert s.temp_min_c <= nan_res.final_setpoint_c <= s.temp_max_c

    # Invalid sensor reading (e.g. indoor_temp_c = 95°C) -> sensor_valid False + fallback
    bad_sensor = SensorSnapshot(
        indoor_temp_c=95.0,
        outdoor_temp_c=30.0,
        humidity_pct=50.0,
        occupancy_count=1000,
        hour_of_day=10,
        tariff_per_kwh=0.16,
        current_setpoint_c=22.5,
    )
    sensor_res = shield.validate(
        bad_sensor,
        ProposedHVACAction(
            source_controller="MPC",
            setpoint_c=22.5,
            ventilation_pct=40.0,
        ),
    )
    assert sensor_res.sensor_valid is False
    assert sensor_res.decision == "FALLBACK_TO_RBC"


def test_safety_shield_enforces_equipment_power_limit_and_blocks_unsafe_manual_override():
    b, s = _sample_building_settings()
    shield = DeterministicSafetyShield(b, s)
    snap = SensorSnapshot(
        indoor_temp_c=23.0,
        outdoor_temp_c=31.0,
        humidity_pct=50.0,
        occupancy_count=1500,
        hour_of_day=15,
        tariff_per_kwh=0.25,
        current_setpoint_c=22.5,
    )

    # Equipment power overflow triggers correction or RBC fallback
    equip_res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller="MPC",
            setpoint_c=21.5,
            ventilation_pct=40.0,
            predicted_hvac_power_kw=1500.0,
        ),
    )
    assert equip_res.equipment_ok is False
    assert equip_res.decision in {"CORRECTED", "FALLBACK_TO_RBC"}

    # Human manual override cannot force setpoint below safety/comfort bounds
    override_res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller="HUMAN_OVERRIDE",
            setpoint_c=15.0,
            ventilation_pct=5.0,
        ),
    )
    assert override_res.final_setpoint_c >= s.temp_min_c
    assert override_res.final_ventilation_pct >= s.ventilation_min_pct
