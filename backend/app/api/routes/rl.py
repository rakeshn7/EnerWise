import json
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import rl_job_guard, rl_train_limiter
from app.core.security import ensure_utc, utc_now
from app.database.session import get_db
from app.models.advanced import RLTrainingRun
from app.models.user import User
from app.rl.trainer import evaluate_rl_policy, get_rl_model_status, train_rl_policy
from app.schemas.advanced import RLEvaluateRequest, RLStatusResponse, RLTrainRequest

router = APIRouter(prefix="/rl", tags=["Reinforcement Learning"])


@router.post(
    "/train",
    response_model=RLStatusResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Train and evaluate a Soft Actor-Critic (SAC) policy for a building",
)
def train_rl(
    payload: RLTrainRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not rl_train_limiter.allow(f"rl_train:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="RL training rate limit exceeded. Wait before starting another training run.",
        )
    job_key = f"rl:{building.id}"
    if not rl_job_guard.acquire(job_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Another RL training or evaluation job is already active for this building.",
        )
    settings = get_building_settings_or_create(db, building)

    try:
        result = train_rl_policy(
            building,
            settings,
            total_timesteps=payload.total_timesteps,
            seed=payload.seed,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RL training failed due to an internal model execution error.",
        )
    finally:
        rl_job_guard.release(job_key)

    run = RLTrainingRun(
        building_id=building.id,
        algorithm="SAC",
        seed=payload.seed,
        total_timesteps=payload.total_timesteps,
        status="completed",
        model_path=result["model_path"],
        mean_reward=result["mean_reward"],
        std_reward=result["std_reward"],
        eval_mean_energy_kwh=result["eval_mean_energy_kwh"],
        eval_comfort_violations=result["eval_comfort_violations"],
        reward_history_json=json.dumps(result["reward_history"]),
        training_log=result["training_log"],
        completed_at=utc_now(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    return RLStatusResponse(
        building_id=building.id,
        dependencies_available=True,
        is_trained=True,
        algorithm="SAC",
        latest_run_id=run.id,
        status="trained",
        model_path=run.model_path,
        mean_reward=run.mean_reward,
        std_reward=run.std_reward,
        eval_mean_energy_kwh=run.eval_mean_energy_kwh,
        eval_comfort_violations=run.eval_comfort_violations,
        reward_history=result["reward_history"],
        training_log=run.training_log,
        trained_at=ensure_utc(run.completed_at) if run.completed_at else None,
    )


@router.get(
    "/status",
    response_model=RLStatusResponse,
    summary="Check SAC reinforcement learning training status for a building",
)
def get_rl_status(
    request: Request,
    building_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    disk_status = get_rl_model_status(building_id)
    latest_run = db.scalar(
        select(RLTrainingRun)
        .where(RLTrainingRun.building_id == building_id)
        .order_by(desc(RLTrainingRun.created_at), desc(RLTrainingRun.id))
        .limit(1)
    )
    return RLStatusResponse(
        building_id=building_id,
        dependencies_available=disk_status["dependencies_available"],
        is_trained=disk_status["is_trained"],
        algorithm="SAC",
        latest_run_id=latest_run.id if latest_run else None,
        status=disk_status["status"],
        model_path=disk_status["model_path"],
        mean_reward=disk_status["mean_reward"],
        std_reward=disk_status["std_reward"],
        eval_mean_energy_kwh=disk_status["eval_mean_energy_kwh"],
        eval_comfort_violations=disk_status["eval_comfort_violations"],
        reward_history=disk_status["reward_history"],
        training_log=disk_status["training_log"],
        trained_at=ensure_utc(latest_run.completed_at) if latest_run and latest_run.completed_at else None,
    )


@router.get(
    "/metrics",
    response_model=List[dict],
    summary="List RL training and evaluation runs for a building",
)
def get_rl_metrics(
    request: Request,
    building_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    runs = db.scalars(
        select(RLTrainingRun)
        .where(RLTrainingRun.building_id == building_id)
        .order_by(desc(RLTrainingRun.created_at))
        .limit(20)
    ).all()
    return [
        {
            "id": r.id,
            "building_id": r.building_id,
            "algorithm": r.algorithm,
            "seed": r.seed,
            "total_timesteps": r.total_timesteps,
            "status": r.status,
            "mean_reward": r.mean_reward,
            "std_reward": r.std_reward,
            "eval_mean_energy_kwh": r.eval_mean_energy_kwh,
            "eval_comfort_violations": r.eval_comfort_violations,
            "reward_history": json.loads(r.reward_history_json or "[]"),
            "training_log": r.training_log,
            "created_at": ensure_utc(r.created_at).isoformat(),
        }
        for r in runs
    ]


@router.post(
    "/evaluate",
    response_model=dict,
    summary="Evaluate a trained SAC policy across deterministic simulation episodes",
)
def evaluate_rl(
    payload: RLEvaluateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not rl_train_limiter.allow(f"rl_eval:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="RL evaluation rate limit exceeded.",
        )
    job_key = f"rl:{building.id}"
    if not rl_job_guard.acquire(job_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Another RL training or evaluation job is already active for this building.",
        )
    settings = get_building_settings_or_create(db, building)
    try:
        return evaluate_rl_policy(
            building, settings, episodes=payload.episodes, seed=payload.seed
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    finally:
        rl_job_guard.release(job_key)
