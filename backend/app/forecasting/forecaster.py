from __future__ import annotations

import importlib.util
import math
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence

import numpy as np

from app.core.logging import logger
from app.core.security import ensure_utc
from app.models.building import Building, BuildingSettings
from app.simulation.engine import ThermalRCBuildingSimulator, simulate_thermal_step
from app.simulation.interface import SimulationObservation

if TYPE_CHECKING:
    import pandas as pd

LIGHTGBM_AVAILABLE = importlib.util.find_spec("lightgbm") is not None


@dataclass
class ForecastPointData:
    target_timestamp: datetime
    predicted_kw: float
    lower_bound_kw: float
    upper_bound_kw: float
    predicted_outdoor_temp_c: float
    predicted_occupancy: int
    tariff_per_kwh: float
    actual_kw: Optional[float] = None


@dataclass
class ForecastOutput:
    horizon_hours: int
    model_name: str
    mae_kw: Optional[float]
    rmse_kw: Optional[float]
    mape_pct: Optional[float]
    training_samples_used: int
    points: List[ForecastPointData]


def compute_forecast_metrics(
    actual: Sequence[float], predicted: Sequence[float]
) -> Dict[str, Optional[float]]:
    """Calculate MAE, RMSE, and safe MAPE (excluding near-zero actuals)."""
    if not actual or len(actual) != len(predicted):
        return {"mae_kw": None, "rmse_kw": None, "mape_pct": None}

    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(predicted, dtype=float)
    errors = np.abs(y_true - y_pred)

    mae = round(float(np.mean(errors)), 3)
    rmse = round(float(np.sqrt(np.mean((y_true - y_pred) ** 2))), 3)

    non_zero_mask = np.abs(y_true) > 1e-3
    if not np.any(non_zero_mask):
        mape: Optional[float] = None
    else:
        mape = round(
            float(
                np.mean(
                    errors[non_zero_mask] / np.abs(y_true[non_zero_mask])
                )
                * 100.0
            ),
            2,
        )
    return {"mae_kw": mae, "rmse_kw": rmse, "mape_pct": mape}


