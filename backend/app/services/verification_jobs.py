from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
import threading
from typing import Dict, Optional, Tuple
import uuid

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.logging import logger
from app.core.security import ensure_utc, utc_now
from app.models.advanced import VerificationJob, VerificationRun
from app.models.building import Building, BuildingSettings
from app.services.verification_service import (
    run_counterfactual_verification,
    serialize_verification_run,
)

_STALE_JOB_MINUTES = 10
_PROCESS_STARTED_AT = utc_now()
_JOB_LOCK = threading.RLock()
_LIVE_PROGRESS: Dict[str, Tuple[int, int]] = {}
_ACTIVE_DEDUP_KEYS: Dict[Tuple[int, str, int, int], str] = {}
_ACTIVE_FUTURES: Dict[str, Future] = {}
_EXECUTOR: Optional[ThreadPoolExecutor] = ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="enerwise-ver"
)


def _get_executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    with _JOB_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="enerwise-ver"
            )
        return _EXECUTOR


def _cleanup_job_runtime(
    job_id: str, dedup_key: Tuple[int, str, int, int]
) -> None:
    with _JOB_LOCK:
        _LIVE_PROGRESS.pop(job_id, None)
        if _ACTIVE_DEDUP_KEYS.get(dedup_key) == job_id:
            _ACTIVE_DEDUP_KEYS.pop(dedup_key, None)
        _ACTIVE_FUTURES.pop(job_id, None)


def _execute_verification_job_worker(
    job_id: str,
    session_factory: sessionmaker,
    building_id: int,
    reporting_controller: str,
    duration_hours: int,
    seed: int,
    dedup_key: Tuple[int, str, int, int],
) -> None:
    try:
        with session_factory() as db:
            job = db.get(VerificationJob, job_id)
            if job is None:
                return
            building = db.get(Building, building_id)
            if building is None:
                job.status = "failed"
                job.error_message = f"Building {building_id} no longer exists."
                job.completed_at = utc_now()
                job.updated_at = utc_now()
                db.commit()
                return

            settings = db.scalar(
                select(BuildingSettings).where(BuildingSettings.building_id == building.id)
            )
            if settings is None:
                settings = BuildingSettings(
                    building_id=building.id,
                    temp_min_c=building.comfort_temp_min_c,
                    temp_max_c=building.comfort_temp_max_c,
                    ventilation_min_pct=building.min_ventilation_pct,
                    hvac_max_power_kw=building.hvac_capacity_kw,
                )
                db.add(settings)
                db.flush()

            job.status = "running"
            job.started_at = utc_now()
            job.updated_at = utc_now()
            db.commit()

            def _on_progress(completed: int, total: int) -> None:
                with _JOB_LOCK:
                    _LIVE_PROGRESS[job_id] = (completed, total)

            try:
                run = run_counterfactual_verification(
                    db,
                    building,
                    settings,
                    reporting_controller=reporting_controller,
                    duration_hours=duration_hours,
                    seed=seed,
                    progress_callback=_on_progress,
                )
                job = db.get(VerificationJob, job_id)
                if job is not None:
                    job.status = "completed"
                    job.completed_steps = duration_hours
                    job.total_steps = duration_hours
                    job.progress_pct = 100
                    job.verification_run_id = run.id
                    job.completed_at = utc_now()
                    job.updated_at = utc_now()
                    db.commit()
            except ValueError as exc:
                db.rollback()
                job = db.get(VerificationJob, job_id)
                if job is not None:
                    job.status = "failed"
                    job.error_message = str(exc)[:500]
                    job.completed_at = utc_now()
                    job.updated_at = utc_now()
                    db.commit()
            except Exception as exc:
                logger.exception("Verification job %s failed unexpectedly: %s", job_id, exc)
                db.rollback()
                job = db.get(VerificationJob, job_id)
                if job is not None:
                    job.status = "failed"
                    job.error_message = (
                        "Counterfactual verification failed due to an internal simulation error."
                    )
                    job.completed_at = utc_now()
                    job.updated_at = utc_now()
                    db.commit()
    finally:
        _cleanup_job_runtime(job_id, dedup_key)


def reconcile_interrupted_job(db: Session, job: VerificationJob) -> bool:
    """Mark a queued or running job failed if it is stale or orphaned by a server restart."""
    if job.status not in {"queued", "running"}:
        return False

    stale_cutoff = utc_now() - timedelta(minutes=_STALE_JOB_MINUTES)
    created = ensure_utc(job.created_at)
    with _JOB_LOCK:
        in_current_process = job.id in _ACTIVE_FUTURES

    is_stale = created < stale_cutoff
    is_orphaned_from_prior_process = (not in_current_process) and (
        created < _PROCESS_STARTED_AT
    )
    if not (is_stale or is_orphaned_from_prior_process):
        return False

    now = utc_now()
    job.status = "failed"
    job.error_message = (
        "Verification job timed out or was interrupted by server restart."
    )
    job.completed_at = now
    job.updated_at = now

    dedup_key = (
        job.building_id,
        job.reporting_controller,
        job.duration_hours,
        job.seed,
    )
    with _JOB_LOCK:
        _LIVE_PROGRESS.pop(job.id, None)
        if _ACTIVE_DEDUP_KEYS.get(dedup_key) == job.id:
            _ACTIVE_DEDUP_KEYS.pop(dedup_key, None)
    return True


