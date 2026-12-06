from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import httpx
import jwt
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.rate_limit import reset_all_rate_limiters, rl_job_guard
from app.core.security import create_access_token, hash_password, utc_now
from app.database.base import Base
from app.database.seed import seed_database
from app.database.session import get_db
from app.main import create_app
from app.models.building import Building
from app.models.security import RevokedToken, SecurityAuditLog
from app.models.user import User
from app.rl.trainer import get_metadata_path, get_model_path


@pytest.fixture(scope="module")
def _seed_template_db(tmp_path_factory) -> Path:
    db_file = tmp_path_factory.mktemp("sec_tpl") / "template.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestingSessionLocal() as s:
        seed_database(s)
        s.add(
            User(
                email="admin.sec@enerwise.io",
                full_name="Security Admin",
                hashed_password=hash_password("AdminPass2026!"),
                role="admin",
                is_active=True,
            )
        )
        s.add(
            User(
                email="viewer.sec@enerwise.io",
                full_name="Audit Viewer",
                hashed_password=hash_password("ViewerPass2026!"),
                role="viewer",
                is_active=True,
            )
        )
        s.add(
            User(
                email="inactive.sec@enerwise.io",
                full_name="Disabled User",
                hashed_password=hash_password("InactivePass2026!"),
                role="facility_manager",
                is_active=False,
            )
        )
        s.commit()
    engine.dispose()
    return db_file


@pytest.fixture()
def sec_client(tmp_path: Path, _seed_template_db: Path):
    reset_all_rate_limiters()
    db_file = tmp_path / "sec_test.db"
    shutil.copy2(_seed_template_db, db_file)
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal, app

    engine.dispose()
    reset_all_rate_limiters()


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_unauthenticated_access_blocked_and_secrets_never_exposed(sec_client):
    client, _, _ = sec_client
    protected_gets = [
        "/api/auth/me",
        "/api/buildings",
        "/api/monitoring/current/1",
        "/api/analytics/summary/1",
        "/api/optimization/history/1",
        "/api/safety/history/1",
        "/api/verification/history/1",
        "/api/reports/1",
        "/api/approvals",
        "/api/admin/users",
    ]
    for path in protected_gets:
        res = client.get(path)
        assert res.status_code == 401, f"Expected 401 on {path}, got {res.status_code}"

    # Verify weak passwords fail registration
    for weak_pw in ["short", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"]:
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "weak@enerwise.io",
                "full_name": "Weak Test",
                "password": weak_pw,
            },
        )
        assert reg.status_code == 422

    # Valid registration always assigns facility_manager even if tampered payload sent
    ok_reg = client.post(
        "/api/auth/register",
        json={
            "email": "manager.a@enerwise.io",
            "full_name": "Manager Alpha",
            "password": "StrongPassword2026!",
            "role": "admin",
        },
    )
    assert ok_reg.status_code == 201
    body = ok_reg.json()
    assert body["user"]["role"] == "facility_manager"
    assert "hashed_password" not in body["user"]
    assert "refresh_token" in body
    assert get_settings().JWT_SECRET_KEY not in ok_reg.text


def test_jwt_validation_expiration_refresh_and_logout_revocation(sec_client):
    client, SessionLocal, _ = sec_client
    settings = get_settings()

    tokens = _login(client, "facility.manager@enerwise.io", "EnerWiseDemo2026!")
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]

    # Refresh token cannot be used directly as a Bearer access token
    wrong_type = client.get("/api/auth/me", headers=_auth_header(refresh_token))
    assert wrong_type.status_code == 401

    # Expired token rejected
    expired_tok = create_access_token(
        "1", expires_delta=timedelta(minutes=-5)
    )
    assert client.get("/api/auth/me", headers=_auth_header(expired_tok)).status_code == 401

    # Tampered signature rejected
    tampered = access_token[:-4] + "XXXX"
    assert client.get("/api/auth/me", headers=_auth_header(tampered)).status_code == 401

    # Wrong issuer rejected
    bad_iss = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "iss": "untrusted-issuer",
            "jti": "bad-jti",
            "exp": utc_now() + timedelta(minutes=15),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    assert client.get("/api/auth/me", headers=_auth_header(bad_iss)).status_code == 401

    # Refresh exchange produces valid new access token
    refreshed = client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert refreshed.status_code == 200
    new_access = refreshed.json()["access_token"]
    assert client.get("/api/auth/me", headers=_auth_header(new_access)).status_code == 200

    # Logout revokes current access token and optional refresh token server-side
    logout_res = client.post(
        "/api/auth/logout",
        json={"refresh_token": refresh_token},
        headers=_auth_header(new_access),
    )
    assert logout_res.status_code == 200
    assert logout_res.json()["status"] == "logged_out"

    with SessionLocal() as s:
        revoked_count = len(s.scalars(select(RevokedToken)).all())
        assert revoked_count >= 2

    # Reusing logged-out token fails with 401
    reused = client.get("/api/auth/me", headers=_auth_header(new_access))
    assert reused.status_code == 401
    # Reusing logged-out refresh token also fails
    reused_ref = client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert reused_ref.status_code == 401


