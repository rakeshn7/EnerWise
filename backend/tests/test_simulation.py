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


def test_airport_zones_have_distinct_realistic_telemetry_and_building_consistency():
    from app.database.seed import _build_zone_specs_from_templates
    from app.models.building import BuildingZone

    airport, settings = _make_building("airport")
    airport.capacity = 4200
    airport.floor_area_sqm = 48000.0
    airport.min_ventilation_pct = 35.0
    settings.ventilation_min_pct = 35.0
    airport.zones = [
        BuildingZone(
            id=idx + 1,
            building_id=1,
            name=name,
            zone_code=code,
            zone_type=ztype,
            capacity=cap,
            floor_area_sqm=area,
            target_temp_min_c=t_min,
            target_temp_max_c=t_max,
            min_ventilation_pct=v_min,
        )
        for idx, (name, code, ztype, cap, area, t_min, t_max, v_min) in enumerate(
            _build_zone_specs_from_templates(airport)
        )
    ]

    sim = ThermalRCBuildingSimulator(airport, settings)
    t0 = datetime(2026, 6, 15, 6, 0, tzinfo=timezone.utc)
    sim.reset(seed=42, start_time=t0)
    res = sim.step(SimulationAction(setpoint_c=22.5, ventilation_pct=42.0))

    zones = res.zone_readings
    assert len(zones) == 4
    assert [z["zone_name"] for z in zones] == [
        "Main Terminal Concourse",
        "Security Screening Hall",
        "Departure Gates A1-A18",
        "Baggage Claim & Customs",
    ]

    # All four airport zones must show genuinely distinct telemetry
    assert len({z["occupancy_count"] for z in zones}) >= 3
    assert len({z["ventilation_pct"] for z in zones}) >= 3
    assert len({z["hvac_power_kw"] for z in zones}) == 4
    assert len({z["indoor_temp_c"] for z in zones}) >= 3

    # Building totals stay consistent with individual zone aggregates
    assert sum(int(z["occupancy_count"]) for z in zones) == res.observation.occupancy_count
    assert round(sum(float(z["hvac_power_kw"]) for z in zones), 2) == pytest.approx(
        res.observation.hvac_power_kw, abs=0.01
    )


def test_airport_zone_telemetry_transitions_smoothly_and_responds_to_flights():
    from app.database.seed import _build_zone_specs_from_templates
    from app.models.advanced import BuildingEvent
    from app.models.building import BuildingZone

    airport, settings = _make_building("airport")
    airport.capacity = 4200
    airport.floor_area_sqm = 48000.0
    airport.min_ventilation_pct = 35.0
    settings.ventilation_min_pct = 35.0
    airport.zones = [
        BuildingZone(
            id=idx + 1,
            building_id=1,
            name=name,
            zone_code=code,
            zone_type=ztype,
            capacity=cap,
            floor_area_sqm=area,
            target_temp_min_c=t_min,
            target_temp_max_c=t_max,
            min_ventilation_pct=v_min,
        )
        for idx, (name, code, ztype, cap, area, t_min, t_max, v_min) in enumerate(
            _build_zone_specs_from_templates(airport)
        )
    ]

    arrival_time = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
    arrival_event = BuildingEvent(
        building_id=1,
        event_category="flight",
        title="EW-204 Widebody Arrival",
        flight_number="EW-204",
        direction="arrival",
        zone_code="T1-BAG",
        scheduled_time=arrival_time,
        estimated_time=arrival_time,
        expected_occupants=360,
    )

    sim_no_ev = ThermalRCBuildingSimulator(airport, settings)
    sim_with_ev = ThermalRCBuildingSimulator(airport, settings)
    t0 = datetime(2026, 6, 15, 6, 0, tzinfo=timezone.utc)
    sim_no_ev.reset(seed=42, start_time=t0)
    sim_with_ev.reset(seed=42, start_time=t0)

    bag_series = []
    sec_temps = []
    for _ in range(5):
        r_plain = sim_no_ev.step(SimulationAction(setpoint_c=22.5, ventilation_pct=42.0))
        r_ev = sim_with_ev.step(
            SimulationAction(setpoint_c=22.5, ventilation_pct=42.0),
            events=[arrival_event],
        )
        sec_temps.append(
            next(float(z["indoor_temp_c"]) for z in r_ev.zone_readings if z["zone_code"] == "T1-SEC")
        )
        bag_series.append(
            (
                next(int(z["occupancy_count"]) for z in r_plain.zone_readings if z["zone_code"] == "T1-BAG"),
                next(int(z["occupancy_count"]) for z in r_ev.zone_readings if z["zone_code"] == "T1-BAG"),
            )
        )

    # Smooth hourly temperature transitions (no erratic random jumps)
    for prev_t, next_t in zip(sec_temps, sec_temps[1:]):
        assert abs(next_t - prev_t) <= 0.6

    # At arrival hour 10:00 (index 3 -> 07, 08, 09, 10), Baggage Claim occupancy surges above baseline
    assert bag_series[3][1] > bag_series[3][0] + 150


