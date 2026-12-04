from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

import numpy as np
from scipy.optimize import minimize

from app.controllers.rbc import RuleBasedController
from app.models.building import Building, BuildingSettings
from app.services.calculations import compute_co2_emissions_kg, compute_energy_cost
from app.simulation.engine import simulate_thermal_step
from app.simulation.interface import DisturbanceForecast


@dataclass
class MPCTrajectoryPoint:
    step_hour: int
    timestamp: str
    outdoor_temp_c: float
    occupancy_count: int
    tariff_per_kwh: float
    rbc_setpoint_c: float
    mpc_setpoint_c: float
    rbc_indoor_temp_c: float
    mpc_indoor_temp_c: float
    rbc_power_kw: float
    mpc_power_kw: float
    ventilation_pct: float


@dataclass
class MPCResult:
    requested_mode: str
    actual_mode: str
    fallback_triggered: bool
    fallback_reason: Optional[str]
    horizon_hours: int
    solver_status: str
    objective_value: float
    predicted_energy_kwh: float
    baseline_rbc_energy_kwh: float
    estimated_cost: float
    baseline_rbc_cost: float
    estimated_savings_kwh: float
    estimated_savings_cost: float
    estimated_co2_saved_kg: float
    current_setpoint_c: float
    recommended_setpoint_c: float
    ventilation_pct: float
    hvac_mode: str
    comfort_constraint_ok: bool
    ventilation_constraint_ok: bool
    equipment_constraint_ok: bool
    safety_status: str
    explanation: str
    trajectory: List[MPCTrajectoryPoint]


