import importlib.util
import shutil
from datetime import datetime
from typing import Any, Dict, List

import httpx

from app.core.config import get_settings
from app.core.security import ensure_utc
from app.simulation.engine import compute_weather_at


class OpenMeteoWeatherAdapter:
    """Open-Meteo weather forecast adapter with local diurnal fallback."""

    def fetch_hourly_weather(
        self,
        latitude: float,
        longitude: float,
        building_type: str,
        start_time: datetime,
        hours: int = 24,
    ) -> Dict[str, Any]:
        settings = get_settings()
        if not settings.OPEN_METEO_ENABLED:
            return self._fallback_weather(
                building_type,
                start_time,
                hours,
                reason="OPEN_METEO_ENABLED is false; using deterministic local diurnal weather model.",
            )

        try:
            url = (
                "https://api.open-meteo.com/v1/forecast"
                f"?latitude={latitude}&longitude={longitude}"
                "&hourly=temperature_2m,relative_humidity_2m&forecast_days=2&timezone=UTC"
            )
            with httpx.Client(timeout=4.0) as client:
                resp = client.get(url)
                resp.raise_for_status()
                payload = resp.json()
            hourly = payload.get("hourly", {})
            times = hourly.get("time", [])[:hours]
            temps = hourly.get("temperature_2m", [])[:hours]
            hums = hourly.get("relative_humidity_2m", [])[:hours]
            if not times or not temps:
                raise ValueError("Open-Meteo returned empty hourly series.")
            return {
                "source": "open-meteo",
                "is_fallback": False,
                "points": [
                    {
                        "timestamp": f"{t}:00Z" if len(t) == 16 else t,
                        "outdoor_temp_c": float(temp),
                        "humidity_pct": float(hum),
                    }
                    for t, temp, hum in zip(times, temps, hums)
                ],
            }
        except Exception as exc:
            return self._fallback_weather(
                building_type,
                start_time,
                hours,
                reason=f"Open-Meteo unreachable ({exc}); using deterministic local fallback.",
            )

    def _fallback_weather(
        self, building_type: str, start_time: datetime, hours: int, reason: str
    ) -> Dict[str, Any]:
        from datetime import timedelta

        base = ensure_utc(start_time)
        pts: List[Dict[str, Any]] = []
        for hr in range(hours):
            ts = base + timedelta(hours=hr)
            t_out, hum = compute_weather_at(ts, building_type, None)
            pts.append(
                {
                    "timestamp": ts.isoformat(),
                    "outdoor_temp_c": t_out,
                    "humidity_pct": hum,
                }
            )
        return {
            "source": "local_diurnal_fallback",
            "is_fallback": True,
            "note": reason,
            "points": pts,
        }


def get_external_integrations_status() -> List[Dict[str, Any]]:
    """Inspect honest availability of external weather and co-simulation adapters."""
    settings = get_settings()
    ep_bin = shutil.which("energyplus")
    sinergym_spec = importlib.util.find_spec("sinergym")
    citylearn_spec = importlib.util.find_spec("citylearn")
    sb3_spec = importlib.util.find_spec("stable_baselines3")

    return [
        {
            "name": "Local Thermal RC Simulator",
            "category": "simulation",
            "status": "active",
            "available": True,
            "description": "Built-in hardware-agnostic building thermal dynamics and Airport/Hotel occupancy engine.",
            "setup_instructions": "Active out of the box with zero external dependencies.",
        },
        {
            "name": "Open-Meteo Weather API",
            "category": "weather",
            "status": "enabled" if settings.OPEN_METEO_ENABLED else "fallback_active",
            "available": settings.OPEN_METEO_ENABLED,
            "description": "Live hourly temperature & humidity forecast feed with deterministic local fallback.",
            "setup_instructions": "Set OPEN_METEO_ENABLED=true and coordinates in .env to query live Open-Meteo forecasts.",
        },
        {
            "name": "Stable-Baselines3 + Gymnasium (SAC)",
            "category": "reinforcement_learning",
            "status": "available" if sb3_spec is not None else "not_installed",
            "available": sb3_spec is not None,
            "description": "Continuous Soft Actor-Critic (SAC) policy training on BuildingHVACGymEnv.",
            "setup_instructions": "pip install gymnasium stable-baselines3",
        },
        {
            "name": "EnergyPlus Co-Simulation Adapter",
            "category": "simulation_adapter",
            "status": "available" if ep_bin is not None else "not_installed",
            "available": ep_bin is not None,
            "description": "Physics-based EnergyPlus IDF execution adapter implementing BuildingSimulatorInterface.",
            "setup_instructions": "Install EnergyPlus CLI and ensure `energyplus` is on PATH; configure IDF model path.",
        },
        {
            "name": "Sinergym Adapter",
            "category": "simulation_adapter",
            "status": "available" if sinergym_spec is not None else "not_installed",
            "available": sinergym_spec is not None,
            "description": "Wraps Sinergym Gymnasium environments for EnergyPlus co-simulation.",
            "setup_instructions": "pip install sinergym (requires EnergyPlus installed).",
        },
        {
            "name": "CityLearn Adapter",
            "category": "simulation_adapter",
            "status": "available" if citylearn_spec is not None else "not_installed",
            "available": citylearn_spec is not None,
            "description": "Multi-building district coordination adapter for CityLearn datasets.",
            "setup_instructions": "pip install CityLearn",
        },
    ]
