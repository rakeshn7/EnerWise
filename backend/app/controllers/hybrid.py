from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from app.controllers.rbc import RuleBasedController
from app.core.security import utc_now
from app.models.building import Building, BuildingSettings
from app.optimization.mpc import MPCResult, ModelPredictiveController
from app.rl.env import encode_rl_observation, map_rl_action
from app.rl.trainer import load_rl_policy
from app.safety.shield import (
    DeterministicSafetyShield,
    ProposedHVACAction,
    SafetyValidationResult,
    SensorSnapshot,
)
from app.simulation.engine import ThermalRCBuildingSimulator, simulate_thermal_step, is_hour_operating


@dataclass
class HybridControlDecision:
    requested_controller: str
    actual_controller: str
    proposed_setpoint_c: float
    proposed_ventilation_pct: float
    safety_result: SafetyValidationResult
    hvac_mode: str
    predicted_power_kw: float
    reasoning: str
    mpc_result: Optional[MPCResult] = None


class HybridControlService:
    """
    Coordinates Rule-Based Control (RBC), constrained MPC, trained SAC RL policy,
    and the independent Deterministic Safety Shield.
    """

    def __init__(
        self,
        building: Building,
        settings: BuildingSettings,
        models_dir: Optional[Path] = None,
    ) -> None:
        self.building = building
        self.settings = settings
        self.models_dir = models_dir
        self.rbc = RuleBasedController(building, settings)
        self.mpc = ModelPredictiveController(building, settings)
        self.shield = DeterministicSafetyShield(building, settings)
        self.simulator = ThermalRCBuildingSimulator(building, settings)

    def _predict_with_rl(
        self,
        model,
        indoor_temp_c: float,
        outdoor_temp_c: float,
        humidity_pct: float,
        occupancy_count: int,
        total_power_kw: float,
        tariff_per_kwh: float,
        ts: datetime,
        predicted_demand_kw: float,
    ) -> tuple[float, float]:
        obs_vec = encode_rl_observation(
            self.building,
            self.settings,
            indoor_temp_c=indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            humidity_pct=humidity_pct,
            occupancy_count=occupancy_count,
            total_power_kw=total_power_kw,
            tariff_per_kwh=tariff_per_kwh,
            recorded_at=ts,
            predicted_next_kw=predicted_demand_kw,
        )
        action, _ = model.predict(obs_vec, deterministic=True)
        return map_rl_action(self.settings, action)

    def decide_step(
        self,
        requested_mode: str,
        indoor_temp_c: float,
        outdoor_temp_c: float,
        humidity_pct: float,
        occupancy_count: int,
        current_setpoint_c: float,
        timestamp: Optional[datetime],
        tariff_per_kwh: float,
        predicted_demand_kw: float,
        disturbances=None,
        warm_start_u: Optional[Sequence[float]] = None,
        include_mpc_details: bool = True,
    ) -> HybridControlDecision:
        ts = timestamp or utc_now()
        mode = requested_mode.upper()
        snap = SensorSnapshot(
            indoor_temp_c=indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            humidity_pct=humidity_pct,
            occupancy_count=occupancy_count,
            hour_of_day=ts.hour,
            tariff_per_kwh=tariff_per_kwh,
            current_setpoint_c=current_setpoint_c,
        )

        if mode == "RBC":
            dec = self.rbc.decide(
                indoor_temp_c=indoor_temp_c,
                outdoor_temp_c=outdoor_temp_c,
                occupancy_count=occupancy_count,
                hour_of_day=ts.hour,
                tariff_per_kwh=tariff_per_kwh,
                current_setpoint_c=current_setpoint_c,
            )
            safety = self.shield.validate(
                snap,
                ProposedHVACAction(
                    source_controller="RBC",
                    setpoint_c=dec.applied_setpoint_c,
                    ventilation_pct=dec.ventilation_pct,
                ),
            )
            _, hvac_kw, _, total_kw, hvac_mode = simulate_thermal_step(
                indoor_temp_c=indoor_temp_c,
                outdoor_temp_c=outdoor_temp_c,
                setpoint_c=safety.final_setpoint_c,
                ventilation_pct=safety.final_ventilation_pct,
                occupancy_count=occupancy_count,
                building=self.building,
                settings=self.settings,
                is_operating=is_hour_operating(
                    ts.hour, self.building.operating_start_hour, self.building.operating_end_hour
                ),
                dt_hours=1.0,
            )
            return HybridControlDecision(
                requested_controller="RBC",
                actual_controller="RBC",
                proposed_setpoint_c=dec.applied_setpoint_c,
                proposed_ventilation_pct=dec.ventilation_pct,
                safety_result=safety,
                hvac_mode=hvac_mode,
                predicted_power_kw=total_kw,
                reasoning=dec.reason,
            )

        if mode == "RL":
            model = load_rl_policy(self.building.id, self.models_dir)
            if model is None:
                raise ValueError(
                    "Reinforcement Learning policy is not trained for this building yet. Train SAC before selecting standalone RL mode."
                )
            rl_sp, rl_vent = self._predict_with_rl(
                model,
                indoor_temp_c,
                outdoor_temp_c,
                humidity_pct,
                occupancy_count,
                predicted_demand_kw,
                tariff_per_kwh,
                ts,
                predicted_demand_kw,
            )
            _, est_hvac_kw, _, _, _ = simulate_thermal_step(
                indoor_temp_c=indoor_temp_c,
                outdoor_temp_c=outdoor_temp_c,
                setpoint_c=rl_sp,
                ventilation_pct=rl_vent,
                occupancy_count=occupancy_count,
                building=self.building,
                settings=self.settings,
                is_operating=True,
                dt_hours=1.0,
            )
            safety = self.shield.validate(
                snap,
                ProposedHVACAction(
                    source_controller="RL",
                    setpoint_c=rl_sp,
                    ventilation_pct=rl_vent,
                    predicted_hvac_power_kw=est_hvac_kw,
                ),
            )
            _, _, _, total_kw, hvac_mode = simulate_thermal_step(
                indoor_temp_c=indoor_temp_c,
                outdoor_temp_c=outdoor_temp_c,
                setpoint_c=safety.final_setpoint_c,
                ventilation_pct=safety.final_ventilation_pct,
                occupancy_count=occupancy_count,
                building=self.building,
                settings=self.settings,
                is_operating=True,
                dt_hours=1.0,
            )
            return HybridControlDecision(
                requested_controller="RL",
                actual_controller="RL" if safety.decision != "FALLBACK_TO_RBC" else "RL_FALLBACK_TO_RBC",
                proposed_setpoint_c=rl_sp,
                proposed_ventilation_pct=rl_vent,
                safety_result=safety,
                hvac_mode=hvac_mode,
                predicted_power_kw=total_kw,
                reasoning=(
                    f"Trained SAC Reinforcement Learning policy proposed {rl_sp:.1f} °C and "
                    f"{rl_vent:.0f}% ventilation; Safety Shield status: {safety.decision}."
                ),
            )

        # MPC or HYBRID (MPC + RL)
        horizon = max(1, min(12, self.settings.mpc_horizon_hours))
        dist = disturbances or self.simulator.predict_disturbances(ts, horizon)
        mpc_res = self.mpc.optimize(
            current_indoor_temp_c=indoor_temp_c,
            current_setpoint_c=current_setpoint_c,
            disturbances=dist,
            warm_start_u=warm_start_u,
            include_rbc_baseline=include_mpc_details,
        )

        proposed_sp = mpc_res.recommended_setpoint_c
        proposed_vent = mpc_res.ventilation_pct
        actual_ctrl = mpc_res.actual_mode
        reasoning = mpc_res.explanation

        if mode == "HYBRID" and not mpc_res.fallback_triggered:
            model = load_rl_policy(self.building.id, self.models_dir)
            if model is not None:
                rl_sp, rl_vent = self._predict_with_rl(
                    model,
                    indoor_temp_c,
                    outdoor_temp_c,
                    humidity_pct,
                    occupancy_count,
                    predicted_demand_kw,
                    tariff_per_kwh,
                    ts,
                    predicted_demand_kw,
                )
                # Bounded adaptive residual around MPC trajectory (+/- 0.8 °C)
                delta = max(-0.8, min(0.8, 0.35 * (rl_sp - proposed_sp)))
                proposed_sp = round(proposed_sp + delta, 2)
                proposed_vent = round(0.75 * proposed_vent + 0.25 * rl_vent, 1)
                actual_ctrl = "HYBRID"
                reasoning = (
                    f"Hybrid MPC + SAC Controller: MPC planned {mpc_res.recommended_setpoint_c:.1f} °C "
                    f"over {mpc_res.horizon_hours}h and trained SAC policy applied bounded adaptive "
                    f"adjustment ({delta:+.2f} °C -> {proposed_sp:.1f} °C)."
                )
            else:
                actual_ctrl = "MPC"
                reasoning = (
                    f"{mpc_res.explanation} (Hybrid mode using constrained MPC; SAC RL policy not yet trained)."
                )

        _, est_hvac_kw, _, _, _ = simulate_thermal_step(
            indoor_temp_c=indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            setpoint_c=proposed_sp,
            ventilation_pct=proposed_vent,
            occupancy_count=occupancy_count,
            building=self.building,
            settings=self.settings,
            is_operating=True,
            dt_hours=1.0,
        )
        safety = self.shield.validate(
            snap,
            ProposedHVACAction(
                source_controller=actual_ctrl,
                setpoint_c=proposed_sp,
                ventilation_pct=proposed_vent,
                predicted_hvac_power_kw=est_hvac_kw,
            ),
        )
        _, _, _, total_kw, hvac_mode = simulate_thermal_step(
            indoor_temp_c=indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            setpoint_c=safety.final_setpoint_c,
            ventilation_pct=safety.final_ventilation_pct,
            occupancy_count=occupancy_count,
            building=self.building,
            settings=self.settings,
            is_operating=True,
            dt_hours=1.0,
        )
        return HybridControlDecision(
            requested_controller=mode,
            actual_controller=actual_ctrl if safety.decision != "FALLBACK_TO_RBC" else "MPC_FALLBACK_TO_RBC",
            proposed_setpoint_c=proposed_sp,
            proposed_ventilation_pct=proposed_vent,
            safety_result=safety,
            hvac_mode=hvac_mode,
            predicted_power_kw=total_kw,
            reasoning=reasoning,
            mpc_result=mpc_res,
        )