class ModelPredictiveController:
    """Constrained SciPy Model Predictive Controller using the documented RC thermal model."""

    def __init__(self, building: Building, settings: BuildingSettings) -> None:
        self.building = building
        self.settings = settings
        self.rbc = RuleBasedController(building, settings)

    def _simulate_rbc_trajectory(
        self,
        initial_temp_c: float,
        current_setpoint_c: float,
        disturbances: List[DisturbanceForecast],
    ) -> tuple[List[float], List[float], List[float], List[float]]:
        temp = initial_temp_c
        sp_prev = current_setpoint_c
        rbc_setpoints: List[float] = []
        rbc_temps: List[float] = []
        rbc_powers: List[float] = []
        rbc_vents: List[float] = []

        for d in disturbances:
            hour = datetime.fromisoformat(d.timestamp).hour
            decision = self.rbc.decide(
                indoor_temp_c=temp,
                outdoor_temp_c=d.outdoor_temp_c,
                occupancy_count=d.occupancy_count,
                hour_of_day=hour,
                tariff_per_kwh=d.tariff_per_kwh,
                current_setpoint_c=sp_prev,
            )
            next_temp, _, _, total_kw, _ = simulate_thermal_step(
                indoor_temp_c=temp,
                outdoor_temp_c=d.outdoor_temp_c,
                setpoint_c=decision.applied_setpoint_c,
                ventilation_pct=decision.ventilation_pct,
                occupancy_count=d.occupancy_count,
                building=self.building,
                settings=self.settings,
                is_operating=d.is_operating,
                dt_hours=1.0,
            )
            rbc_setpoints.append(decision.applied_setpoint_c)
            rbc_temps.append(next_temp)
            rbc_powers.append(total_kw)
            rbc_vents.append(decision.ventilation_pct)
            temp = next_temp
            sp_prev = decision.applied_setpoint_c

        return rbc_setpoints, rbc_temps, rbc_powers, rbc_vents

    def _compute_ventilation_schedule(
        self, disturbances: List[DisturbanceForecast]
    ) -> List[float]:
        cap = max(1, int(self.building.capacity))
        vent_min = float(self.settings.ventilation_min_pct)
        return [
            round(min(100.0, max(vent_min, vent_min + 35.0 * (d.occupancy_count / cap))), 1)
            for d in disturbances
        ]

    def optimize(
        self,
        current_indoor_temp_c: float,
        current_setpoint_c: float,
        disturbances: List[DisturbanceForecast],
        simulate_solver_failure: bool = False,
    ) -> MPCResult:
        horizon = len(disturbances)
        if horizon == 0:
            raise ValueError("At least one disturbance forecast step is required for MPC.")

        rbc_sps, rbc_temps, rbc_powers, rbc_vents = self._simulate_rbc_trajectory(
            current_indoor_temp_c, current_setpoint_c, disturbances
        )
        rbc_energy_kwh = round(sum(rbc_powers), 3)
        rbc_cost = round(
            sum(p * d.tariff_per_kwh for p, d in zip(rbc_powers, disturbances)), 3
        )
        rbc_co2 = compute_co2_emissions_kg(
            rbc_energy_kwh, self.settings.grid_emission_factor_kg_per_kwh
        )

        vents = self._compute_ventilation_schedule(disturbances)
        t_min = float(self.settings.temp_min_c)
        t_max = float(self.settings.temp_max_c)
        sp_low = max(float(self.settings.hvac_min_setpoint_c), t_min - 0.5)
        sp_high = min(float(self.settings.hvac_max_setpoint_c), t_max)
        if sp_low >= sp_high:
            sp_low = float(self.settings.hvac_min_setpoint_c)
            sp_high = float(self.settings.hvac_max_setpoint_c)

        try:
            if simulate_solver_failure:
                raise RuntimeError("Simulated optimization solver failure for safety fallback verification.")

            def objective(u: np.ndarray) -> float:
                temp = current_indoor_temp_c
                prev_sp = current_setpoint_c
                cost_term = 0.0
                comfort_term = 0.0
                energy_term = 0.0
                wear_term = 0.0

                for i, d in enumerate(disturbances):
                    sp_i = float(u[i])
                    next_temp, hvac_kw, _, total_kw, _ = simulate_thermal_step(
                        indoor_temp_c=temp,
                        outdoor_temp_c=d.outdoor_temp_c,
                        setpoint_c=sp_i,
                        ventilation_pct=vents[i],
                        occupancy_count=d.occupancy_count,
                        building=self.building,
                        settings=self.settings,
                        is_operating=d.is_operating,
                        dt_hours=1.0,
                        round_outputs=False,
                    )
                    cost_term += d.tariff_per_kwh * total_kw
                    energy_term += 0.045 * hvac_kw
                    low_violation = max(0.0, t_min - next_temp)
                    high_violation = max(0.0, next_temp - t_max)
                    comfort_term += 120.0 * (low_violation**2 + high_violation**2)
                    # Gentle centering within comfort band weighted lightly so peak-price pre-cooling works
                    band_mid = 0.5 * (t_min + t_max)
                    comfort_term += 0.8 * (next_temp - band_mid) ** 2
                    wear_term += 1.5 * (sp_i - prev_sp) ** 2
                    temp = next_temp
                    prev_sp = sp_i

                return float(cost_term + comfort_term + energy_term + wear_term)

            # Warm start inside comfort band
            x0 = np.array(
                [min(sp_high, max(sp_low, (t_min + t_max) / 2.0 + 0.4)) for _ in range(horizon)],
                dtype=float,
            )
            bounds = [(sp_low, sp_high) for _ in range(horizon)]
            res = minimize(
                objective,
                x0,
                method="L-BFGS-B",
                bounds=bounds,
                options={"maxiter": 150, "ftol": 1e-6, "eps": 1e-4},
            )

            if not np.all(np.isfinite(res.x)) or (not res.success and res.nit == 0):
                raise RuntimeError(f"SciPy optimizer failed: {res.message}")

            opt_u = np.clip(res.x, sp_low, sp_high)
            mpc_temps: List[float] = []
            mpc_powers: List[float] = []
            temp = current_indoor_temp_c
            first_status = "eco_standby"

            for i, d in enumerate(disturbances):
                sp_i = round(float(opt_u[i]), 2)
                next_temp, _, _, total_kw, hvac_status = simulate_thermal_step(
                    indoor_temp_c=temp,
                    outdoor_temp_c=d.outdoor_temp_c,
                    setpoint_c=sp_i,
                    ventilation_pct=vents[i],
                    occupancy_count=d.occupancy_count,
                    building=self.building,
                    settings=self.settings,
                    is_operating=d.is_operating,
                    dt_hours=1.0,
                )
                if i == 0:
                    first_status = hvac_status
                mpc_temps.append(next_temp)
                mpc_powers.append(total_kw)
                temp = next_temp

            mpc_energy_kwh = round(sum(mpc_powers), 3)
            mpc_cost = round(
                sum(p * d.tariff_per_kwh for p, d in zip(mpc_powers, disturbances)), 3
            )
            mpc_co2 = compute_co2_emissions_kg(
                mpc_energy_kwh, self.settings.grid_emission_factor_kg_per_kwh
            )

            # Safety Check verification
            rec_sp = round(float(opt_u[0]), 2)
            comfort_ok = all(t_min - 0.35 <= t <= t_max + 0.35 for t in mpc_temps)
            vent_ok = all(v >= self.settings.ventilation_min_pct for v in vents)
            equip_ok = all(
                self.settings.hvac_min_setpoint_c <= float(s) <= self.settings.hvac_max_setpoint_c
                for s in opt_u
            ) and all(p <= self.building.base_load_kw + self.settings.hvac_max_power_kw + 1.0 for p in mpc_powers)

            if not equip_ok or not vent_ok:
                raise RuntimeError("MPC candidate trajectory violated equipment or ventilation limits.")

            trajectory = [
                MPCTrajectoryPoint(
                    step_hour=d.step_hour,
                    timestamp=d.timestamp,
                    outdoor_temp_c=d.outdoor_temp_c,
                    occupancy_count=d.occupancy_count,
                    tariff_per_kwh=d.tariff_per_kwh,
                    rbc_setpoint_c=rbc_sps[i],
                    mpc_setpoint_c=round(float(opt_u[i]), 2),
                    rbc_indoor_temp_c=rbc_temps[i],
                    mpc_indoor_temp_c=mpc_temps[i],
                    rbc_power_kw=rbc_powers[i],
                    mpc_power_kw=mpc_powers[i],
                    ventilation_pct=vents[i],
                )
                for i, d in enumerate(disturbances)
            ]

            savings_kwh = round(rbc_energy_kwh - mpc_energy_kwh, 3)
            savings_cost = round(rbc_cost - mpc_cost, 3)
            co2_saved = round(rbc_co2 - mpc_co2, 3)

            explanation = (
                f"Constrained MPC optimized a {horizon}-hour horizon minimizing electricity cost, "
                f"thermal comfort deviation ({t_min:.1f}–{t_max:.1f} °C), HVAC cycling, and total energy. "
                f"Recommended immediate temperature setpoint: {rec_sp:.1f} °C with {vents[0]:.0f}% ventilation "
                f"(estimated {savings_kwh:.1f} kWh and ${savings_cost:.2f} savings vs Rule-Based baseline)."
            )

            return MPCResult(
                requested_mode="MPC",
                actual_mode="MPC",
                fallback_triggered=False,
                fallback_reason=None,
                horizon_hours=horizon,
                solver_status="OPTIMAL",
                objective_value=round(float(res.fun), 3),
                predicted_energy_kwh=mpc_energy_kwh,
                baseline_rbc_energy_kwh=rbc_energy_kwh,
                estimated_cost=mpc_cost,
                baseline_rbc_cost=rbc_cost,
                estimated_savings_kwh=savings_kwh,
                estimated_savings_cost=savings_cost,
                estimated_co2_saved_kg=co2_saved,
                current_setpoint_c=round(float(current_setpoint_c), 2),
                recommended_setpoint_c=rec_sp,
                ventilation_pct=vents[0],
                hvac_mode=first_status,
                comfort_constraint_ok=comfort_ok,
                ventilation_constraint_ok=vent_ok,
                equipment_constraint_ok=equip_ok,
                safety_status="PASSED" if comfort_ok else "COMFORT_WARNING",
                explanation=explanation,
                trajectory=trajectory,
            )

        except Exception as exc:
            # Safe fallback to deterministic Rule-Based Control (honestly labeled!)
            first_d = disturbances[0]
            first_hour = datetime.fromisoformat(first_d.timestamp).hour
            rbc_decision = self.rbc.decide(
                indoor_temp_c=current_indoor_temp_c,
                outdoor_temp_c=first_d.outdoor_temp_c,
                occupancy_count=first_d.occupancy_count,
                hour_of_day=first_hour,
                tariff_per_kwh=first_d.tariff_per_kwh,
                current_setpoint_c=current_setpoint_c,
            )
            trajectory = [
                MPCTrajectoryPoint(
                    step_hour=d.step_hour,
                    timestamp=d.timestamp,
                    outdoor_temp_c=d.outdoor_temp_c,
                    occupancy_count=d.occupancy_count,
                    tariff_per_kwh=d.tariff_per_kwh,
                    rbc_setpoint_c=rbc_sps[i],
                    mpc_setpoint_c=rbc_sps[i],
                    rbc_indoor_temp_c=rbc_temps[i],
                    mpc_indoor_temp_c=rbc_temps[i],
                    rbc_power_kw=rbc_powers[i],
                    mpc_power_kw=rbc_powers[i],
                    ventilation_pct=rbc_vents[i],
                )
                for i, d in enumerate(disturbances)
            ]
            return MPCResult(
                requested_mode="MPC",
                actual_mode="MPC_FALLBACK_TO_RBC",
                fallback_triggered=True,
                fallback_reason=str(exc),
                horizon_hours=horizon,
                solver_status="FALLBACK_TO_RBC",
                objective_value=rbc_cost,
                predicted_energy_kwh=rbc_energy_kwh,
                baseline_rbc_energy_kwh=rbc_energy_kwh,
                estimated_cost=rbc_cost,
                baseline_rbc_cost=rbc_cost,
                estimated_savings_kwh=0.0,
                estimated_savings_cost=0.0,
                estimated_co2_saved_kg=0.0,
                current_setpoint_c=round(float(current_setpoint_c), 2),
                recommended_setpoint_c=rbc_decision.applied_setpoint_c,
                ventilation_pct=rbc_decision.ventilation_pct,
                hvac_mode=rbc_decision.hvac_mode,
                comfort_constraint_ok=rbc_decision.comfort_constraint_ok,
                ventilation_constraint_ok=rbc_decision.ventilation_constraint_ok,
                equipment_constraint_ok=rbc_decision.equipment_constraint_ok,
                safety_status="FALLBACK",
                explanation=f"Safety fallback activated ({exc}). Using deterministic Rule-Based Control: {rbc_decision.reason}",
                trajectory=trajectory,
            )