def test_login_enumeration_resistance_and_brute_force_lockout(sec_client):
    client, SessionLocal, _ = sec_client

    r_missing = client.post(
        "/api/auth/login",
        json={"email": "nobody@enerwise.io", "password": "WrongPassword1!"},
    )
    r_wrong = client.post(
        "/api/auth/login",
        json={"email": "facility.manager@enerwise.io", "password": "WrongPassword1!"},
    )
    r_inactive = client.post(
        "/api/auth/login",
        json={"email": "inactive.sec@enerwise.io", "password": "InactivePass2026!"},
    )
    # Identical generic status + detail prevent user enumeration
    assert r_missing.status_code == r_wrong.status_code == r_inactive.status_code == 401
    assert r_missing.json()["detail"] == r_wrong.json()["detail"] == r_inactive.json()["detail"]

    # Exceed brute-force threshold on dedicated email -> 429 rate limit
    for _ in range(5):
        client.post(
            "/api/auth/login",
            json={"email": "viewer.sec@enerwise.io", "password": "BadPassword123!"},
        )
    blocked = client.post(
        "/api/auth/login",
        json={"email": "viewer.sec@enerwise.io", "password": "ViewerPass2026!"},
    )
    assert blocked.status_code == 429

    with SessionLocal() as s:
        logs = s.scalars(select(SecurityAuditLog)).all()
        event_types = {row.event_type for row in logs}
        assert "login_failed" in event_types
        assert "rate_limit" in event_types


def test_idor_isolation_between_users_on_private_buildings(sec_client):
    client, _, _ = sec_client

    # User A registers & creates a private building
    user_a = client.post(
        "/api/auth/register",
        json={
            "email": "owner.a@enerwise.io",
            "full_name": "Owner A",
            "password": "OwnerAPass2026!",
        },
    ).json()
    headers_a = _auth_header(user_a["access_token"])

    user_b = client.post(
        "/api/auth/register",
        json={
            "email": "attacker.b@enerwise.io",
            "full_name": "Attacker B",
            "password": "AttackerBPass2026!",
        },
    ).json()
    headers_b = _auth_header(user_b["access_token"])

    created = client.post(
        "/api/buildings",
        headers=headers_a,
        json={
            "name": "Owner A Private Terminal",
            "building_type": "airport",
            "location": "Chennai, IN",
            "capacity": 1200,
            "num_zones": 3,
            "floor_area_sqm": 14000,
            "operating_start_hour": 0,
            "operating_end_hour": 23,
            "comfort_temp_min_c": 21.0,
            "comfort_temp_max_c": 24.5,
            "min_ventilation_pct": 35.0,
            "hvac_capacity_kw": 400.0,
            "hvac_cop": 3.4,
            "thermal_resistance": 2.7,
            "thermal_capacitance": 18.0,
            "base_load_kw": 110.0,
        },
    )
    assert created.status_code == 201
    private_id = created.json()["id"]

    # Owner A creates a report and an event on their building
    rep_a = client.post(
        f"/api/reports/{private_id}",
        headers=headers_a,
        json={"controller_filter": "ALL"},
    )
    assert rep_a.status_code == 201
    report_id = rep_a.json()["id"]

    ev_list = client.get(f"/api/events/{private_id}", headers=headers_a).json()
    event_id = ev_list[0]["id"]

    ver_list = client.get(f"/api/verification/history/{private_id}", headers=headers_a).json()
    ver_id = ver_list[0]["id"]

    # User B listing does NOT include User A's private building
    b_list = client.get("/api/buildings", headers=headers_b).json()
    assert all(b["id"] != private_id for b in b_list)

    # Every IDOR vector attempted by User B returns 403 Forbidden
    idor_checks = [
        ("GET", f"/api/buildings/{private_id}", None),
        ("PUT", f"/api/buildings/{private_id}", {"name": "Hijacked"}),
        ("DELETE", f"/api/buildings/{private_id}", None),
        ("GET", f"/api/monitoring/current/{private_id}", None),
        ("GET", f"/api/analytics/summary/{private_id}", None),
        ("GET", f"/api/settings/{private_id}", None),
        ("PUT", f"/api/settings/{private_id}", {"temp_max_c": 26.0}),
        ("GET", f"/api/events/{private_id}", None),
        ("PUT", f"/api/events/{event_id}", {"delay_minutes": 45}),
        ("DELETE", f"/api/events/{event_id}", None),
        ("POST", "/api/forecast/generate", {"building_id": private_id, "horizon_hours": 6}),
        ("POST", "/api/optimization/run", {"building_id": private_id, "controller_mode": "MPC"}),
        ("GET", f"/api/reports/{private_id}", None),
        ("GET", f"/api/reports/{report_id}/download?format=csv", None),
        ("GET", f"/api/verification/{ver_id}", None),
        ("GET", f"/api/verification/compare/1?against_run_id={ver_id}", None),
        ("GET", f"/api/rl/status?building_id={private_id}", None),
    ]
    for method, url, payload in idor_checks:
        res = client.request(method, url, headers=headers_b, json=payload)
        assert res.status_code == 403, f"IDOR check failed on {method} {url}: got {res.status_code}"


