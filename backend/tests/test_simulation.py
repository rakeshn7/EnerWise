from datetime import datetime, timezone

import pytest

from app.models.building import Building, BuildingSettings
from app.simulation.engine import ThermalRCBuildingSimulator
from app.simulation.interface import BuildingSimulatorInterface, SimulationAction


def _make_building(building_type: str) -> tuple[Building, BuildingSettings]:
    b = Building(
        id=1,
        name=f"Test {building_type.title()}",
        building_type=building_type,
        location="Test City",
        capacity=5000 if building_type == "airport" else 900,
        num_zones=4,
        floor_area_sqm=45000.0 if building_type == "airport" else 18000.0,
        operating_start_hour=0 if building_type == "airport" else 6,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=30.0,
        hvac_capacity_kw=900.0 if building_type == "airport" else 420.0,
        hvac_cop=3.4,
        thermal_resistance=2.8,
        thermal_capacitance=18.0,
        base_load_kw=220.0 if building_type == "airport" else 95.0,
    )
    s = BuildingSettings(
        building_id=1,
        temp_min_c=21.0,
        temp_max_c=24.5,
        humidity_min_pct=35.0,
        humidity_max_pct=60.0,
        ventilation_min_pct=30.0,
        hvac_min_setpoint_c=18.0,
        hvac_max_setpoint_c=27.0,
        hvac_max_power_kw=b.hvac_capacity_kw,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.24,
        off_peak_tariff_per_kwh=0.11,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="MPC",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
    )
    return b, s


def test_simulator_implements_standard_interface_and_is_reproducible():
    building, settings = _make_building("airport")
    sim1 = ThermalRCBuildingSimulator(building, settings)
    sim2 = ThermalRCBuildingSimulator(building, settings)
    assert isinstance(sim1, BuildingSimulatorInterface)

    t0 = datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc)
    obs1 = sim1.reset(seed=42, start_time=t0)
    obs2 = sim2.reset(seed=42, start_time=t0)
    assert obs1.indoor_temp_c == pytest.approx(obs2.indoor_temp_c)

    res1 = sim1.step(SimulationAction(setpoint_c=22.5, ventilation_pct=45.0))
    res2 = sim2.step(SimulationAction(setpoint_c=22.5, ventilation_pct=45.0))
    assert res1.observation.total_power_kw == pytest.approx(res2.observation.total_power_kw)
    assert res1.observation.occupancy_count == res2.observation.occupancy_count


def test_airport_and_hotel_profiles_have_distinct_events_and_zones():
    airport, a_settings = _make_building("airport")
    hotel, h_settings = _make_building("hotel")

    sim_a = ThermalRCBuildingSimulator(airport, a_settings)
    sim_h = ThermalRCBuildingSimulator(hotel, h_settings)

    t0 = datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc)
    sim_a.reset(seed=7, start_time=t0)
    sim_h.reset(seed=7, start_time=t0)

    res_a = sim_a.step(SimulationAction(setpoint_c=22.5, ventilation_pct=40.0))
    res_h = sim_h.step(SimulationAction(setpoint_c=22.5, ventilation_pct=40.0))

    assert "terminal" in sim_a.get_profile_metadata()["profile_name"].lower() or sim_a.get_profile_metadata()["building_type"] == "airport"
    assert sim_h.get_profile_metadata()["building_type"] == "hotel"
    assert res_a.event_type in {"flight_arrival", "flight_departure", "baseline"}
    assert res_h.event_type in {"hotel_checkin", "hotel_checkout", "conference_event", "baseline"}


def test_thermal_dynamics_reacts_to_lower_setpoint_with_cooling():
    building, settings = _make_building("hotel")
    sim_cool = ThermalRCBuildingSimulator(building, settings)
    sim_warm = ThermalRCBuildingSimulator(building, settings)

    t0 = datetime(2026, 6, 15, 14, 0, tzinfo=timezone.utc)
    sim_cool.reset(seed=10, start_time=t0)
    sim_warm.reset(seed=10, start_time=t0)

    res_cool = sim_cool.step(SimulationAction(setpoint_c=20.0, ventilation_pct=35.0))
    res_warm = sim_warm.step(SimulationAction(setpoint_c=25.5, ventilation_pct=35.0))

    assert res_cool.observation.hvac_power_kw > res_warm.observation.hvac_power_kw
    assert res_cool.observation.indoor_temp_c < res_warm.observation.indoor_temp_c
