from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.seed import seed_database
from app.database.session import get_db
from app.main import create_app


@pytest.fixture()
def prompt2_client(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "prompt2_test.db"
    rl_dir = tmp_path / "rl_models"
    monkeypatch.setenv("RL_MODELS_DIR", rl_dir.as_posix())
    get_settings.cache_clear()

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
        yield client

    get_settings.cache_clear()
    engine.dispose()


def _headers(client: TestClient) -> dict:
    settings = get_settings()
    resp = client.post(
        "/api/auth/login",
        json={
            "email": settings.DEMO_USER_EMAIL,
            "password": settings.DEMO_USER_PASSWORD,
        },
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_prompt2_complete_14_step_end_to_end_workflow(prompt2_client: TestClient):
    client = prompt2_client
    headers = _headers(client)

    # Step 2: Select seeded Airport and Hotel
    buildings = client.get("/api/buildings", headers=headers).json()
    airport = next(b for b in buildings if b["building_type"] == "airport")
    hotel = next(b for b in buildings if b["building_type"] == "hotel")
    a_id = airport["id"]
    h_id = hotel["id"]

    # Step 3 & 4: Start simulation & read sensor/occupancy data
    sim = client.post(
        "/api/simulation/start",
        headers=headers,
        json={"building_id": a_id, "speed_multiplier": 2.0, "steps_to_advance": 2},
    )
    assert sim.status_code == 200
    assert sim.json()["generated_steps"] == 2

    # Step 5: Event-aware energy demand forecast
    fc = client.post(
        "/api/forecast/generate",
        headers=headers,
        json={"building_id": a_id, "horizon_hours": 12},
    )
    assert fc.status_code == 201
    assert len(fc.json()["points"]) == 12

    # Step 6: Flight schedule & Hotel PMS events CRUD
    flight_list = client.get(f"/api/events/{a_id}", headers=headers)
    assert flight_list.status_code == 200
    assert len(flight_list.json()) >= 1

    new_flight = client.post(
        f"/api/events/{a_id}",
        headers=headers,
        json={
            "event_category": "flight",
            "title": "EW-990 Evening Charter Arrival",
            "flight_number": "EW-990",
            "direction": "arrival",
            "terminal": "Terminal 1",
            "delay_minutes": 15,
            "zone_code": "T1-CONC",
            "scheduled_time": (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(),
            "expected_occupants": 540,
        },
    )
    assert new_flight.status_code == 201
    ev_id = new_flight.json()["id"]

    upd_flight = client.put(
        f"/api/events/{ev_id}",
        headers=headers,
        json={"delay_minutes": 30},
    )
    assert upd_flight.status_code == 200
    assert upd_flight.json()["delay_minutes"] == 30

    hotel_events = client.get(f"/api/events/{h_id}", headers=headers)
    assert hotel_events.status_code == 200
    assert any(e["event_category"] == "hotel_pms" for e in hotel_events.json())

    # Step 7: Pre-conditioning analyze & recommend (manual_approval generates approval item)
    pre_analyze = client.post(
        "/api/preconditioning/analyze",
        headers=headers,
        json={"building_id": a_id, "lookahead_hours": 12},
    )
    assert pre_analyze.status_code == 200
    assert len(pre_analyze.json()) >= 1

    pre_rec = client.post(
        "/api/preconditioning/recommend",
        headers=headers,
        json={"building_id": a_id, "lookahead_hours": 12, "mode": "manual_approval"},
    )
    assert pre_rec.status_code == 201
    assert len(pre_rec.json()) >= 1

    pre_hist = client.get(f"/api/preconditioning/history/{a_id}", headers=headers)
    assert pre_hist.status_code == 200
    assert len(pre_hist.json()) >= 1

    # Human approval queue + safety-bounded override
    approvals = client.get(f"/api/approvals?building_id={a_id}", headers=headers)
    assert approvals.status_code == 200
    assert len(approvals.json()) >= 1
    app_id = approvals.json()[0]["id"]
    # Try an unsafe manual override setpoint 13.0 °C -> safety shield clamps safely!
    approved = client.post(
        f"/api/approvals/{app_id}/approve",
        headers=headers,
        json={"override_setpoint_c": 13.0, "decision_notes": "Operator test override"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "overridden"
    assert approved.json()["override_setpoint_c"] >= 21.0

    # Step 8: RL status, SAC training, metrics, evaluation, and Hybrid MPC + RL
    rl_before = client.get(f"/api/rl/status?building_id={a_id}", headers=headers)
    assert rl_before.status_code == 200
    assert rl_before.json()["is_trained"] is False

    rl_train = client.post(
        "/api/rl/train",
        headers=headers,
        json={"building_id": a_id, "total_timesteps": 500, "seed": 42},
    )
    assert rl_train.status_code == 201
    assert rl_train.json()["is_trained"] is True

    rl_metrics = client.get(f"/api/rl/metrics?building_id={a_id}", headers=headers)
    assert rl_metrics.status_code == 200
    assert len(rl_metrics.json()) >= 1

    rl_eval = client.post(
        "/api/rl/evaluate",
        headers=headers,
        json={"building_id": a_id, "episodes": 1, "seed": 99},
    )
    assert rl_eval.status_code == 200
    assert rl_eval.json()["eval_mean_energy_kwh"] > 0

    hybrid_run = client.post(
        "/api/optimization/run",
        headers=headers,
        json={"building_id": a_id, "controller_mode": "HYBRID", "horizon_hours": 6},
    )
    assert hybrid_run.status_code == 201
    assert hybrid_run.json()["actual_mode"] in {"HYBRID", "MPC"}

    # Step 9: Deterministic Safety Shield validation & audit history
    bad_action = client.post(
        "/api/safety/validate",
        headers=headers,
        json={
            "building_id": a_id,
            "source_controller": "RL",
            "proposed_setpoint_c": 12.0,
            "proposed_ventilation_pct": 5.0,
        },
    )
    assert bad_action.status_code == 200
    assert bad_action.json()["decision"] == "CORRECTED"
    assert bad_action.json()["final_setpoint_c"] >= 21.0
    assert bad_action.json()["final_ventilation_pct"] >= 35.0

    safety_hist = client.get(f"/api/safety/history/{a_id}", headers=headers)
    assert safety_hist.status_code == 200
    assert len(safety_hist.json()) >= 1

    safety_status = client.get(f"/api/safety/status/{a_id}", headers=headers)
    assert safety_status.status_code == 200
    assert safety_status.json()["corrected_count"] >= 1

    # Step 11 & 12: IPMVP-style Counterfactual Dual-Simulation Twin
    ver_run = client.post(
        "/api/verification/run",
        headers=headers,
        json={
            "building_id": a_id,
            "reporting_controller": "HYBRID",
            "duration_hours": 12,
            "seed": 42,
        },
    )
    assert ver_run.status_code == 201
    v_id = ver_run.json()["id"]
    assert ver_run.json()["comparable"] is True
    assert len(ver_run.json()["hourly_comparison"]) == 12

    ver_detail = client.get(f"/api/verification/{v_id}", headers=headers)
    assert ver_detail.status_code == 200

    ver_compare = client.get(f"/api/verification/compare/{v_id}", headers=headers)
    assert ver_compare.status_code == 200
    assert "savings" in ver_compare.json()

    # Reject incomparable cross-building comparison
    ver_hotel = client.post(
        "/api/verification/run",
        headers=headers,
        json={
            "building_id": h_id,
            "reporting_controller": "MPC",
            "duration_hours": 12,
            "seed": 42,
        },
    )
    assert ver_hotel.status_code == 201
    bad_cmp = client.get(
        f"/api/verification/compare/{v_id}?against_run_id={ver_hotel.json()['id']}",
        headers=headers,
    )
    assert bad_cmp.status_code == 422

    # Step 14: Performance Report creation + CSV & PDF download
    rep_create = client.post(
        f"/api/reports/{a_id}",
        headers=headers,
        json={"controller_filter": "ALL", "verification_run_id": v_id},
    )
    assert rep_create.status_code == 201
    r_id = rep_create.json()["id"]

    csv_dl = client.get(f"/api/reports/{r_id}/download?format=csv", headers=headers)
    assert csv_dl.status_code == 200
    assert "Energy Savings" in csv_dl.text

    pdf_dl = client.get(f"/api/reports/{r_id}/download?format=pdf", headers=headers)
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF-")

    # External integration adapters & Open-Meteo fallback
    ext = client.get("/api/integrations/status", headers=headers)
    assert ext.status_code == 200
    assert len(ext.json()["adapters"]) >= 5

    weather = client.get(f"/api/integrations/weather/{a_id}", headers=headers)
    assert weather.status_code == 200
    assert weather.json()["source"] == "local_diurnal_fallback"

    # Delete test event cleanly
    del_ev = client.delete(f"/api/events/{ev_id}", headers=headers)
    assert del_ev.status_code == 204
