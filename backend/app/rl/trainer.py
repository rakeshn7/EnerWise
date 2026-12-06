from collections import OrderedDict
import importlib.util
import json
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.core.config import get_settings
from app.core.logging import logger
from app.models.building import Building, BuildingSettings

SB3_AVAILABLE = importlib.util.find_spec("stable_baselines3") is not None
SAC = None  # type: ignore
BaseCallback = object  # type: ignore

_RL_CACHE_MAX_ENTRIES = 32
_RL_POLICY_CACHE_LOCK = threading.Lock()
_SB3_IMPORT_LOCK = threading.Lock()
_RL_POLICY_CACHE: "OrderedDict[str, Tuple[int, int, Any]]" = OrderedDict()


def _ensure_sb3_loaded():
    global SAC, BaseCallback
    if not SB3_AVAILABLE:
        return None, None
    if SAC is not None and BaseCallback is not object:
        return SAC, BaseCallback
    with _SB3_IMPORT_LOCK:
        if SAC is None or BaseCallback is object:
            from stable_baselines3 import SAC as _SAC  # type: ignore
            from stable_baselines3.common.callbacks import BaseCallback as _BaseCallback  # type: ignore

            BaseCallback = _BaseCallback
            SAC = _SAC
        return SAC, BaseCallback


def clear_rl_policy_cache(model_path: Optional[Path] = None) -> None:
    """Clear cached SAC models (either all or a specific checkpoint path)."""
    with _RL_POLICY_CACHE_LOCK:
        if model_path is None:
            _RL_POLICY_CACHE.clear()
        else:
            _RL_POLICY_CACHE.pop(str(model_path.resolve()), None)


def _create_episode_reward_callback():
    _, callback_base = _ensure_sb3_loaded()

    class _EpisodeRewardCallback(callback_base):  # type: ignore[misc,valid-type]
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

    return _EpisodeRewardCallback()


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
    if not SB3_AVAILABLE:
        return None
    path = get_model_path(building_id, models_dir)
    if not path.exists():
        return None

    stat = path.stat()
    cache_key = str(path)
    fingerprint = (stat.st_mtime_ns, stat.st_size)

    with _RL_POLICY_CACHE_LOCK:
        cached = _RL_POLICY_CACHE.get(cache_key)
        if cached is not None and (cached[0], cached[1]) == fingerprint:
            _RL_POLICY_CACHE.move_to_end(cache_key)
            return cached[2]

    sac_cls, _ = _ensure_sb3_loaded()
    if sac_cls is None:
        return None
    model = sac_cls.load(str(path))
    try:
        post_stat = path.stat()
        post_fingerprint = (post_stat.st_mtime_ns, post_stat.st_size)
    except FileNotFoundError:
        return model
    if post_fingerprint == fingerprint:
        with _RL_POLICY_CACHE_LOCK:
            current_cached = _RL_POLICY_CACHE.get(cache_key)
            if current_cached is None or (current_cached[0], current_cached[1]) != fingerprint:
                _RL_POLICY_CACHE[cache_key] = (fingerprint[0], fingerprint[1], model)
            _RL_POLICY_CACHE.move_to_end(cache_key)
            while len(_RL_POLICY_CACHE) > _RL_CACHE_MAX_ENTRIES:
                _RL_POLICY_CACHE.popitem(last=False)
    return model


def train_rl_policy(
    building: Building,
    settings: BuildingSettings,
    total_timesteps: int = 3000,
    seed: int = 42,
    models_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    sac_cls, _ = _ensure_sb3_loaded()
    if not SB3_AVAILABLE or sac_cls is None:
        raise RuntimeError(
            "Stable-Baselines3 / Gymnasium is unavailable in this environment."
        )

    from app.rl.env import BuildingHVACGymEnv

    env = BuildingHVACGymEnv(building, settings, episode_hours=24, base_seed=seed)
    callback = _create_episode_reward_callback()
    model = sac_cls(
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
    clear_rl_policy_cache(model_path)
    model.save(str(model_path))
    clear_rl_policy_cache(model_path)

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

    from app.rl.env import BuildingHVACGymEnv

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