class EnergyDemandForecaster:
    """Short-term building energy demand forecaster (6h, 12h, 24h)."""

    FEATURE_COLUMNS = [
        "lag_1_kw",
        "lag_24_kw",
        "rolling_6_kw",
        "outdoor_temp_c",
        "indoor_temp_c",
        "humidity_pct",
        "occupancy_count",
        "hour_sin",
        "hour_cos",
        "day_of_week",
        "is_weekend",
        "is_operating",
        "tariff_per_kwh",
    ]

    def __init__(self, building: Building, settings: BuildingSettings) -> None:
        self.building = building
        self.settings = settings
        self.simulator = ThermalRCBuildingSimulator(building, settings)

    def _build_training_frame(
        self, history: Sequence[SimulationObservation]
    ) -> "pd.DataFrame":
        import pandas as pd

        sorted_hist = sorted(history, key=lambda x: ensure_utc(x.recorded_at))
        rows = []
        powers = [float(obs.total_power_kw) for obs in sorted_hist]

        for idx, obs in enumerate(sorted_hist):
            if idx == 0:
                continue
            ts = ensure_utc(obs.recorded_at)
            lag_1 = powers[idx - 1]
            lag_24 = powers[idx - 24] if idx >= 24 else powers[0]
            window_start = max(0, idx - 6)
            rolling_6 = float(np.mean(powers[window_start:idx]))
            hour = ts.hour + ts.minute / 60.0
            rows.append(
                {
                    "lag_1_kw": lag_1,
                    "lag_24_kw": lag_24,
                    "rolling_6_kw": rolling_6,
                    "outdoor_temp_c": float(obs.outdoor_temp_c),
                    "indoor_temp_c": float(obs.indoor_temp_c),
                    "humidity_pct": float(obs.humidity_pct),
                    "occupancy_count": float(obs.occupancy_count),
                    "hour_sin": math.sin(2 * math.pi * hour / 24.0),
                    "hour_cos": math.cos(2 * math.pi * hour / 24.0),
                    "day_of_week": float(ts.weekday()),
                    "is_weekend": 1.0 if ts.weekday() >= 5 else 0.0,
                    "is_operating": 1.0 if obs.is_operating else 0.0,
                    "tariff_per_kwh": float(obs.tariff_per_kwh),
                    "target_kw": float(obs.total_power_kw),
                }
            )
        return pd.DataFrame(rows)

    def _train_regressor(self, X: "pd.DataFrame", y: "pd.Series"):
        if LIGHTGBM_AVAILABLE:
            try:
                from lightgbm import LGBMRegressor  # type: ignore

                model = LGBMRegressor(
                    n_estimators=90,
                    learning_rate=0.06,
                    num_leaves=15,
                    min_child_samples=5,
                    random_state=42,
                    verbose=-1,
                )
                model.fit(X, y)
                return model, "lightgbm_regressor"
            except Exception as exc:
                logger.warning("LightGBM training failed (%s); falling back to sklearn.", exc)

        from sklearn.ensemble import HistGradientBoostingRegressor

        model = HistGradientBoostingRegressor(
            max_iter=90, learning_rate=0.06, max_depth=5, random_state=42
        )
        model.fit(X, y)
        return model, "hist_gradient_boosting"

    def forecast(
        self,
        history: Sequence[SimulationObservation],
        horizon_hours: int = 12,
        override_disturbances=None,
    ) -> ForecastOutput:
        if horizon_hours not in (6, 12, 24):
            raise ValueError("horizon_hours must be 6, 12, or 24.")

        sorted_hist = sorted(history, key=lambda x: ensure_utc(x.recorded_at))
        if not sorted_hist:
            raise ValueError("Historical observations are required to generate a forecast.")

        last_obs = sorted_hist[-1]
        last_time = ensure_utc(last_obs.recorded_at)
        disturbances = (
            override_disturbances
            if override_disturbances is not None
            else self.simulator.predict_disturbances(last_time, horizon_hours)
        )

        # Insufficient history (< 48 hourly rows) -> transparent physics-aware fallback
        if len(sorted_hist) < 48:
            points: List[ForecastPointData] = []
            sim_temp = float(last_obs.indoor_temp_c)
            sp = float(last_obs.hvac_setpoint_c)
            for d in disturbances:
                next_temp, _, _, total_kw, _ = simulate_thermal_step(
                    indoor_temp_c=sim_temp,
                    outdoor_temp_c=d.outdoor_temp_c,
                    setpoint_c=sp,
                    ventilation_pct=float(self.settings.ventilation_min_pct),
                    occupancy_count=d.occupancy_count,
                    building=self.building,
                    settings=self.settings,
                    is_operating=d.is_operating,
                    dt_hours=1.0,
                )
                sim_temp = next_temp
                band = round(max(8.0, total_kw * 0.08), 2)
                points.append(
                    ForecastPointData(
                        target_timestamp=datetime.fromisoformat(d.timestamp),
                        predicted_kw=round(total_kw, 2),
                        lower_bound_kw=round(max(0.0, total_kw - band), 2),
                        upper_bound_kw=round(total_kw + band, 2),
                        predicted_outdoor_temp_c=d.outdoor_temp_c,
                        predicted_occupancy=d.occupancy_count,
                        tariff_per_kwh=d.tariff_per_kwh,
                    )
                )
            return ForecastOutput(
                horizon_hours=horizon_hours,
                model_name="transparent_physics_fallback",
                mae_kw=None,
                rmse_kw=None,
                mape_pct=None,
                training_samples_used=len(sorted_hist),
                points=points,
            )

        df = self._build_training_frame(sorted_hist)
        import pandas as pd
        eval_size = min(horizon_hours, max(6, len(df) // 5))
        train_df = df.iloc[:-eval_size]
        val_df = df.iloc[-eval_size:]

        eval_model, model_name = self._train_regressor(
            train_df[self.FEATURE_COLUMNS], train_df["target_kw"]
        )
        val_preds = eval_model.predict(val_df[self.FEATURE_COLUMNS])
        metrics = compute_forecast_metrics(
            val_df["target_kw"].tolist(), [float(v) for v in val_preds]
        )
        residual_std = float(
            np.std(val_df["target_kw"].to_numpy() - np.asarray(val_preds))
        )
        band_half = max(6.0, 1.28 * residual_std)

        # Fit final model on full available history for forward predictions
        final_model, model_name = self._train_regressor(
            df[self.FEATURE_COLUMNS], df["target_kw"]
        )

        power_buffer = [float(o.total_power_kw) for o in sorted_hist]
        sim_temp = float(last_obs.indoor_temp_c)
        sp = float(last_obs.hvac_setpoint_c)
        points = []

        for d in disturbances:
            ts = datetime.fromisoformat(d.timestamp)
            lag_1 = power_buffer[-1]
            lag_24 = power_buffer[-24] if len(power_buffer) >= 24 else power_buffer[0]
            rolling_6 = float(np.mean(power_buffer[-6:]))
            hour = ts.hour + ts.minute / 60.0

            row = pd.DataFrame(
                [
                    {
                        "lag_1_kw": lag_1,
                        "lag_24_kw": lag_24,
                        "rolling_6_kw": rolling_6,
                        "outdoor_temp_c": d.outdoor_temp_c,
                        "indoor_temp_c": sim_temp,
                        "humidity_pct": d.humidity_pct,
                        "occupancy_count": float(d.occupancy_count),
                        "hour_sin": math.sin(2 * math.pi * hour / 24.0),
                        "hour_cos": math.cos(2 * math.pi * hour / 24.0),
                        "day_of_week": float(ts.weekday()),
                        "is_weekend": 1.0 if ts.weekday() >= 5 else 0.0,
                        "is_operating": 1.0 if d.is_operating else 0.0,
                        "tariff_per_kwh": d.tariff_per_kwh,
                    }
                ]
            )
            pred_kw = max(0.0, float(final_model.predict(row)[0]))
            power_buffer.append(pred_kw)

            sim_temp, _, _, _, _ = simulate_thermal_step(
                indoor_temp_c=sim_temp,
                outdoor_temp_c=d.outdoor_temp_c,
                setpoint_c=sp,
                ventilation_pct=float(self.settings.ventilation_min_pct),
                occupancy_count=d.occupancy_count,
                building=self.building,
                settings=self.settings,
                is_operating=d.is_operating,
                dt_hours=1.0,
            )

            points.append(
                ForecastPointData(
                    target_timestamp=ts,
                    predicted_kw=round(pred_kw, 2),
                    lower_bound_kw=round(max(0.0, pred_kw - band_half), 2),
                    upper_bound_kw=round(pred_kw + band_half, 2),
                    predicted_outdoor_temp_c=d.outdoor_temp_c,
                    predicted_occupancy=d.occupancy_count,
                    tariff_per_kwh=d.tariff_per_kwh,
                )
            )

        return ForecastOutput(
            horizon_hours=horizon_hours,
            model_name=model_name,
            mae_kw=metrics["mae_kw"],
            rmse_kw=metrics["rmse_kw"],
            mape_pct=metrics["mape_pct"],
            training_samples_used=len(df),
            points=points,
        )
