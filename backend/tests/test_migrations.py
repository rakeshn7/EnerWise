import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from sqlalchemy import inspect

from app.database.base import Base
from app.database.engine_factory import build_engine, normalize_database_url
from app.database.seed import seed_database
import app.models  # noqa: F401


BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_BIN = str(Path(sys.executable).with_name("alembic.exe" if os.name == "nt" else "alembic"))


def _run_alembic(
    args: list[str],
    database_url: str,
    *,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["DB_FALLBACK_TO_SQLITE"] = "false"
    if extra_env:
        env.update(extra_env)
    alembic_cmd = [ALEMBIC_BIN] if Path(ALEMBIC_BIN).exists() else [sys.executable, "-m", "alembic"]
    return subprocess.run(
        [*alembic_cmd, *args],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_sqlite_migration_upgrade_seed_check_and_downgrade_roundtrip(tmp_path: Path):
    db_file = tmp_path / "migration_roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    up = _run_alembic(["upgrade", "head"], db_url)
    assert up.returncode == 0, up.stderr

    cur = _run_alembic(["current"], db_url)
    assert cur.returncode == 0, cur.stderr
    assert "1a3cf7a82c5d (head)" in cur.stdout

    chk = _run_alembic(["check"], db_url)
    assert chk.returncode == 0, f"{chk.stdout}\n{chk.stderr}"

    engine = build_engine(db_url, use_null_pool=True)
    try:
        from sqlalchemy.orm import sessionmaker

        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        with SessionLocal() as db:
            seed_database(db)

        raw_conn = sqlite3.connect(db_file)
        try:
            with raw_conn:
                b_cols = {row[1]: row for row in raw_conn.execute("PRAGMA table_info(buildings)").fetchall()}
                assert b_cols["is_shared_demo"][4] == "0"
                raw_conn.execute(
                    """
                    INSERT INTO buildings (
                        name, building_type, location, capacity, num_zones, floor_area_sqm,
                        operating_start_hour, operating_end_hour, comfort_temp_min_c, comfort_temp_max_c,
                        min_ventilation_pct, hvac_capacity_kw, hvac_cop, thermal_resistance,
                        thermal_capacitance, base_load_kw, created_at, updated_at
                    ) VALUES (
                        'Default Check', 'hotel', 'Test City', 100, 1, 1000.0,
                        0, 23, 21.0, 24.0, 35.0, 100.0, 3.0, 2.0, 10.0, 20.0,
                        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                    )
                    """
                )
                inserted_demo = raw_conn.execute(
                    "SELECT is_shared_demo FROM buildings WHERE name = 'Default Check'"
                ).fetchone()
                assert inserted_demo == (0,)
        finally:
            raw_conn.close()

        inspector = inspect(engine)
        created_tables = set(inspector.get_table_names()) - {"alembic_version"}
        assert created_tables == set(Base.metadata.tables.keys())
    finally:
        engine.dispose()

    for target in ("06055df3f963", "eeb63af90559", "796dced47fe7", "base"):
        down = _run_alembic(["downgrade", target], db_url)
        assert down.returncode == 0, f"downgrade {target} failed:\n{down.stderr}"

    verify_empty = build_engine(db_url, use_null_pool=True)
    try:
        remaining_tables = set(inspect(verify_empty).get_table_names()) - {"alembic_version"}
        assert remaining_tables == set()
    finally:
        verify_empty.dispose()

    reup = _run_alembic(["upgrade", "head"], db_url)
    assert reup.returncode == 0, reup.stderr


def test_postgresql_neon_url_normalization_and_offline_ddl():
    assert normalize_database_url("postgres://u:p@ep-1.neon.tech/neondb?sslmode=require") == (
        "postgresql+psycopg://u:p@ep-1.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("postgresql://u:p@ep-1.neon.tech/neondb?sslmode=require") == (
        "postgresql+psycopg://u:p@ep-1.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("postgresql+psycopg://u:p@localhost:5432/db") == (
        "postgresql+psycopg://u:p@localhost:5432/db"
    )
    assert normalize_database_url("sqlite:///./enerwise.db") == "sqlite:///./enerwise.db"

    neon_url = "postgres://neondb_owner:secret@ep-offline-check.us-east-2.aws.neon.tech/neondb?sslmode=require"
    up_sql = _run_alembic(["upgrade", "head", "--sql"], neon_url)
    assert up_sql.returncode == 0, up_sql.stderr
    sql = up_sql.stdout

    assert "CREATE TABLE security_audit_logs" in sql
    assert "CREATE TABLE revoked_tokens" in sql
    assert "CREATE TABLE verification_jobs" in sql
    assert "ALTER TABLE buildings ADD COLUMN is_shared_demo BOOLEAN DEFAULT false NOT NULL;" in sql
    assert "ALTER TABLE building_settings ADD COLUMN preconditioning_enabled BOOLEAN DEFAULT true NOT NULL;" in sql
    assert "ALTER TABLE building_settings ADD COLUMN require_human_approval BOOLEAN DEFAULT false NOT NULL;" in sql
    assert "ALTER TABLE building_settings ADD COLUMN max_setpoint_step_c FLOAT DEFAULT 2.5 NOT NULL;" in sql
    assert "BOOLEAN DEFAULT '0'" not in sql
    assert "BOOLEAN DEFAULT '1'" not in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "REFERENCES users (id) ON DELETE CASCADE" in sql

    down_sql = _run_alembic(["downgrade", "1a3cf7a82c5d:base", "--sql"], neon_url)
    assert down_sql.returncode == 0, down_sql.stderr
    dsql = down_sql.stdout
    assert "DROP TABLE verification_jobs;" in dsql
    assert "ALTER TABLE buildings DROP COLUMN is_shared_demo;" in dsql
    assert "DROP TABLE revoked_tokens;" in dsql
    assert "DROP TABLE security_audit_logs;" in dsql
    assert "DROP TABLE users;" in dsql
    assert dsql.index("DROP TABLE verification_jobs;") < dsql.index("DROP TABLE verification_runs;")
    assert dsql.index("DROP TABLE revoked_tokens;") < dsql.index("DROP TABLE users;")


def test_online_migration_fails_loudly_without_sqlite_fallback_when_postgres_unavailable(
    tmp_path: Path,
):
    fallback_db = tmp_path / "unexpected_fallback.db"
    unreachable_pg = "postgres://user:pass@127.0.0.1:59999/neondb?connect_timeout=1"
    result = _run_alembic(
        ["upgrade", "head"],
        unreachable_pg,
        extra_env={
            "DB_FALLBACK_TO_SQLITE": "true",
            "SQLITE_FALLBACK_URL": f"sqlite:///{fallback_db.as_posix()}",
        },
    )
    assert result.returncode != 0
    assert not fallback_db.exists()
    combined_output = f"{result.stdout}\n{result.stderr}"
    assert "OperationalError" in combined_output or "psycopg" in combined_output
    assert "falling back to SQLite" not in combined_output
