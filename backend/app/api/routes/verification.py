from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import expensive_op_limiter
from app.database.session import get_db
from app.models.advanced import VerificationJob, VerificationRun
from app.models.user import User
from app.rl.trainer import load_rl_policy
from app.schemas.advanced import (
    VerificationJobResponse,
    VerificationRunRequest,
    VerificationRunResponse,
)
from app.services.verification_jobs import (
    build_verification_job_payload,
    find_active_duplicate_job,
    reconcile_interrupted_job,
    submit_verification_job,
)
from app.services.verification_service import (
    run_counterfactual_verification,
    serialize_verification_run,
    validate_comparison_fairness,
)

router = APIRouter(prefix="/verification", tags=["Counterfactual Verification"])


def _to_response(run: VerificationRun) -> VerificationRunResponse:
    return VerificationRunResponse(**serialize_verification_run(run))


@router.post(
    "/run",
    response_model=VerificationRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute an IPMVP-inspired counterfactual dual-simulation twin (RBC vs AI)",
)
def run_verification(
    payload: VerificationRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not expensive_op_limiter.allow(f"verification:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Verification rate limit exceeded.",
        )
    settings = get_building_settings_or_create(db, building)
    try:
        run = run_counterfactual_verification(
            db,
            building,
            settings,
            reporting_controller=payload.reporting_controller,
            duration_hours=payload.duration_hours,
            seed=payload.seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _to_response(run)


@router.get(
    "/history/{building_id}",
    response_model=List[VerificationRunResponse],
    summary="List counterfactual verification runs for a building",
)
def get_verification_history(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    rows = db.scalars(
        select(VerificationRun)
        .where(VerificationRun.building_id == building_id)
        .order_by(desc(VerificationRun.created_at), desc(VerificationRun.id))
        .limit(20)
    ).all()
    return [_to_response(r) for r in rows]


@router.post(
    "/jobs",
    response_model=VerificationJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit or reuse a background counterfactual verification twin job",
)
def start_verification_job(
    payload: VerificationRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if payload.reporting_controller == "RL" and load_rl_policy(building.id) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Reinforcement Learning policy is not trained for this building yet. "
                "Train SAC before selecting standalone RL mode."
            ),
        )

    existing = find_active_duplicate_job(
        db,
        building_id=building.id,
        reporting_controller=payload.reporting_controller,
        duration_hours=payload.duration_hours,
        seed=payload.seed,
    )
    if existing is not None:
        return VerificationJobResponse(
            **build_verification_job_payload(db, existing, deduplicated=True)
        )

    if not expensive_op_limiter.allow(f"verification:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Verification rate limit exceeded.",
        )

    get_building_settings_or_create(db, building)
    job, deduplicated = submit_verification_job(
        db,
        building_id=building.id,
        requested_by_user_id=current_user.id,
        reporting_controller=payload.reporting_controller,
        duration_hours=payload.duration_hours,
        seed=payload.seed,
    )
    return VerificationJobResponse(
        **build_verification_job_payload(db, job, deduplicated=deduplicated)
    )


@router.get(
    "/jobs/{job_id}",
    response_model=VerificationJobResponse,
    summary="Poll background counterfactual verification job status and progress",
)
def get_verification_job(
    job_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.get(VerificationJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification job {job_id} not found.",
        )
    authorize_building_access(
        db, job.building_id, current_user, require_write=False, request=request
    )
    if reconcile_interrupted_job(db, job):
        db.commit()
        db.refresh(job)
    return VerificationJobResponse(**build_verification_job_payload(db, job))


@router.get(
    "/{run_id}",
    response_model=VerificationRunResponse,
    summary="Retrieve a specific counterfactual verification run",
)
def get_verification_run(
    run_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = db.get(VerificationRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification run {run_id} not found.",
        )
    authorize_building_access(
        db, run.building_id, current_user, require_write=False, request=request
    )
    return _to_response(run)


@router.get(
    "/compare/{run_id}",
    response_model=dict,
    summary="Validate comparability and compare RBC vs AI performance metrics for a verification run",
)
def compare_verification_run(
    run_id: int,
    request: Request,
    against_run_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = db.get(VerificationRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification run {run_id} not found.",
        )
    authorize_building_access(
        db, run.building_id, current_user, require_write=False, request=request
    )

    if against_run_id is not None:
        other = db.get(VerificationRun, against_run_id)
        if other is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Comparison run {against_run_id} not found.",
            )
        authorize_building_access(
            db, other.building_id, current_user, require_write=False, request=request
        )
        comparable, note = validate_comparison_fairness(
            run.building_id,
            other.building_id,
            run.duration_hours,
            other.duration_hours,
            run.rbc_avg_temp_c,
            other.rbc_avg_temp_c,
            run.seed,
            other.seed,
        )
        if not comparable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=note,
            )

    return {
        "run_id": run.id,
        "comparable": run.comparable,
        "comparability_notes": run.comparability_notes,
        "baseline": {
            "controller": run.baseline_controller,
            "energy_kwh": run.rbc_energy_kwh,
            "peak_kw": run.rbc_peak_kw,
            "cost": run.rbc_cost,
            "co2_kg": run.rbc_co2_kg,
            "avg_temp_c": run.rbc_avg_temp_c,
            "comfort_violations": run.rbc_comfort_violations,
            "ventilation_violations": run.rbc_vent_violations,
            "cycling_score": run.rbc_cycling_score,
        },
        "reporting": {
            "controller": run.reporting_controller,
            "energy_kwh": run.ai_energy_kwh,
            "peak_kw": run.ai_peak_kw,
            "cost": run.ai_cost,
            "co2_kg": run.ai_co2_kg,
            "avg_temp_c": run.ai_avg_temp_c,
            "comfort_violations": run.ai_comfort_violations,
            "ventilation_violations": run.ai_vent_violations,
            "cycling_score": run.ai_cycling_score,
        },
        "savings": {
            "energy_savings_kwh": run.energy_savings_kwh,
            "energy_savings_pct": run.energy_savings_pct,
            "cost_savings": run.cost_savings,
            "peak_demand_reduction_kw": run.peak_demand_reduction_kw,
            "co2_reduction_kg": run.co2_reduction_kg,
        },
        "methodology_notes": run.methodology_notes,
    }
