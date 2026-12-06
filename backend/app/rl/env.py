import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from app.models.building import Building, BuildingSettings
from app.services.calculations import compute_energy_cost, compute_energy_kwh
from app.simulation.engine import ThermalRCBuildingSimulator
from app.simulation.interface import SimulationAction


def encode_rl_observation(
    building: Building,
    settings: BuildingSettings,
    *,
    indoor_temp_c: float,
    outdoor_temp_c: float,
    humidity_pct: float,
    occupancy_count: int,
    total_power_kw: float,
    tariff_per_kwh: float,
    recorded_at: datetime,
    predicted_next_kw: float,
) -> np.ndarray:
    """Encode building sensor state into the normalized 9-float SAC observation vector."""
    cap = max(1, int(building.capacity))
    max_pow = max(50.0, float(building.hvac_capacity_kw + building.base_load_kw))
    max_tariff = max(0.25, float(settings.peak_tariff_per_kwh))
    hour = recorded_at.hour + recorded_at.minute / 60.0

    return np.array(
        [
            np.clip((indoor_temp_c - 22.0) / 10.0, -2.0, 3.0),
            np.clip((outdoor_temp_c - 25.0) / 15.0, -2.0, 3.0),
            np.clip(humidity_pct / 100.0, 0.0, 1.0),
            np.clip(occupancy_count / cap, 0.0, 1.5),
            np.clip(total_power_kw / max_pow, 0.0, 1.5),
            np.clip(tariff_per_kwh / max_tariff, 0.0, 1.5),
            math.sin(2.0 * math.pi * hour / 24.0),
            math.cos(2.0 * math.pi * hour / 24.0),
            np.clip(predicted_next_kw / max_pow, 0.0, 1.5),
        ],
        dtype=np.float32,
    )


def map_rl_action(settings: BuildingSettings, action: np.ndarray) -> Tuple[float, float]:
    """Map normalized [-1, 1]^2 SAC action vector into setpoint (°C) and ventilation (%)."""
    a0 = float(np.clip(action[0], -1.0, 1.0))
    a1 = float(np.clip(action[1], -1.0, 1.0))

    sp_low = max(float(settings.hvac_min_setpoint_c), float(settings.temp_min_c) - 0.5)
    sp_high = min(float(settings.hvac_max_setpoint_c), float(settings.temp_max_c) + 0.5)
    if sp_low >= sp_high:
        sp_low = float(settings.hvac_min_setpoint_c)
        sp_high = float(settings.hvac_max_setpoint_c)

    setpoint_c = sp_low + 0.5 * (a0 + 1.0) * (sp_high - sp_low)
    vent_low = float(settings.ventilation_min_pct)
    vent_high = min(90.0, max(vent_low + 10.0, 85.0))
    ventilation_pct = vent_low + 0.5 * (a1 + 1.0) * (vent_high - vent_low)
    return round(setpoint_c, 2), round(ventilation_pct, 1)


