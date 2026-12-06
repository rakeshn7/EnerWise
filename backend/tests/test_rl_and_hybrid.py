from pathlib import Path

import numpy as np
import pytest

from app.controllers.hybrid import HybridControlService
from app.models.building import Building, BuildingSettings
from app.rl.env import BuildingHVACGymEnv
from app.rl.trainer import evaluate_rl_policy, get_rl_model_status, train_rl_policy


def _sample_building_and_settings() -> tuple[Building, BuildingSettings]:
    b = Building(
        id=99,
        name="RL Test Airport",
        building_type="airport",
        location="Bengaluru",
        capacity=3000,
        num_zones=4,
        floor_area_sqm=35000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=35.0,
        hvac_capacity_kw=800.0,
        hvac_cop=3.4,
        thermal_resistance=2.8,
        thermal_capacitance=18.0,
        base_load_kw=180.0,
    )
    s = BuildingSettings(
        building_id=99,
        temp_min_c=21.0,
        temp_max_c=24.5,
        humidity_min_pct=35.0,
        humidity_max_pct=60.0,
        ventilation_min_pct=35.0,
        hvac_min_setpoint_c=18.0,
        hvac_max_setpoint_c=27.0,
        hvac_max_power_kw=800.0,
        electricity_tariff_per_kwh=0.16,
        peak_tariff_per_kwh=0.25,
        off_peak_tariff_per_kwh=0.11,
        grid_emission_factor_kg_per_kwh=0.42,
        active_controller_mode="HYBRID",
        mpc_horizon_hours=6,
        simulation_speed=1.0,
        max_setpoint_step_c=2.5,
    )
    return b, s


def test_gym_environment_spaces_reset_step_and_reward():
    b, s = _sample_building_and_settings()
    env = BuildingHVACGymEnv(b, s, episode_hours=24)

    obs, info = env.reset(seed=42)
    assert obs.shape == (9,)
    assert env.observation_space.contains(obs)
    assert env.action_space.shape == (2,)
    assert "recorded_at" in info

    next_obs, reward, terminated, truncated, step_info = env.step(
        np.array([0.0, 0.2], dtype=np.float32)
    )
    assert next_obs.shape == (9,)
    assert isinstance(reward, float)
    assert terminated is False
    assert truncated is False
    assert "energy_kwh" in step_info
    assert "comfort_violation" in step_info


def test_rl_untrained_status_is_honest_and_training_saves_loadable_sac_model(tmp_path: Path):
    b, s = _sample_building_and_settings()
    models_dir = tmp_path / "rl_models"

    untrained = get_rl_model_status(b.id, models_dir=models_dir)
    assert untrained["is_trained"] is False

    # Standalone RL refuses to run when no trained model exists
    hybrid = HybridControlService(b, s, models_dir=models_dir)
    with pytest.raises(ValueError, match="trained"):
        hybrid.decide_step(
            requested_mode="RL",
            indoor_temp_c=23.0,
            outdoor_temp_c=30.0,
            humidity_pct=50.0,
            occupancy_count=1200,
            current_setpoint_c=22.5,
            timestamp=None,
            tariff_per_kwh=0.16,
            predicted_demand_kw=400.0,
        )

    # Train reproducible SAC model (short timestep budget for test speed)
    train_res = train_rl_policy(
        b,
        s,
        total_timesteps=400,
        seed=42,
        models_dir=models_dir,
    )
    assert train_res["status"] == "completed"
    assert Path(train_res["model_path"]).exists()

    trained_status = get_rl_model_status(b.id, models_dir=models_dir)
    assert trained_status["is_trained"] is True

    eval_res = evaluate_rl_policy(b, s, episodes=1, seed=123, models_dir=models_dir)
    assert eval_res["mean_reward"] is not None
    assert eval_res["eval_mean_energy_kwh"] > 0

    # Hybrid and RL modes now execute and pass through the Safety Shield
    rl_decision = hybrid.decide_step(
        requested_mode="RL",
        indoor_temp_c=23.0,
        outdoor_temp_c=30.0,
        humidity_pct=50.0,
        occupancy_count=1200,
        current_setpoint_c=22.5,
        timestamp=None,
        tariff_per_kwh=0.16,
        predicted_demand_kw=400.0,
    )
    assert rl_decision.safety_result.decision in {"PERMITTED", "CORRECTED", "FALLBACK_TO_RBC"}
    assert s.temp_min_c <= rl_decision.safety_result.final_setpoint_c <= s.temp_max_c

    hybrid_decision = hybrid.decide_step(
        requested_mode="HYBRID",
        indoor_temp_c=23.0,
        outdoor_temp_c=30.0,
        humidity_pct=50.0,
        occupancy_count=1200,
        current_setpoint_c=22.5,
        timestamp=None,
        tariff_per_kwh=0.16,
        predicted_demand_kw=400.0,
    )
    assert hybrid_decision.actual_controller in {"HYBRID", "MPC", "MPC_FALLBACK_TO_RBC"}
    assert s.temp_min_c <= hybrid_decision.safety_result.final_setpoint_c <= s.temp_max_c

    # Repeated loads hit the in-memory SAC policy cache cleanly instead of reloading from disk
    from app.rl.trainer import load_rl_policy

    cached_1 = load_rl_policy(b.id, models_dir=models_dir)
    cached_2 = load_rl_policy(b.id, models_dir=models_dir)
    assert cached_1 is not None and cached_1 is cached_2

    # Re-training updates the checkpoint and invalidates/refreshes cached instance cleanly
    train_rl_policy(b, s, total_timesteps=200, seed=43, models_dir=models_dir)
    cached_3 = load_rl_policy(b.id, models_dir=models_dir)
    assert cached_3 is not None and cached_3 is not cached_1


def test_rl_policy_cache_eviction_respects_max_entries(tmp_path: Path, monkeypatch):
    from app.rl import trainer

    b, s = _sample_building_and_settings()
    models_dir = tmp_path / "rl_evict"
    train_rl_policy(b, s, total_timesteps=200, seed=42, models_dir=models_dir)
    trainer.clear_rl_policy_cache()

    b2 = Building(**{c.name: getattr(b, c.name) for c in Building.__table__.columns if c.name != "id"}, id=101)
    train_rl_policy(b2, s, total_timesteps=200, seed=43, models_dir=models_dir)
    b3 = Building(**{c.name: getattr(b, c.name) for c in Building.__table__.columns if c.name != "id"}, id=102)
    train_rl_policy(b3, s, total_timesteps=200, seed=44, models_dir=models_dir)

    trainer.clear_rl_policy_cache()
    monkeypatch.setattr(trainer, "_RL_CACHE_MAX_ENTRIES", 2)

    assert trainer.load_rl_policy(99, models_dir=models_dir) is not None
    assert trainer.load_rl_policy(101, models_dir=models_dir) is not None
    assert trainer.load_rl_policy(102, models_dir=models_dir) is not None
    assert len(trainer._RL_POLICY_CACHE) == 2
    assert str(trainer.get_model_path(99, models_dir=models_dir)) not in trainer._RL_POLICY_CACHE
