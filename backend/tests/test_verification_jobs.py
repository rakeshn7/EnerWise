import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.rate_limit import reset_all_rate_limiters
from app.core.security import hash_password
from app.database.base import Base
from app.database.seed import seed_database
from app.database.session import get_db
from app.main import create_app
from app.models.advanced import VerificationJob, VerificationRun
from app.models.user import User
from app.services.verification_jobs import wait_for_active_verification_jobs


@pytest.fixture()
def jobs_client(tmp_path: Path, monkeypatch):
    reset_all_rate_limiters()
    db_file = tmp_path / "jobs_test.db"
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
        db.add(
            User(
                email="viewer.jobs@enerwise.io",
                full_name="Read Only Viewer",
                hashed_password=hash_password("ViewerPass2026!"),
                role="viewer",
                is_active=True,
            )
        )
        db.add(
            User(
                email="other.fm@enerwise.io",
                full_name="Other Manager",
                hashed_password=hash_password("OtherPass2026!"),
                role="facility_manager",
                is_active=True,
            )
        )
        db.commit()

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

    wait_for_active_verification_jobs(timeout=10.0)
    reset_all_rate_limiters()
    get_settings.cache_clear()
    engine.dispose()


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _poll_until_terminal(client: TestClient, headers: dict, job_id: str, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/verification/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["status"] in {"completed", "failed"}:
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s")


def test_verification_job_lifecycle_determinism_and_sync_parity(jobs_client):
    client, _ = jobs_client
    settings = get_settings()
    headers = _login(client, settings.DEMO_USER_EMAIL, settings.DEMO_USER_PASSWORD)

    submit = client.post(
        "/api/verification/jobs",
        headers=headers,
        json={
            "building_id": 1,
            "reporting_controller": "MPC",
            "duration_hours": 12,
            "seed": 77,
        },
    )
    assert submit.status_code == 202, submit.text
    job_payload = submit.json()
    assert job_payload["deduplicated"] is False
    assert job_payload["total_steps"] == 12

    completed = _poll_until_terminal(client, headers, job_payload["job_id"])
    assert completed["status"] == "completed"
    assert completed["progress_pct"] == 100
    assert completed["completed_steps"] == 12
    assert completed["result"] is not None
    async_run = completed["result"]
    assert async_run["comparable"] is True
    assert len(async_run["hourly_comparison"]) == 12

    # Backward-compatible synchronous endpoint matches seeded reproducibility
    sync = client.post(
        "/api/verification/run",
        headers=headers,
        json={
            "building_id": 1,
            "reporting_controller": "MPC",
            "duration_hours": 12,
            "seed": 77,
        },
    )
    assert sync.status_code == 201, sync.text
    sync_run = sync.json()
    assert sync_run["ai_energy_kwh"] == pytest.approx(async_run["ai_energy_kwh"], rel=1e-4)
    assert sync_run["rbc_energy_kwh"] == pytest.approx(async_run["rbc_energy_kwh"], rel=1e-4)


def test_duplicate_verification_job_submission_is_deduplicated(jobs_client, monkeypatch):
    client, SessionLocal = jobs_client
    settings = get_settings()
    headers = _login(client, settings.DEMO_USER_EMAIL, settings.DEMO_USER_PASSWORD)

    # Hold worker briefly so both sequential HTTP POSTs observe an active in-flight job
    from app.services import verification_jobs as vj

    orig_fn = vj.run_counterfactual_verification

    def slow_verify(*args, **kwargs):
        time.sleep(0.3)
        return orig_fn(*args, **kwargs)

    monkeypatch.setattr(vj, "run_counterfactual_verification", slow_verify)

    before_count = 0
    with SessionLocal() as db:
        before_count = len(db.scalars(select(VerificationRun).where(VerificationRun.building_id == 1)).all())

    first = client.post(
        "/api/verification/jobs",
        headers=headers,
        json={"building_id": 1, "reporting_controller": "HYBRID", "duration_hours": 12, "seed": 99},
    )
    assert first.status_code == 202
    second = client.post(
        "/api/verification/jobs",
        headers=headers,
        json={"building_id": 1, "reporting_controller": "HYBRID", "duration_hours": 12, "seed": 99},
    )
    assert second.status_code == 202
    assert second.json()["job_id"] == first.json()["job_id"]
    assert second.json()["deduplicated"] is True

    terminal = _poll_until_terminal(client, headers, first.json()["job_id"])
    assert terminal["status"] == "completed"

    with SessionLocal() as db:
        after_count = len(db.scalars(select(VerificationRun).where(VerificationRun.building_id == 1)).all())
    assert after_count == before_count + 1


def test_verification_job_failure_handling_untrained_rl_and_authorization(jobs_client, monkeypatch):
    client, _ = jobs_client
    settings = get_settings()
    fm_headers = _login(client, settings.DEMO_USER_EMAIL, settings.DEMO_USER_PASSWORD)
    viewer_headers = _login(client, "viewer.jobs@enerwise.io", "ViewerPass2026!")
    other_headers = _login(client, "other.fm@enerwise.io", "OtherPass2026!")

    # Untrained standalone RL fails immediately with 400
    untrained_rl = client.post(
        "/api/verification/jobs",
        headers=fm_headers,
        json={"building_id": 1, "reporting_controller": "RL", "duration_hours": 12, "seed": 42},
    )
    assert untrained_rl.status_code == 400
    assert "trained" in untrained_rl.json()["detail"].lower()

    # Viewer cannot launch write job (403)
    viewer_block = client.post(
        "/api/verification/jobs",
        headers=viewer_headers,
        json={"building_id": 1, "reporting_controller": "MPC", "duration_hours": 12, "seed": 42},
    )
    assert viewer_block.status_code == 403

    # Unknown job ID returns 404
    assert client.get("/api/verification/jobs/nonexistent-job-id", headers=fm_headers).status_code == 404

    # Simulated runtime error marks job failed cleanly without leaking tracebacks
    from app.services import verification_jobs as vj

    def broken_verify(*args, **kwargs):
        raise RuntimeError("secret-internal-stacktrace-should-not-leak")

    monkeypatch.setattr(vj, "run_counterfactual_verification", broken_verify)
    bad_submit = client.post(
        "/api/verification/jobs",
        headers=fm_headers,
        json={"building_id": 1, "reporting_controller": "MPC", "duration_hours": 12, "seed": 555},
    )
    assert bad_submit.status_code == 202
    failed = _poll_until_terminal(client, fm_headers, bad_submit.json()["job_id"])
    assert failed["status"] == "failed"
    assert failed["result"] is None
    assert "internal" in (failed["error_message"] or "").lower()
    assert "secret-internal-stacktrace" not in (failed["error_message"] or "")

    # Private building verification job is isolated against cross-user IDOR polling
    priv_b = client.post(
        "/api/buildings",
        headers=other_headers,
        json={
            "name": "Private Tower",
            "building_type": "hotel",
            "location": "Delhi, IN",
            "capacity": 300,
            "num_zones": 2,
            "floor_area_sqm": 6000.0,
            "operating_start_hour": 0,
            "operating_end_hour": 23,
            "comfort_temp_min_c": 21.0,
            "comfort_temp_max_c": 24.0,
            "min_ventilation_pct": 30.0,
            "hvac_capacity_kw": 250.0,
            "hvac_cop": 3.2,
            "thermal_resistance": 2.5,
            "thermal_capacitance": 15.0,
            "base_load_kw": 50.0,
        },
    )
    assert priv_b.status_code == 201
    priv_id = priv_b.json()["id"]
    monkeypatch.undo()
    priv_job = client.post(
        "/api/verification/jobs",
        headers=other_headers,
        json={"building_id": priv_id, "reporting_controller": "MPC", "duration_hours": 12, "seed": 42},
    )
    assert priv_job.status_code == 202
    priv_job_id = priv_job.json()["job_id"]
    assert client.get(f"/api/verification/jobs/{priv_job_id}", headers=fm_headers).status_code == 403
    _poll_until_terminal(client, other_headers, priv_job_id)


def test_interrupted_and_stale_verification_job_recovery(jobs_client, monkeypatch):
    from datetime import timedelta
    from app.core.security import utc_now
    from app.services import verification_jobs as vj

    client, SessionLocal = jobs_client
    settings = get_settings()
    fm_headers = _login(client, settings.DEMO_USER_EMAIL, settings.DEMO_USER_PASSWORD)
    other_headers = _login(client, "other.fm@enerwise.io", "OtherPass2026!")

    # Create a private building owned by other_fm and an orphaned job created before process startup
    priv_b = client.post(
        "/api/buildings",
        headers=other_headers,
        json={
            "name": "Restart Recovery Tower",
            "building_type": "hotel",
            "location": "Mumbai, IN",
            "capacity": 250,
            "num_zones": 2,
            "floor_area_sqm": 5000.0,
            "operating_start_hour": 0,
            "operating_end_hour": 23,
            "comfort_temp_min_c": 21.0,
            "comfort_temp_max_c": 24.0,
            "min_ventilation_pct": 30.0,
            "hvac_capacity_kw": 220.0,
            "hvac_cop": 3.2,
            "thermal_resistance": 2.4,
            "thermal_capacitance": 14.0,
            "base_load_kw": 45.0,
        },
    )
    assert priv_b.status_code == 201
    priv_id = priv_b.json()["id"]

    with SessionLocal() as db:
        orphaned = VerificationJob(
            id="orphaned-restart-job-1",
            building_id=priv_id,
            reporting_controller="MPC",
            duration_hours=12,
            seed=123,
            status="running",
            progress_pct=25,
            completed_steps=3,
            total_steps=12,
            created_at=utc_now() - timedelta(minutes=2),
            updated_at=utc_now() - timedelta(minutes=2),
        )
        stale_dedup = VerificationJob(
            id="stale-dedup-job-2",
            building_id=1,
            reporting_controller="MPC",
            duration_hours=12,
            seed=888,
            status="running",
            progress_pct=0,
            completed_steps=0,
            total_steps=12,
            created_at=utc_now() - timedelta(minutes=15),
            updated_at=utc_now() - timedelta(minutes=15),
        )
        db.add(orphaned)
        db.add(stale_dedup)
        db.commit()

    monkeypatch.setattr(vj, "_PROCESS_STARTED_AT", utc_now())

    # Unauthorized poll returns 403 without modifying the orphaned job state
    assert client.get("/api/verification/jobs/orphaned-restart-job-1", headers=fm_headers).status_code == 403
    with SessionLocal() as db:
        still_running = db.get(VerificationJob, "orphaned-restart-job-1")
        assert still_running is not None and still_running.status == "running"

    # Authorized owner poll detects the orphaned pre-restart job and marks it failed
    recovered = client.get("/api/verification/jobs/orphaned-restart-job-1", headers=other_headers)
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "failed"
    assert "restart" in (recovered.json()["error_message"] or "").lower()

    # Stale entry inside in-memory _ACTIVE_DEDUP_KEYS must not shadow a fresh job submission
    with vj._JOB_LOCK:
        vj._ACTIVE_DEDUP_KEYS[(1, "MPC", 12, 888)] = "stale-dedup-job-2"

    fresh = client.post(
        "/api/verification/jobs",
        headers=fm_headers,
        json={"building_id": 1, "reporting_controller": "MPC", "duration_hours": 12, "seed": 888},
    )
    assert fresh.status_code == 202
    assert fresh.json()["job_id"] != "stale-dedup-job-2"
    assert fresh.json()["deduplicated"] is False
    done = _poll_until_terminal(client, fm_headers, fresh.json()["job_id"])
    assert done["status"] == "completed"