def test_hotel_zones_preserve_distinct_hospitality_telemetry():
    from app.database.seed import _build_zone_specs_from_templates
    from app.models.building import BuildingZone

    hotel, settings = _make_building("hotel")
    hotel.capacity = 850
    hotel.floor_area_sqm = 18500.0
    hotel.min_ventilation_pct = 30.0
    settings.ventilation_min_pct = 30.0
    hotel.zones = [
        BuildingZone(
            id=idx + 1,
            building_id=2,
            name=name,
            zone_code=code,
            zone_type=ztype,
            capacity=cap,
            floor_area_sqm=area,
            target_temp_min_c=t_min,
            target_temp_max_c=t_max,
            min_ventilation_pct=v_min,
        )
        for idx, (name, code, ztype, cap, area, t_min, t_max, v_min) in enumerate(
            _build_zone_specs_from_templates(hotel)
        )
    ]

    sim = ThermalRCBuildingSimulator(hotel, settings)
    t0 = datetime(2026, 6, 15, 19, 0, tzinfo=timezone.utc)
    sim.reset(seed=7, start_time=t0)
    res = sim.step(SimulationAction(setpoint_c=22.5, ventilation_pct=38.0))

    zones = res.zone_readings
    assert len(zones) == 4
    assert len({z["occupancy_count"] for z in zones}) >= 3
    assert len({z["ventilation_pct"] for z in zones}) >= 3
    min_by_code = {z.zone_code: max(settings.ventilation_min_pct, z.min_ventilation_pct) for z in hotel.zones}
    for z in zones:
        assert float(z["ventilation_pct"]) >= min_by_code[str(z["zone_code"])]
    assert sum(int(z["occupancy_count"]) for z in zones) == res.observation.occupancy_count
    assert round(sum(float(z["hvac_power_kw"]) for z in zones), 2) == pytest.approx(
        res.observation.hvac_power_kw, abs=0.01
    )


def test_airport_zone_ventilation_dcv_safe_floors_and_flight_surges():
    from datetime import timedelta

    from app.database.seed import _build_zone_specs_from_templates
    from app.models.advanced import BuildingEvent
    from app.models.building import BuildingZone
    from app.simulation.engine import compute_zone_weighted_ventilation

    airport, settings = _make_building("airport")
    airport.capacity = 4200
    airport.floor_area_sqm = 48000.0
    airport.min_ventilation_pct = 35.0
    settings.ventilation_min_pct = 35.0
    airport.zones = [
        BuildingZone(
            id=idx + 1,
            building_id=1,
            name=name,
            zone_code=code,
            zone_type=ztype,
            capacity=cap,
            floor_area_sqm=area,
            target_temp_min_c=t_min,
            target_temp_max_c=t_max,
            min_ventilation_pct=v_min,
        )
        for idx, (name, code, ztype, cap, area, t_min, t_max, v_min) in enumerate(
            _build_zone_specs_from_templates(airport)
        )
    ]

    # Controller tries an illegally low ventilation (10.0%); zone floors must still be respected
    t0 = datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc)
    sim_low = ThermalRCBuildingSimulator(airport, settings)
    sim_low.reset(seed=11, start_time=t0)
    res_low = sim_low.step(SimulationAction(setpoint_c=22.5, ventilation_pct=10.0))

    zones_low = res_low.zone_readings
    assert len(zones_low) == 4
    # All four airport zones have distinct demand-controlled ventilation percentages
    assert len({float(z["ventilation_pct"]) for z in zones_low}) == 4

    safe_floor_by_code = {
        z.zone_code: max(settings.ventilation_min_pct, z.min_ventilation_pct)
        for z in airport.zones
    }
    for z in zones_low:
        assert float(z["ventilation_pct"]) >= safe_floor_by_code[str(z["zone_code"])]
        assert float(z["ventilation_pct"]) <= 100.0

    # Area-weighted ventilation reflects zone outputs and never violates building minimum
    weighted_vent = compute_zone_weighted_ventilation(zones_low, airport, settings)
    assert weighted_vent >= settings.ventilation_min_pct
    assert min(float(z["ventilation_pct"]) for z in zones_low) <= weighted_vent <= max(
        float(z["ventilation_pct"]) for z in zones_low
    )

    # Arrival flight event smoothly elevates Baggage Claim (T1-BAG) ventilation
    flight_time = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
    arrival_event = BuildingEvent(
        building_id=1,
        event_category="flight",
        title="EW-888 Heavy Arrival",
        flight_number="EW-888",
        direction="arrival",
        zone_code="T1-BAG",
        scheduled_time=flight_time,
        estimated_time=flight_time,
        expected_occupants=480,
    )
    sim_plain = ThermalRCBuildingSimulator(airport, settings)
    sim_plain.reset(seed=11, start_time=t0)
    sim_ev = ThermalRCBuildingSimulator(airport, settings)
    sim_ev.reset(seed=11, start_time=t0)

    bag_vents_ev = []
    bag_vent_at_arrival_plain = None
    bag_vent_at_arrival_ev = None
    for step_idx in range(3):
        ts_step = t0 + timedelta(hours=step_idx + 1)
        plain_res = sim_plain.step(SimulationAction(setpoint_c=22.5, ventilation_pct=45.0))
        ev_res = sim_ev.step(
            SimulationAction(setpoint_c=22.5, ventilation_pct=45.0),
            events=[arrival_event],
        )
        bag_ev_val = next(float(z["ventilation_pct"]) for z in ev_res.zone_readings if z["zone_code"] == "T1-BAG")
        bag_vents_ev.append(bag_ev_val)
        if ts_step == flight_time:
            bag_vent_at_arrival_plain = next(
                float(z["ventilation_pct"]) for z in plain_res.zone_readings if z["zone_code"] == "T1-BAG"
            )
            bag_vent_at_arrival_ev = bag_ev_val

    assert bag_vent_at_arrival_ev is not None and bag_vent_at_arrival_plain is not None
    assert bag_vent_at_arrival_ev > bag_vent_at_arrival_plain + 5.0
    for prev_v, next_v in zip(bag_vents_ev, bag_vents_ev[1:]):
        assert abs(next_v - prev_v) <= 25.0