def find_active_duplicate_job(
    db: Session,
    *,
    building_id: int,
    reporting_controller: str,
    duration_hours: int,
    seed: int,
) -> Optional[VerificationJob]:
    """Return an active non-stale matching job, marking any stale/orphaned jobs failed."""
    active_rows = list(
        db.scalars(
            select(VerificationJob)
            .where(
                VerificationJob.building_id == building_id,
                VerificationJob.reporting_controller == reporting_controller,
                VerificationJob.duration_hours == duration_hours,
                VerificationJob.seed == seed,
                VerificationJob.status.in_(["queued", "running"]),
            )
            .order_by(desc(VerificationJob.created_at))
        ).all()
    )
    stale_updated = False
    for row in active_rows:
        if reconcile_interrupted_job(db, row):
            stale_updated = True
        else:
            if stale_updated:
                db.commit()
            return row
    if stale_updated:
        db.commit()
    return None


def submit_verification_job(
    db: Session,
    *,
    building_id: int,
    requested_by_user_id: Optional[int],
    reporting_controller: str,
    duration_hours: int,
    seed: int,
) -> Tuple[VerificationJob, bool]:
    """Create a persisted background verification job or reuse an identical active one."""
    dedup_key = (building_id, reporting_controller, duration_hours, seed)

    with _JOB_LOCK:
        active_id = _ACTIVE_DEDUP_KEYS.get(dedup_key)
        if active_id:
            existing_mem = db.get(VerificationJob, active_id)
            stale_cutoff = utc_now() - timedelta(minutes=_STALE_JOB_MINUTES)
            if (
                existing_mem is not None
                and existing_mem.status in {"queued", "running"}
                and ensure_utc(existing_mem.created_at) >= stale_cutoff
                and ensure_utc(existing_mem.created_at) >= _PROCESS_STARTED_AT
            ):
                return existing_mem, True
            _ACTIVE_DEDUP_KEYS.pop(dedup_key, None)

        existing_db = find_active_duplicate_job(
            db,
            building_id=building_id,
            reporting_controller=reporting_controller,
            duration_hours=duration_hours,
            seed=seed,
        )
        if existing_db is not None:
            _ACTIVE_DEDUP_KEYS[dedup_key] = existing_db.id
            return existing_db, True

        job_id = str(uuid.uuid4())
        now = utc_now()
        job = VerificationJob(
            id=job_id,
            building_id=building_id,
            requested_by_user_id=requested_by_user_id,
            reporting_controller=reporting_controller,
            duration_hours=duration_hours,
            seed=seed,
            status="queued",
            progress_pct=0,
            completed_steps=0,
            total_steps=duration_hours,
            created_at=now,
            updated_at=now,
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        session_factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=db.get_bind(),
        )
        _ACTIVE_DEDUP_KEYS[dedup_key] = job_id
        _LIVE_PROGRESS[job_id] = (0, duration_hours)
        fut = _get_executor().submit(
            _execute_verification_job_worker,
            job_id,
            session_factory,
            building_id,
            reporting_controller,
            duration_hours,
            seed,
            dedup_key,
        )
        _ACTIVE_FUTURES[job_id] = fut
        return job, False


def build_verification_job_payload(
    db: Session,
    job: VerificationJob,
    *,
    deduplicated: bool = False,
) -> dict:
    completed_steps = job.completed_steps
    total_steps = max(1, job.total_steps)
    progress_pct = job.progress_pct

    if job.status in {"queued", "running"}:
        with _JOB_LOCK:
            live = _LIVE_PROGRESS.get(job.id)
        if live is not None:
            completed_steps = max(completed_steps, live[0])
            total_steps = max(1, live[1])
            progress_pct = min(99, max(progress_pct, int(round((completed_steps / total_steps) * 100))))

    result_payload = None
    if job.status == "completed" and job.verification_run_id is not None:
        run = db.get(VerificationRun, job.verification_run_id)
        if run is not None:
            result_payload = serialize_verification_run(run)

    return {
        "job_id": job.id,
        "building_id": job.building_id,
        "reporting_controller": job.reporting_controller,
        "duration_hours": job.duration_hours,
        "seed": job.seed,
        "status": job.status,
        "progress_pct": progress_pct,
        "completed_steps": completed_steps,
        "total_steps": job.total_steps,
        "deduplicated": deduplicated,
        "verification_run_id": job.verification_run_id,
        "error_message": job.error_message,
        "created_at": ensure_utc(job.created_at),
        "started_at": ensure_utc(job.started_at) if job.started_at else None,
        "completed_at": ensure_utc(job.completed_at) if job.completed_at else None,
        "result": result_payload,
    }


def wait_for_active_verification_jobs(timeout: float = 10.0) -> None:
    """Wait briefly for in-flight verification jobs (used cleanly in tests/shutdown)."""
    with _JOB_LOCK:
        futures = list(_ACTIVE_FUTURES.values())
    for fut in futures:
        try:
            fut.result(timeout=timeout)
        except Exception:
            pass


def shutdown_verification_workers(timeout: float = 5.0) -> None:
    """Drain and shut down the background verification executor on app teardown."""
    global _EXECUTOR
    wait_for_active_verification_jobs(timeout=timeout)
    with _JOB_LOCK:
        executor = _EXECUTOR
        _EXECUTOR = None
    if executor is not None:
        executor.shutdown(wait=False)
