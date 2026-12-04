from datetime import datetime, timedelta, timezone

import pytest

from app.database.seed import create_default_zones_and_settings
from app.models.building import Building
from app.services.events_service import (
    compute_event_aware_disturbances,
    create_building_event,
    ensure_default_events_seeded,
    update_building_event,
)
from app.services.preconditioning_service import analyze_and_recommend_preconditioning


def test_airport_flight_delay_and_event_aware_occupancy(db_session):
    airport = Building(
        name="Test Airport",
        building_type="airport",
        location="Bengaluru",
        capacity=3000,
        num_zones=4,
        floor_area_sqm=35000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=35.0,
        hvac_capacity_kw=850.0,
        base_load_kw=180.0,
    )
    db_session.add(airport)
    db_session.flush()
    settings = create_default_zones_and_settings(db_session, airport)
    db_session.commit()

    base_time = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    # Schedule flight arrival at 15:00 with 60 min delay -> estimated 16:00
    ev = create_building_event(
        db_session,
        airport,
        {
            "event_category": "flight",
            "title": "AI-502 International Widebody Arrival",
            "flight_number": "AI-502",
            "direction": "arrival",
            "terminal": "Terminal 1",
            "delay_minutes": 60,
            "zone_code": "T1-CONC",
            "scheduled_time": base_time + timedelta(hours=4),
            "expected_occupants": 900,
        },
    )
    assert ev.estimated_time.replace(tzinfo=timezone.utc) == base_time + timedelta(hours=5)

    # Update delay to 0 min -> shifts estimated time back to 15:00
    updated = update_building_event(db_session, ev, {"delay_minutes": 0})
    assert updated.estimated_time.replace(tzinfo=timezone.utc) == base_time + timedelta(hours=4)

    disturbances = compute_event_aware_disturbances(
        db_session, airport, settings, start_time=base_time, horizon_hours=8
    )
    assert len(disturbances) == 8
    # Hour index 3 (timestamp 15:00 UTC) should include the flight passenger surge
    occ_at_15 = disturbances[3].occupancy_count
    occ_at_12 = disturbances[0].occupancy_count
    assert occ_at_15 > occ_at_12


def test_hotel_pms_events_and_tariff_aware_preconditioning(db_session):
    hotel = Building(
        name="Test Grand Hotel",
        building_type="hotel",
        location="Mumbai",
        capacity=800,
        num_zones=4,
        floor_area_sqm=18000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.0,
        min_ventilation_pct=30.0,
        hvac_capacity_kw=450.0,
        base_load_kw=90.0,
    )
    db_session.add(hotel)
    db_session.flush()
    settings = create_default_zones_and_settings(db_session, hotel)
    db_session.commit()

    ensure_default_events_seeded(db_session, hotel)
    base_time = datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc)
    # Add conference + check-in surge at 15:00 (on-peak tariff starts at 14:00)
    create_building_event(
        db_session,
        hotel,
        {
            "event_category": "hotel_pms",
            "title": "Annual Tech Summit Check-in & Keynote",
            "pms_event_type": "conference",
            "room_occupancy_pct": 92.0,
            "zone_code": "HT-CONF",
            "scheduled_time": base_time + timedelta(hours=4),
            "expected_occupants": 520,
        },
    )

    plans = analyze_and_recommend_preconditioning(
        db_session,
        hotel,
        settings,
        start_time=base_time,
        current_indoor_temp_c=23.2,
        lookahead_hours=10,
        mode="manual_approval",
    )
    assert len(plans) >= 1
    plan = plans[0]
    assert settings.temp_min_c <= plan.recommended_setpoint_c <= settings.temp_max_c
    assert plan.precondition_start < plan.surge_timestamp
    assert plan.status == "pending_approval"
    assert plan.safety_status in {"PERMITTED", "CORRECTED"}
