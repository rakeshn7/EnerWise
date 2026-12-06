from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.seed import seed_database
from app.database.session import get_db
from app.main import create_app
from app.models.telemetry import SensorReading


@pytest.fixture()
def api_client(tmp_path: Path):
    db_file = tmp_path / "integration_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with TestingSessionLocal() as db:
        seed_database(db)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal

    engine.dispose()


def _auth_headers(client: TestClient) -> dict:
    settings = get_settings()
    resp = client.post(
        "/api/auth/login",
        json={
            "email": settings.DEMO_USER_EMAIL,
            "password": settings.DEMO_USER_PASSWORD,
        },
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_authentication_register_login_and_protected_routes(api_client):
    client, _ = api_client

    # Protected route blocks unauthenticated requests
    unauth = client.get("/api/buildings")
    assert unauth.status_code == 401

    # Register new user
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "engineer@enerwise.io",
            "full_name": "Priya Nair",
            "password": "StrongPassword123!",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    assert reg.json()["user"]["email"] == "engineer@enerwise.io"

    # Duplicate registration blocked
    dup = client.post(
        "/api/auth/register",
        json={
            "email": "engineer@enerwise.io",
            "full_name": "Priya Nair",
            "password": "StrongPassword123!",
        },
    )
    assert dup.status_code == 409

    # Wrong password rejected
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "engineer@enerwise.io", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # /api/auth/me returns authenticated user
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["full_name"] == "Priya Nair"


def test_building_crud_and_validation(api_client):
    client, _ = api_client
    headers = _auth_headers(client)

    # Seeded Airport & Hotel exist
    listed = client.get("/api/buildings", headers=headers)
    assert listed.status_code == 200
    buildings = listed.json()
    assert len(buildings) >= 2
    types = {b["building_type"] for b in buildings}
    assert types == {"airport", "hotel"}

    # Invalid comfort range rejected cleanly
    invalid = client.post(
        "/api/buildings",
        headers=headers,
        json={
            "name": "Invalid Building",
            "building_type": "hotel",
            "location": "Delhi",
            "capacity": 300,
            "comfort_temp_min_c": 26.0,
            "comfort_temp_max_c": 22.0,
        },
    )
    assert invalid.status_code == 422

    # Create valid building
    created = client.post(
        "/api/buildings",
        headers=headers,
        json={
            "name": "Harbor View Business Hotel",
            "building_type": "hotel",
            "location": "Chennai, IN",
            "capacity": 600,
            "num_zones": 3,
            "floor_area_sqm": 14000.0,
            "operating_start_hour": 0,
            "operating_end_hour": 23,
            "comfort_temp_min_c": 21.0,
            "comfort_temp_max_c": 24.0,
            "min_ventilation_pct": 30.0,
            "hvac_capacity_kw": 360.0,
            "base_load_kw": 80.0,
        },
    )
    assert created.status_code == 201
    b_id = created.json()["id"]
    assert len(created.json()["zones"]) == 3

    # Update building
    updated = client.put(
        f"/api/buildings/{b_id}",
        headers=headers,
        json={"location": "Hyderabad, IN", "capacity": 650},
    )
    assert updated.status_code == 200
    assert updated.json()["location"] == "Hyderabad, IN"
    assert updated.json()["capacity"] == 650

    # Delete building
    deleted = client.delete(f"/api/buildings/{b_id}", headers=headers)
    assert deleted.status_code == 204
    missing = client.get(f"/api/buildings/{b_id}", headers=headers)
    assert missing.status_code == 404


def test_end_to_end_simulation_database_forecast_controller_analytics_flow(api_client):
    client, SessionLocal = api_client
    headers = _auth_headers(client)

    # Pick seeded Airport building
    buildings = client.get("/api/buildings", headers=headers).json()
    airport = next(b for b in buildings if b["building_type"] == "airport")
    b_id = airport["id"]

    # 1. Start simulation and advance 3 steps
    sim_start = client.post(
        "/api/simulation/start",
        headers=headers,
        json={"building_id": b_id, "speed_multiplier": 2.0, "steps_to_advance": 3},
    )
    assert sim_start.status_code == 200
    assert sim_start.json()["generated_steps"] == 3
    assert sim_start.json()["session"]["status"] == "running"

    # Verify DB persisted without duplicate timestamps
    with SessionLocal() as db:
        readings = db.scalars(
            select(SensorReading).where(SensorReading.building_id == b_id)
        ).all()
        timestamps = [r.recorded_at for r in readings]
        assert len(timestamps) == len(set(timestamps))

    # 2. Live monitoring reflects simulated telemetry, labels & differentiated zones
    current = client.get(f"/api/monitoring/current/{b_id}", headers=headers)
    assert current.status_code == 200
    assert current.json()["is_simulated"] is True
    assert "simulated" in current.json()["data_source_label"].lower()
    zones = current.json()["zone_breakdown"]
    assert len(zones) == 4
    assert len({z["occupancy_count"] for z in zones}) >= 3
    assert len({z["ventilation_pct"] for z in zones}) == 4
    assert len({z["hvac_power_kw"] for z in zones}) == 4
    assert all(z["ventilation_pct"] >= 35.0 for z in zones)
    sec_zone = next(z for z in zones if z["zone_code"] == "T1-SEC")
    assert sec_zone["ventilation_pct"] >= 45.0
    assert sum(z["occupancy_count"] for z in zones) == current.json()["current_reading"]["occupancy_count"]
    assert sum(z["hvac_power_kw"] for z in zones) == pytest.approx(
        current.json()["current_reading"]["hvac_power_kw"], abs=0.02
    )

    # Verify building-level persisted HVAC control action ventilation stays consistent with zones
    sim_hist = client.get(f"/api/optimization/history/{b_id}", headers=headers)
    assert sim_hist.status_code == 200
    latest_action = sim_hist.json()["control_actions"][0]
    zone_vents = [z["ventilation_pct"] for z in zones]
    assert min(zone_vents) - 1.0 <= latest_action["ventilation_pct"] <= max(zone_vents) + 1.0
    assert latest_action["ventilation_constraint_ok"] is True

    # Scheduling an arrival flight at current reading timestamp boosts Baggage Claim occupancy & ventilation
    cur_ts = current.json()["current_reading"]["recorded_at"]
    bag_before = next(z["occupancy_count"] for z in zones if z["zone_code"] == "T1-BAG")
    bag_vent_before = next(z["ventilation_pct"] for z in zones if z["zone_code"] == "T1-BAG")
    flight_ev = client.post(
        f"/api/events/{b_id}",
        headers=headers,
        json={
            "event_category": "flight",
            "title": "EW-777 Heavy Arrival Surge",
            "flight_number": "EW-777",
            "direction": "arrival",
            "terminal": "Terminal 1",
            "delay_minutes": 0,
            "zone_code": "T1-BAG",
            "scheduled_time": cur_ts,
            "expected_occupants": 450,
        },
    )
    assert flight_ev.status_code == 201
    after_ev = client.get(f"/api/monitoring/current/{b_id}", headers=headers)
    assert after_ev.status_code == 200
    bag_after = next(
        z["occupancy_count"] for z in after_ev.json()["zone_breakdown"] if z["zone_code"] == "T1-BAG"
    )
    bag_vent_after = next(
        z["ventilation_pct"] for z in after_ev.json()["zone_breakdown"] if z["zone_code"] == "T1-BAG"
    )
    assert bag_after > bag_before
    assert bag_vent_after > bag_vent_before

    # Occupancy & events endpoint
    occ = client.get(f"/api/monitoring/occupancy/{b_id}", headers=headers)
    assert occ.status_code == 200
    assert len(occ.json()["upcoming_occupancy"]) == 12

    # Stop simulation
    sim_stop = client.post(
        "/api/simulation/stop", headers=headers, json={"building_id": b_id}
    )
    assert sim_stop.status_code == 200
    assert sim_stop.json()["status"] == "stopped"

    # 3. Generate 6h, 12h, and 24h forecasts
    for horizon in (6, 12, 24):
        fc = client.post(
            "/api/forecast/generate",
            headers=headers,
            json={"building_id": b_id, "horizon_hours": horizon},
        )
        assert fc.status_code == 201
        fc_data = fc.json()
        assert len(fc_data["points"]) == horizon
        assert fc_data["mae_kw"] is not None

    latest_fc = client.get(f"/api/forecast/{b_id}", headers=headers)
    assert latest_fc.status_code == 200
    assert len(latest_fc.json()["points"]) == 24

    # 4. Run RBC and MPC controllers
    rbc_run = client.post(
        "/api/optimization/run",
        headers=headers,
        json={"building_id": b_id, "controller_mode": "RBC", "horizon_hours": 6},
    )
    assert rbc_run.status_code == 201
    assert rbc_run.json()["actual_mode"] == "RBC"

    mpc_run = client.post(
        "/api/optimization/run",
        headers=headers,
        json={"building_id": b_id, "controller_mode": "MPC", "horizon_hours": 6},
    )
    assert mpc_run.status_code == 201
    mpc_data = mpc_run.json()
    assert mpc_data["actual_mode"] == "MPC"
    assert mpc_data["comfort_constraint_ok"] is True
    assert mpc_data["ventilation_constraint_ok"] is True
    assert len(mpc_data["trajectory"]) == 6

    opt_hist = client.get(f"/api/optimization/history/{b_id}", headers=headers)
    assert opt_hist.status_code == 200
    assert len(opt_hist.json()["runs"]) >= 2
    assert len(opt_hist.json()["control_actions"]) >= 2

    # 5. Analytics & Settings verification
    summary = client.get(f"/api/analytics/summary/{b_id}?period_hours=72", headers=headers)
    assert summary.status_code == 200
    s_data = summary.json()
    assert s_data["total_energy_kwh"] > 0
    assert s_data["total_cost"] > 0
    assert s_data["total_co2_kg"] > 0
    assert s_data["peak_demand_kw"] > 0

    energy_ts = client.get(f"/api/analytics/energy/{b_id}", headers=headers)
    assert energy_ts.status_code == 200
    assert energy_ts.json()["records_count"] >= 72

    cost_ts = client.get(f"/api/analytics/cost/{b_id}", headers=headers)
    assert cost_ts.status_code == 200
    assert cost_ts.json()["total_cost"] > 0

    co2_ts = client.get(f"/api/analytics/emissions/{b_id}", headers=headers)
    assert co2_ts.status_code == 200
    assert co2_ts.json()["total_co2_kg"] > 0

    # Update settings & verify emission factor persists
    upd_settings = client.put(
        f"/api/settings/{b_id}",
        headers=headers,
        json={"grid_emission_factor_kg_per_kwh": 0.50, "mpc_horizon_hours": 12},
    )
    assert upd_settings.status_code == 200
    assert upd_settings.json()["grid_emission_factor_kg_per_kwh"] == pytest.approx(0.50)

    # Alerts & Swagger docs
    alerts_resp = client.get(f"/api/alerts/{b_id}", headers=headers)
    assert alerts_resp.status_code == 200
    assert len(alerts_resp.json()) >= 1
    first_alert_id = alerts_resp.json()[0]["id"]
    resolved = client.post(f"/api/alerts/{first_alert_id}/resolve", headers=headers)
    assert resolved.status_code == 200
    assert resolved.json()["is_resolved"] is True

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["database_connected"] is True

    docs = client.get("/docs")
    assert docs.status_code == 200
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