def test_rbac_viewer_write_block_and_admin_controls(sec_client):
    client, _, _ = sec_client

    viewer_tokens = _login(client, "viewer.sec@enerwise.io", "ViewerPass2026!")
    viewer_headers = _auth_header(viewer_tokens["access_token"])

    admin_tokens = _login(client, "admin.sec@enerwise.io", "AdminPass2026!")
    admin_headers = _auth_header(admin_tokens["access_token"])

    # Viewer can read shared demo building 1
    assert client.get("/api/buildings", headers=viewer_headers).status_code == 200
    assert client.get("/api/monitoring/current/1", headers=viewer_headers).status_code == 200
    assert client.get("/api/analytics/summary/1", headers=viewer_headers).status_code == 200
    reports = client.get("/api/reports/1", headers=viewer_headers).json()
    assert client.get(f"/api/reports/{reports[0]['id']}/download?format=csv", headers=viewer_headers).status_code == 200

    # Viewer cannot mutate state, create buildings, tune settings, run jobs, or access admin
    viewer_blocked = [
        ("POST", "/api/buildings", {"name": "Blocked Building", "building_type": "hotel", "location": "X", "capacity": 100, "num_zones": 2, "floor_area_sqm": 2000, "operating_start_hour": 0, "operating_end_hour": 23, "comfort_temp_min_c": 21, "comfort_temp_max_c": 24, "min_ventilation_pct": 30, "hvac_capacity_kw": 200, "hvac_cop": 3.2, "thermal_resistance": 2.5, "thermal_capacitance": 15, "base_load_kw": 50}),
        ("PUT", "/api/settings/1", {"temp_max_c": 25.0}),
        ("POST", "/api/events/1", {"event_category": "flight", "title": "FL-99", "scheduled_time": utc_now().isoformat(), "expected_occupants": 200, "zone_code": "T1-CONC"}),
        ("POST", "/api/optimization/run", {"building_id": 1, "controller_mode": "MPC"}),
        ("POST", "/api/safety/validate", {"building_id": 1, "source_controller": "MPC", "proposed_setpoint_c": 22.5, "proposed_ventilation_pct": 40}),
        ("POST", "/api/verification/run", {"building_id": 1, "reporting_controller": "MPC", "duration_hours": 12}),
        ("POST", "/api/simulation/start", {"building_id": 1, "steps_to_advance": 1}),
        ("GET", "/api/admin/users", None),
        ("GET", "/api/admin/security-logs", None),
    ]
    for method, url, payload in viewer_blocked:
        res = client.request(method, url, headers=viewer_headers, json=payload)
        assert res.status_code == 403, f"Viewer should get 403 on {method} {url}, got {res.status_code}"

    # Admin can list users, inspect security audit logs, and update a role
    users_res = client.get("/api/admin/users", headers=admin_headers)
    assert users_res.status_code == 200
    assert any(u["email"] == "viewer.sec@enerwise.io" for u in users_res.json())
    assert client.get("/api/admin/security-logs", headers=admin_headers).status_code == 200

    viewer_id = next(u["id"] for u in users_res.json() if u["email"] == "viewer.sec@enerwise.io")
    role_upd = client.put(
        f"/api/admin/users/{viewer_id}/role",
        headers=admin_headers,
        json={"role": "facility_manager"},
    )
    assert role_upd.status_code == 200
    assert role_upd.json()["role"] == "facility_manager"


