import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from app.core.config import get_settings
from app.core.logging import logger
from app.models.building import Building, BuildingSettings
from app.rl.env import BuildingHVACGymEnv

try:
    from stable_baselines3 import SAC  # type: ignore
    from stable_baselines3.common.callbacks import BaseCallback  # type: ignore

    SB3_AVAILABLE = True
except Exception:
    SAC = None  # type: ignore
    BaseCallback = object  # type: ignore
    SB3_AVAILABLE = False


class _EpisodeRewardCallback(BaseCallback):  # type: ignore[misc]
    def __init__(self) -> None:
        super().__init__()
        self.episode_rewards: List[Dict[str, Any]] = []
        self._running_reward = 0.0
        self._ep_num = 0

    def _on_step(self) -> bool:
        rewards = self.locals.get("rewards")
        dones = self.locals.get("dones")
        if rewards is not None:
            self._running_reward += float(rewards[0])
        if dones is not None and bool(dones[0]):
            self._ep_num += 1
            self.episode_rewards.append(
                {
                    "episode": self._ep_num,
                    "timestep": int(self.num_timesteps),
                    "reward": round(self._running_reward, 3),
                }
            )
            self._running_reward = 0.0
        return True


def _validate_safe_path(base_dir: Path, target_path: Path) -> Path:
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError as exc:
        raise ValueError("Resolved file path escapes the configured RL model directory.") from exc
    return resolved_target


def _validate_building_id(building_id: int) -> int:
    if not isinstance(building_id, int) or isinstance(building_id, bool) or building_id <= 0:
        raise ValueError("Invalid building_id for RL artifact path.")
    return building_id


def _resolve_model_dir(models_dir: Optional[Path] = None) -> Path:
    base = models_dir if models_dir is not None else Path(get_settings().RL_MODELS_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def get_model_path(building_id: int, models_dir: Optional[Path] = None) -> Path:
    bid = _validate_building_id(building_id)
    base = _resolve_model_dir(models_dir)
    return _validate_safe_path(base, base / f"sac_building_{bid}.zip")


def get_metadata_path(building_id: int, models_dir: Optional[Path] = None) -> Path:
    bid = _validate_building_id(building_id)
    base = _resolve_model_dir(models_dir)
    return _validate_safe_path(base, base / f"sac_building_{bid}_meta.json")


def get_rl_model_status(
    building_id: int, models_dir: Optional[Path] = None
) -> Dict[str, Any]:
    model_path = get_model_path(building_id, models_dir)
    meta_path = get_metadata_path(building_id, models_dir)
    is_trained = model_path.exists()
    meta: Dict[str, Any] = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    return {
        "building_id": building_id,
        "dependencies_available": SB3_AVAILABLE,
        "is_trained": is_trained,
        "algorithm": "SAC",
        "status": "trained" if is_trained else "not_trained",
        "model_path": str(model_path) if is_trained else None,
        "mean_reward": meta.get("mean_reward"),
        "std_reward": meta.get("std_reward"),
        "eval_mean_energy_kwh": meta.get("eval_mean_energy_kwh"),
        "eval_comfort_violations": meta.get("eval_comfort_violations"),
        "reward_history": meta.get("reward_history", []),
        "training_log": meta.get(
            "training_log",
            "No trained SAC policy found for this building yet."
            if not is_trained
            else "",
        ),
    }


def load_rl_policy(
    building_id: int, models_dir: Optional[Path] = None
):
    if not SB3_AVAILABLE or SAC is None:
        return None
    path = get_model_path(building_id, models_dir)
    if not path.exists():
        return None
    return SAC.load(str(path))


def train_rl_policy(
    building: Building,
    settings: BuildingSettings,
    total_timesteps: int = 3000,
    seed: int = 42,
    models_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    if not SB3_AVAILABLE or SAC is None:
        raise RuntimeError(
            "Stable-Baselines3 / Gymnasium is unavailable in this environment."
        )

    env = BuildingHVACGymEnv(building, settings, episode_hours=24, base_seed=seed)
    callback = _EpisodeRewardCallback()
    model = SAC(
        "MlpPolicy",
        env,
        learning_rate=3e-4,
        buffer_size=10000,
        learning_starts=min(200, max(64, total_timesteps // 5)),
        batch_size=64,
        gamma=0.98,
        seed=seed,
        verbose=0,
    )
    model.learn(total_timesteps=total_timesteps, callback=callback)

    model_path = get_model_path(building.id, models_dir)
    model.save(str(model_path))

    eval_metrics = evaluate_rl_policy(
        building, settings, episodes=2, seed=seed + 100, models_dir=models_dir
    )

    log_lines = [
        f"SAC training completed for building={building.id} ({building.building_type})",
        f"Seed={seed}, Total timesteps={total_timesteps}, Episodes={len(callback.episode_rewards)}",
        f"Evaluation mean reward={eval_metrics['mean_reward']:.3f} +/- {eval_metrics['std_reward']:.3f}",
        f"Evaluation mean 24h energy={eval_metrics['eval_mean_energy_kwh']:.2f} kWh, comfort violations={eval_metrics['eval_comfort_violations']}",
    ]
    meta = {
        "building_id": building.id,
        "algorithm": "SAC",
        "seed": seed,
        "total_timesteps": total_timesteps,
        "mean_reward": eval_metrics["mean_reward"],
        "std_reward": eval_metrics["std_reward"],
        "eval_mean_energy_kwh": eval_metrics["eval_mean_energy_kwh"],
        "eval_comfort_violations": eval_metrics["eval_comfort_violations"],
        "reward_history": callback.episode_rewards,
        "training_log": "\n".join(log_lines),
    }
    get_metadata_path(building.id, models_dir).write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    logger.info("Trained & saved SAC policy for building %s at %s", building.id, model_path)

    return {
        "status": "completed",
        "model_path": str(model_path),
        **meta,
    }


def evaluate_rl_policy(
    building: Building,
    settings: BuildingSettings,
    episodes: int = 2,
    seed: int = 123,
    models_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    model = load_rl_policy(building.id, models_dir)
    if model is None:
        raise ValueError(
            "No trained SAC policy exists for this building. Train the RL model first."
        )

    env = BuildingHVACGymEnv(building, settings, episode_hours=24, base_seed=seed)
    ep_rewards: List[float] = []
    ep_energies: List[float] = []
    total_violations = 0

    for ep in range(episodes):
        obs, _ = env.reset(seed=seed + ep)
        done = False
        ep_reward = 0.0
        ep_energy = 0.0
        while not done:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, info = env.step(action)
            done = terminated or truncated
            ep_reward += float(reward)
            ep_energy += float(info["energy_kwh"])
            total_violations += int(info["comfort_violation"])
        ep_rewards.append(ep_reward)
        ep_energies.append(ep_energy)

    return {
        "building_id": building.id,
        "episodes": episodes,
        "mean_reward": round(float(np.mean(ep_rewards)), 3),
        "std_reward": round(float(np.std(ep_rewards)), 3),
        "eval_mean_energy_kwh": round(float(np.mean(ep_energies)), 2),
        "eval_comfort_violations": int(total_violations),
    }
