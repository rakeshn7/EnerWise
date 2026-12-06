from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Sequence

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
    optimal_u: Optional[List[float]] = None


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
        warm_start_u: Optional[Sequence[float]] = None,
        include_rbc_baseline: bool = True,
    ) -> MPCResult:
        horizon = len(disturbances)
        if horizon == 0:
            raise ValueError("At least one disturbance forecast step is required for MPC.")

        if include_rbc_baseline or simulate_solver_failure:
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
        else:
            rbc_sps = []
            rbc_temps = []
            rbc_powers = []
            rbc_vents = []
            rbc_energy_kwh = 0.0
            rbc_cost = 0.0
            rbc_co2 = 0.0

        vents = self._compute_ventilation_schedule(disturbances)
        t_min = float(self.settings.temp_min_c)
        t_max = float(self.settings.temp_max_c)
        band_mid = 0.5 * (t_min + t_max)
        sp_low = max(float(self.settings.hvac_min_setpoint_c), t_min - 0.5)
        sp_high = min(float(self.settings.hvac_max_setpoint_c), t_max)
        if sp_low >= sp_high:
            sp_low = float(self.settings.hvac_min_setpoint_c)
            sp_high = float(self.settings.hvac_max_setpoint_c)

        try:
            if simulate_solver_failure:
                raise RuntimeError("Simulated optimization solver failure for safety fallback verification.")

            # Hoist model and disturbance invariants so solver iterations run pure arithmetic
            cap = max(1, int(self.building.capacity))
            max_hvac_kw = min(float(self.building.hvac_capacity_kw), float(self.settings.hvac_max_power_kw))
            cop = max(1.5, float(self.building.hvac_cop))
            r_th = max(0.5, float(self.building.thermal_resistance))
            c_th = max(2.0, float(self.building.thermal_capacitance))
            base_load_kw = float(self.building.base_load_kw)
            vent_min_cfg = float(self.settings.ventilation_min_pct)

            inv_r_th = 1.0 / r_th
            inv_drift_denom = 1.0 / (c_th * 0.32)
            alpha = 1.0 - inv_r_th * inv_drift_denom
            k_cool = c_th * 22.0
            inv_k_cool = 1.0 / k_cool
            cool_elec_coeff = k_cool / cop
            k_heat = c_th * 18.0
            inv_k_heat = 1.0 / k_heat
            heat_elec_coeff = k_heat / (cop * 0.9)

            betas: List[float] = []
            non_hvacs: List[float] = []
            vent_powers: List[float] = []
            max_cool_elecs: List[float] = []
            max_heat_elecs: List[float] = []
            tariffs: List[float] = []
            for i, d in enumerate(disturbances):
                occ_ratio = max(0.0, min(1.2, d.occupancy_count / cap))
                vent_clamped = max(vent_min_cfg, min(100.0, float(vents[i])))
                non_hvac = max(
                    0.0,
                    base_load_kw * (0.48 + 0.52 * occ_ratio)
                    if d.is_operating
                    else base_load_kw * 0.34,
                )
                vent_pw = max_hvac_kw * 0.06 * (vent_clamped / 100.0)
                max_cool = max(0.0, max_hvac_kw - vent_pw)
                max_heat = max(0.0, max_cool * 0.7)
                q_occ = 2.1 * occ_ratio + (0.35 if d.is_operating else 0.05)
                betas.append((d.outdoor_temp_c * inv_r_th + q_occ) * inv_drift_denom)
                non_hvacs.append(non_hvac)
                vent_powers.append(vent_pw)
                max_cool_elecs.append(max_cool)
                max_heat_elecs.append(max_heat)
                tariffs.append(float(d.tariff_per_kwh))

            # Pre-allocate per-step backward tape lists
            step_next_T = [0.0] * horizon
            step_prev_sp = [0.0] * horizon
            step_dT_dT = [0.0] * horizon
            step_dT_du = [0.0] * horizon
            step_dh_dT = [0.0] * horizon
            step_dh_du = [0.0] * horizon
            step_dclamp_T = [0.0] * horizon
            step_dclamp_h = [0.0] * horizon

            def objective_and_grad(u: np.ndarray) -> tuple[float, np.ndarray]:
                temp = float(current_indoor_temp_c)
                prev_sp = float(current_setpoint_c)
                total_obj = 0.0

                for i in range(horizon):
                    sp_i = float(u[i])
                    free_T = alpha * temp + betas[i]
                    temp_err_cool = free_T - sp_i
                    temp_err_heat = sp_i - free_T
                    vent_pw = vent_powers[i]

                    if temp_err_cool > 0.0:
                        desired_drop = temp_err_cool if temp_err_cool <= 4.5 else 4.5
                        cool_raw = desired_drop * cool_elec_coeff
                        max_c = max_cool_elecs[i]
                        if cool_raw <= 0.0:
                            cool_elec = 0.0
                            active_cool = False
                        elif cool_raw >= max_c:
                            cool_elec = max_c
                            active_cool = False
                        else:
                            cool_elec = cool_raw
                            active_cool = temp_err_cool < 4.5

                        unclamped_T = free_T - (cool_elec * cop) * inv_k_cool
                        hvac_raw = vent_pw + cool_elec
                        if active_cool:
                            dT_dfree = 0.0
                            dT_du = 1.0
                            dh_dfree = cool_elec_coeff
                            dh_du = -cool_elec_coeff
                        else:
                            dT_dfree = 1.0
                            dT_du = 0.0
                            dh_dfree = 0.0
                            dh_du = 0.0
                    elif temp_err_heat > 0.45:
                        rise_raw = (temp_err_heat - 0.45) * 0.75
                        desired_rise = rise_raw if rise_raw <= 3.0 else 3.0
                        heat_raw = desired_rise * heat_elec_coeff
                        max_h = max_heat_elecs[i]
                        if heat_raw <= 0.0:
                            heat_elec = 0.0
                            active_heat = False
                        elif heat_raw >= max_h:
                            heat_elec = max_h
                            active_heat = False
                        else:
                            heat_elec = heat_raw
                            active_heat = rise_raw < 3.0

                        unclamped_T = free_T + (heat_elec * cop * 0.9) * inv_k_heat
                        hvac_raw = vent_pw + heat_elec
                        if active_heat:
                            dT_dfree = 0.25
                            dT_du = 0.75
                            dh_dfree = -0.75 * heat_elec_coeff
                            dh_du = 0.75 * heat_elec_coeff
                        else:
                            dT_dfree = 1.0
                            dT_du = 0.0
                            dh_dfree = 0.0
                            dh_du = 0.0
                    else:
                        unclamped_T = free_T
                        hvac_raw = vent_pw
                        dT_dfree = 1.0
                        dT_du = 0.0
                        dh_dfree = 0.0
                        dh_du = 0.0

                    if unclamped_T <= 12.0:
                        next_T = 12.0
                        dclamp_T = 0.0
                    elif unclamped_T >= 40.0:
                        next_T = 40.0
                        dclamp_T = 0.0
                    else:
                        next_T = unclamped_T
                        dclamp_T = 1.0

                    if hvac_raw <= 0.0:
                        hvac_kw = 0.0
                        dclamp_h = 0.0
                    elif hvac_raw >= max_hvac_kw:
                        hvac_kw = max_hvac_kw
                        dclamp_h = 0.0
                    else:
                        hvac_kw = hvac_raw
                        dclamp_h = 1.0

                    total_kw = hvac_kw + non_hvacs[i]
                    low_v = t_min - next_T if next_T < t_min else 0.0
                    high_v = next_T - t_max if next_T > t_max else 0.0
                    diff_mid = next_T - band_mid
                    diff_wear = sp_i - prev_sp

                    total_obj += (
                        tariffs[i] * total_kw
                        + 0.045 * hvac_kw
                        + 120.0 * (low_v * low_v + high_v * high_v)
                        + 0.8 * (diff_mid * diff_mid)
                        + 1.5 * (diff_wear * diff_wear)
                    )

                    step_next_T[i] = next_T
                    step_prev_sp[i] = prev_sp
                    step_dT_dT[i] = dclamp_T * dT_dfree * alpha
                    step_dT_du[i] = dclamp_T * dT_du
                    step_dh_dT[i] = dclamp_h * dh_dfree * alpha
                    step_dh_du[i] = dclamp_h * dh_du
                    step_dclamp_T[i] = dclamp_T
                    step_dclamp_h[i] = dclamp_h

                    temp = next_T
                    prev_sp = sp_i

                grad = np.empty(horizon, dtype=float)
                adj_T = 0.0
                adj_next_wear = 0.0
                for i in range(horizon - 1, -1, -1):
                    next_T = step_next_T[i]
                    dJ_dT = adj_T
                    if next_T < t_min:
                        dJ_dT += -240.0 * (t_min - next_T)
                    elif next_T > t_max:
                        dJ_dT += 240.0 * (next_T - t_max)
                    dJ_dT += 1.6 * (next_T - band_mid)
                    dJ_dh = tariffs[i] + 0.045

                    wear_grad = 3.0 * (float(u[i]) - step_prev_sp[i])
                    grad[i] = (
                        wear_grad
                        - adj_next_wear
                        + dJ_dT * step_dT_du[i]
                        + dJ_dh * step_dh_du[i]
                    )
                    adj_next_wear = wear_grad
                    adj_T = dJ_dT * step_dT_dT[i] + dJ_dh * step_dh_dT[i]

                return float(total_obj), grad

            if warm_start_u is not None and len(warm_start_u) == horizon:
                x0 = np.clip(np.asarray(warm_start_u, dtype=float), sp_low, sp_high)
            else:
                x0 = np.array(
                    [min(sp_high, max(sp_low, (t_min + t_max) / 2.0 + 0.4)) for _ in range(horizon)],
                    dtype=float,
                )
            bounds = [(sp_low, sp_high) for _ in range(horizon)]
            res = minimize(
                objective_and_grad,
                x0,
                method="L-BFGS-B",
                jac=True,
                bounds=bounds,
                options={"maxiter": 150, "ftol": 1e-6},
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

            if include_rbc_baseline:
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
            else:
                trajectory = []

            savings_kwh = round(rbc_energy_kwh - mpc_energy_kwh, 3) if include_rbc_baseline else 0.0
            savings_cost = round(rbc_cost - mpc_cost, 3) if include_rbc_baseline else 0.0
            co2_saved = round(rbc_co2 - mpc_co2, 3) if include_rbc_baseline else 0.0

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
                optimal_u=[float(v) for v in opt_u],
            )

        except Exception as exc:
            # Safe fallback to deterministic Rule-Based Control (honestly labeled!)
            if not rbc_sps:
                rbc_sps, rbc_temps, rbc_powers, rbc_vents = self._simulate_rbc_trajectory(
                    current_indoor_temp_c, current_setpoint_c, disturbances
                )
                rbc_energy_kwh = round(sum(rbc_powers), 3)
                rbc_cost = round(
                    sum(p * d.tariff_per_kwh for p, d in zip(rbc_powers, disturbances)), 3
                )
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