class BuildingHVACGymEnv(gym.Env):
    """
    Custom Gymnasium environment wrapping ThermalRCBuildingSimulator for Soft Actor-Critic (SAC).

    Observation Space (9 normalized floats):
        [0] indoor_temp_norm: (T_in - 22.0) / 10.0
        [1] outdoor_temp_norm: (T_out - 25.0) / 15.0
        [2] humidity_norm: humidity / 100.0
        [3] occupancy_ratio: occupancy / capacity
        [4] power_norm: total_power_kw / (hvac_capacity_kw + base_load_kw)
        [5] tariff_norm: tariff / max(peak_tariff, 0.25)
        [6] hour_sin
        [7] hour_cos
        [8] predicted_demand_norm: next-hour load proxy / max_power

    Action Space (2 continuous floats in [-1, 1]):
        [0] setpoint_action -> mapped into [temp_min_c - 0.5, temp_max_c + 0.5]
        [1] ventilation_action -> mapped into [ventilation_min_pct, 90.0]
    """

    metadata = {"render_modes": []}

    def __init__(
        self,
        building: Building,
        settings: BuildingSettings,
        episode_hours: int = 24,
        base_seed: int = 42,
    ) -> None:
        super().__init__()
        self.building = building
        self.settings = settings
        self.episode_hours = max(6, int(episode_hours))
        self.base_seed = int(base_seed)
        self.simulator = ThermalRCBuildingSimulator(building, settings)

        self.observation_space = spaces.Box(
            low=-2.0, high=3.0, shape=(9,), dtype=np.float32
        )
        self.action_space = spaces.Box(
            low=-1.0, high=1.0, shape=(2,), dtype=np.float32
        )

        self._step_count = 0
        self._current_obs = None
        self._prev_setpoint = round(
            (settings.temp_min_c + settings.temp_max_c) / 2.0, 2
        )

    def _encode_observation(self, obs, predicted_next_kw: float) -> np.ndarray:
        return encode_rl_observation(
            self.building,
            self.settings,
            indoor_temp_c=obs.indoor_temp_c,
            outdoor_temp_c=obs.outdoor_temp_c,
            humidity_pct=obs.humidity_pct,
            occupancy_count=obs.occupancy_count,
            total_power_kw=obs.total_power_kw,
            tariff_per_kwh=obs.tariff_per_kwh,
            recorded_at=obs.recorded_at,
            predicted_next_kw=predicted_next_kw,
        )

    def map_action(self, action: np.ndarray) -> Tuple[float, float]:
        return map_rl_action(self.settings, action)

    def reset(
        self, *, seed: Optional[int] = None, options: Optional[Dict[str, Any]] = None
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        super().reset(seed=seed)
        effective_seed = seed if seed is not None else self.base_seed
        day_offset = int(effective_seed % 14)
        start_time = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc) + timedelta(
            days=day_offset
        )
        obs = self.simulator.reset(seed=effective_seed, start_time=start_time)
        self._step_count = 0
        self._current_obs = obs
        self._prev_setpoint = obs.hvac_setpoint_c

        disturbances = self.simulator.predict_disturbances(obs.recorded_at, 1)
        pred_kw = obs.total_power_kw
        if disturbances:
            pred_kw = obs.total_power_kw * (
                0.8 + 0.4 * (disturbances[0].occupancy_count / max(1, self.building.capacity))
            )
        return self._encode_observation(obs, pred_kw), {
            "recorded_at": obs.recorded_at.isoformat()
        }

    def step(
        self, action: np.ndarray
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        setpoint_c, ventilation_pct = self.map_action(action)
        step_res = self.simulator.step(
            SimulationAction(setpoint_c=setpoint_c, ventilation_pct=ventilation_pct),
            dt_minutes=60,
        )
        obs = step_res.observation
        self._step_count += 1

        energy_kwh = compute_energy_kwh(obs.total_power_kw, 60)
        energy_cost = compute_energy_cost(energy_kwh, obs.tariff_per_kwh)
        max_pow = max(50.0, float(self.building.hvac_capacity_kw + self.building.base_load_kw))

        # Reward terms: normalized energy & cost + strong comfort & ventilation penalties + cycling penalty
        t_min = float(self.settings.temp_min_c)
        t_max = float(self.settings.temp_max_c)
        comfort_dev = max(0.0, t_min - obs.indoor_temp_c) + max(
            0.0, obs.indoor_temp_c - t_max
        )
        vent_dev = max(0.0, float(self.settings.ventilation_min_pct) - ventilation_pct)
        cycling_dev = abs(setpoint_c - self._prev_setpoint)

        energy_penalty = energy_kwh / max_pow
        cost_penalty = energy_cost / max(10.0, max_pow * self.settings.peak_tariff_per_kwh)
        comfort_penalty = 8.0 * (comfort_dev**2) + 1.5 * comfort_dev
        vent_penalty = 2.0 * vent_dev
        cycling_penalty = 0.15 * cycling_dev

        reward = -(
            0.8 * energy_penalty
            + 1.4 * cost_penalty
            + comfort_penalty
            + vent_penalty
            + cycling_penalty
        )
        self._prev_setpoint = setpoint_c
        self._current_obs = obs

        disturbances = self.simulator.predict_disturbances(obs.recorded_at, 1)
        pred_kw = obs.total_power_kw
        if disturbances:
            pred_kw = obs.total_power_kw * (
                0.85 + 0.3 * (disturbances[0].occupancy_count / max(1, self.building.capacity))
            )

        terminated = False
        truncated = self._step_count >= self.episode_hours
        info = {
            "recorded_at": obs.recorded_at.isoformat(),
            "setpoint_c": setpoint_c,
            "ventilation_pct": ventilation_pct,
            "indoor_temp_c": obs.indoor_temp_c,
            "energy_kwh": energy_kwh,
            "energy_cost": energy_cost,
            "comfort_violation": 1 if comfort_dev > 0.05 else 0,
        }
        return (
            self._encode_observation(obs, pred_kw),
            round(float(reward), 4),
            terminated,
            truncated,
            info,
        )