def test_input_validation_sqli_oversize_body_upload_and_path_traversal(sec_client):
    client, _, _ = sec_client
    tokens = _login(client, "facility.manager@enerwise.io", "EnerWiseDemo2026!")
    headers = _auth_header(tokens["access_token"])

    # Invalid controller filter (SQLi probe) rejected cleanly with 422
    sqli_probe = client.get(
        "/api/analytics/energy/1",
        params={"controller": "MPC' OR 1=1;--"},
        headers=headers,
    )
    assert sqli_probe.status_code == 422

    # Oversized JSON payload (>2MB) rejected with 413
    oversized = '{"name": "' + ("A" * 2_200_000) + '"}'
    big_res = client.post(
        "/api/buildings",
        content=oversized,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert big_res.status_code == 413

    # Safe CSV dataset upload validation succeeds for clean CSV
    valid_csv = b"building_id,meter,timestamp,meter_reading\n1,0,2026-06-15 00:00:00,120.5\n"
    ok_upload = client.post(
        "/api/integrations/datasets/validate",
        headers=headers,
        data={"dataset_format": "ashrae_gep3"},
        files={"file": ("sample_ashrae.csv", io.BytesIO(valid_csv), "text/csv")},
    )
    assert ok_upload.status_code == 200
    assert ok_upload.json()["preview_rows"] == 1

    # Path traversal and non-CSV filenames are rejected with 400
    for bad_name in ["../../secret.csv", "subdir/data.csv", "payload.exe", "bad.csv\x00.txt"]:
        bad_upload = client.post(
            "/api/integrations/datasets/validate",
            headers=headers,
            data={"dataset_format": "ashrae_gep3"},
            files={"file": (bad_name, io.BytesIO(valid_csv), "text/csv")},
        )
        assert bad_upload.status_code == 400, f"Expected 400 for filename {bad_name!r}"

    # Direct RL path helpers reject invalid building IDs
    for bad_id in [0, -5, True]:
        with pytest.raises(ValueError):
            get_model_path(bad_id)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            get_metadata_path(bad_id)  # type: ignore[arg-type]


def test_security_headers_cors_concurrency_guard_and_safe_500_handler(sec_client):
    client, _, app = sec_client
    tokens = _login(client, "facility.manager@enerwise.io", "EnerWiseDemo2026!")
    headers = _auth_header(tokens["access_token"])

    # Security headers + allowed CORS origin
    health = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert health.status_code == 200
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"
    assert health.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "Permissions-Policy" in health.headers
    assert "Content-Security-Policy" in health.headers
    assert health.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"

    # Untrusted origin receives no Access-Control-Allow-Origin
    untrusted = client.get("/api/health", headers={"Origin": "https://evil.example.org"})
    assert untrusted.headers.get("Access-Control-Allow-Origin") is None

    # Active RL job concurrency guard returns 429 cleanly
    assert rl_job_guard.acquire("rl:1") is True
    try:
        busy = client.post(
            "/api/rl/train",
            headers=headers,
            json={"building_id": 1, "total_timesteps": 1000, "seed": 42},
        )
        assert busy.status_code == 429
    finally:
        rl_job_guard.release("rl:1")

    # Unhandled internal error never leaks stack traces or sensitive strings
    @app.get("/api/_test_boom")
    def _boom():
        raise RuntimeError("postgresql://admin:TopSecretDBPass@internal/db failed")

    with TestClient(app, raise_server_exceptions=False) as safe_client:
        boom_res = safe_client.get("/api/_test_boom")
        assert boom_res.status_code == 500
        assert boom_res.json() == {"detail": "An unexpected internal error occurred."}
        assert "TopSecretDBPass" not in boom_res.text
        assert "Traceback" not in boom_res.text


def test_part2_edge_cases_boundaries_empty_and_duplicate_requests(sec_client):
    client, SessionLocal, _ = sec_client
    tokens = _login(client, "facility.manager@enerwise.io", "EnerWiseDemo2026!")
    headers = _auth_header(tokens["access_token"])

    # Duplicate email registration -> 409
    dup = client.post(
        "/api/auth/register",
        json={
            "email": "facility.manager@enerwise.io",
            "full_name": "Duplicate User",
            "password": "StrongPassword2026!",
        },
    )
    assert dup.status_code == 409

    # Missing building/alert/report/event/approval -> 404
    assert client.get("/api/buildings/99999", headers=headers).status_code == 404
    assert client.post("/api/alerts/99999/resolve", headers=headers).status_code == 404
    assert client.get("/api/reports/99999/download?format=csv", headers=headers).status_code == 404
    assert client.put("/api/events/99999", headers=headers, json={"delay_minutes": 10}).status_code == 404
    assert client.post("/api/approvals/99999/approve", headers=headers, json={}).status_code == 404

    # Boundary validation -> 422
    bad_bounds = client.put(
        "/api/settings/1",
        headers=headers,
        json={"temp_min_c": 26.0, "temp_max_c": 22.0},
    )
    assert bad_bounds.status_code == 422

    bad_humidity = client.put(
        "/api/settings/1",
        headers=headers,
        json={"humidity_min_pct": 70.0, "humidity_max_pct": 40.0},
    )
    assert bad_humidity.status_code == 422

    # External integration status and weather adapter preview
    int_status = client.get("/api/integrations/status", headers=headers)
    assert int_status.status_code == 200
    assert "adapters" in int_status.json()
    weather = client.get("/api/integrations/weather/1", headers=headers)
    assert weather.status_code == 200
    assert len(weather.json()["points"]) == 12

    # Pre-conditioning analyze & recommend endpoints
    pc_preview = client.post(
        "/api/preconditioning/analyze",
        headers=headers,
        json={"building_id": 1, "lookahead_hours": 12, "mode": "automatic"},
    )
    assert pc_preview.status_code == 200
    pc_save = client.post(
        "/api/preconditioning/recommend",
        headers=headers,
        json={"building_id": 1, "lookahead_hours": 12, "mode": "automatic"},
    )
    assert pc_save.status_code == 201

    # Building with zero telemetry cleanly returns 400 on forecast generation
    with SessionLocal() as s:
        b = Building(
            name="Zero Telemetry Hangar",
            building_type="airport",
            location="Pune, IN",
            capacity=500,
            num_zones=1,
            floor_area_sqm=5000.0,
            operating_start_hour=0,
            operating_end_hour=23,
            comfort_temp_min_c=21.0,
            comfort_temp_max_c=24.0,
            min_ventilation_pct=35.0,
            hvac_capacity_kw=250.0,
            hvac_cop=3.3,
            thermal_resistance=2.5,
            thermal_capacitance=15.0,
            base_load_kw=60.0,
            is_shared_demo=False,
            created_by=1,
        )
        s.add(b)
        s.commit()
        zero_id = b.id

    no_hist_fc = client.post(
        "/api/forecast/generate",
        headers=headers,
        json={"building_id": zero_id, "horizon_hours": 6},
    )
    assert no_hist_fc.status_code == 400
    assert client.get(f"/api/forecast/{zero_id}", headers=headers).status_code == 404


def test_facility_manager_shared_demo_read_only_and_production_config_guard(sec_client, monkeypatch):
    client, _, _ = sec_client

    reg = client.post(
        "/api/auth/register",
        json={
            "email": "new.fm@enerwise.io",
            "full_name": "Fresh Manager",
            "password": "FreshManager2026!",
        },
    )
    assert reg.status_code == 201
    fm_headers = _auth_header(reg.json()["access_token"])

    # Shared demo building 1 is readable for onboarding, but mutations return 403
    assert client.get("/api/buildings/1", headers=fm_headers).status_code == 200
    assert client.get("/api/analytics/summary/1", headers=fm_headers).status_code == 200
    assert client.get("/api/settings/1", headers=fm_headers).status_code == 200
    assert client.put("/api/buildings/1", headers=fm_headers, json={"name": "Tampered"}).status_code == 403
    assert client.delete("/api/buildings/1", headers=fm_headers).status_code == 403
    assert client.put("/api/settings/1", headers=fm_headers, json={"temp_max_c": 26.0}).status_code == 403
    assert (
        client.post(
            "/api/verification/run",
            headers=fm_headers,
            json={"building_id": 1, "reporting_controller": "MPC", "duration_hours": 12},
        ).status_code
        == 403
    )

    # Production config rejects weak/dev secrets and wildcard CORS origins
    get_settings.cache_clear()
    try:
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("JWT_SECRET_KEY", "dev-only-secret")
        with pytest.raises(RuntimeError):
            get_settings()

        get_settings.cache_clear()
        monkeypatch.setenv("JWT_SECRET_KEY", "A" * 40)
        monkeypatch.setenv("CORS_ORIGINS", '["*"]')
        with pytest.raises(RuntimeError):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_weather_failure_fallback_cancelled_events_and_empty_datasets(sec_client, monkeypatch):
    client, SessionLocal, _ = sec_client
    tokens = _login(client, "facility.manager@enerwise.io", "EnerWiseDemo2026!")
    headers = _auth_header(tokens["access_token"])

    # 1. Missing/unreachable external Open-Meteo endpoint triggers deterministic fallback cleanly
    class _FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, *args, **kwargs):
            raise httpx.ConnectError("simulated network outage")

    monkeypatch.setattr(httpx, "Client", _FailingClient)
    weather_fallback = client.get("/api/integrations/weather/1", headers=headers)
    assert weather_fallback.status_code == 200
    w_data = weather_fallback.json()
    assert w_data["is_fallback"] is True
    assert len(w_data["points"]) == 12

    # 2. Delayed/zero-occupant and cancelled (deleted) events do not crash preconditioning
    scheduled = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    created_ev = client.post(
        "/api/events/1",
        headers=headers,
        json={
            "event_category": "flight",
            "title": "Flight EW-404 (Delayed / Low Load)",
            "flight_number": "EW-404",
            "direction": "arrival",
            "terminal": "T1",
            "delay_minutes": 90,
            "scheduled_time": scheduled,
            "expected_occupants": 0,
        },
    )
    assert created_ev.status_code == 201
    ev_id = created_ev.json()["id"]
    assert client.post(
        "/api/preconditioning/analyze",
        headers=headers,
        json={"building_id": 1, "lookahead_hours": 12, "mode": "automatic"},
    ).status_code == 200
    assert client.delete(f"/api/events/{ev_id}", headers=headers).status_code == 204
    remaining_ids = [ev["id"] for ev in client.get("/api/events/1", headers=headers).json()]
    assert ev_id not in remaining_ids

    # 3. Empty datasets (fresh building with zero telemetry) return clean non-crashing responses & downloadable reports
    with SessionLocal() as s:
        empty_b = Building(
            name="Empty Wing Check",
            building_type="hotel",
            location="Chennai, IN",
            capacity=120,
            num_zones=2,
            floor_area_sqm=2500.0,
            operating_start_hour=0,
            operating_end_hour=23,
            comfort_temp_min_c=21.0,
            comfort_temp_max_c=24.0,
            min_ventilation_pct=35.0,
            hvac_capacity_kw=140.0,
            hvac_cop=3.2,
            thermal_resistance=2.4,
            thermal_capacitance=12.0,
            base_load_kw=35.0,
            is_shared_demo=False,
            created_by=1,
        )
        s.add(empty_b)
        s.commit()
        empty_id = empty_b.id

    hist_empty = client.get(f"/api/monitoring/history/{empty_id}", headers=headers)
    assert hist_empty.status_code == 200
    assert hist_empty.json() == []
    assert client.get(f"/api/safety/history/{empty_id}", headers=headers).json() == []
    assert client.get(f"/api/safety/status/{empty_id}", headers=headers).json()["total_checks"] == 0
    assert client.get(f"/api/approvals?building_id={empty_id}", headers=headers).json() == []

    # Accessing monitoring & reports for a fresh zero-telemetry building initializes safely without crashing
    mon_empty = client.get(f"/api/monitoring/current/{empty_id}", headers=headers)
    assert mon_empty.status_code == 200
    assert mon_empty.json()["current_reading"] is not None
    assert mon_empty.json()["is_simulated"] is True
    reports_empty = client.get(f"/api/reports/{empty_id}", headers=headers)
    assert reports_empty.status_code == 200
    report_items = reports_empty.json()
    assert len(report_items) == 1
    assert client.get(f"/api/reports/{report_items[0]['id']}/download?format=csv", headers=headers).status_code == 200

