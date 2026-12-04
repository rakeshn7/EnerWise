# Reinforcement Learning, Simulation & Verification Methodology

## 1. Gymnasium Environment (`BuildingHVACGymEnv`)

Implemented in `backend/app/rl/env.py`:

- **Observation Space (`Box(9,)`, float32)**:
  1. Normalized indoor temperature `(T_in - 22.0) / 10.0`
  2. Normalized outdoor temperature `(T_out - 25.0) / 15.0`
  3. Relative humidity `humidity_pct / 100.0`
  4. Occupancy ratio `occupancy / capacity`
  5. Normalized total power `total_power_kw / (hvac_capacity_kw + base_load_kw)`
  6. Normalized electricity tariff `tariff / max(peak_tariff, 0.25)`
  7. `sin(2 * pi * hour / 24)`
  8. `cos(2 * pi * hour / 24)`
  9. Normalized next-hour predicted demand proxy
- **Action Space (`Box(2,)`, float32 in `[-1, 1]`)**:
  - `action[0]`: Continuous setpoint mapped into `[max(hvac_min, temp_min - 0.5), min(hvac_max, temp_max + 0.5)]`
  - `action[1]`: Continuous fresh-air damper mapped into `[ventilation_min_pct, 90.0]`
- **Reward Function**:
  `reward = -(0.8 * energy_norm + 1.4 * cost_norm + 8.0 * comfort_dev^2 + 1.5 * comfort_dev + 2.0 * vent_dev + 0.15 * |Δsetpoint|)`

## 2. Soft Actor-Critic (SAC) Training & Evaluation

- Implemented in `backend/app/rl/trainer.py` (`train_rl_policy`, `evaluate_rl_policy`, `load_rl_policy`, `get_rl_model_status`) and CLI `scripts/train_rl.py`.
- Uses fixed random seed (`seed`), saves checkpoints to `data/rl_models/sac_building_<id>.zip` alongside JSON training metadata (`mean_reward`, `std_reward`, `eval_mean_energy_kwh`, `eval_comfort_violations`, and per-episode `reward_history`).
- Honest state reporting: if no trained checkpoint exists, `status` reports `not_trained` and standalone `RL` mode rejects execution rather than substituting random actions.

## 3. Deterministic Safety Shield

Implemented in `backend/app/safety/shield.py` (`DeterministicSafetyShield`):
- Evaluates every proposed action independently of any ML/RL model.
- Checks sensor validity (`NaN`/`Inf`/physical range), minimum ventilation, thermal comfort bounds, HVAC equipment setpoint & kW limits, and maximum per-interval setpoint step (`max_setpoint_step_c`).
- Decisions: `PERMITTED`, `CORRECTED` (projected into safe range), or `FALLBACK_TO_RBC`.
- Human approvals and manual overrides also pass through `DeterministicSafetyShield` before reaching the simulated HVAC actuator.

## 4. Counterfactual Verification Twin & Performance Formulas

Implemented in `backend/app/services/verification_service.py`:
- Runs two isolated simulations (`Twin A: RBC`, `Twin B: MPC/RL/HYBRID`) with identical `building_id`, `duration_hours`, `seed`, initial indoor temperature, weather, event-aware occupancy, and tariffs.
- **Metrics & Formulas**:
  - `Energy (kWh) = Power (kW) * (interval_minutes / 60)`
  - `Energy Savings (kWh) = RBC_kWh - AI_kWh`
  - `Energy Savings (%) = (Energy Savings / RBC_kWh) * 100` (0.0 if denominator <= 1e-9)
  - `Cost Savings = RBC_Cost - AI_Cost`
  - `Peak Demand Reduction (kW) = RBC_Peak_kW - AI_Peak_kW`
  - `CO2 Emissions (kg) = Energy_kWh * Grid_Emission_Factor`
  - `CO2 Reduction (kg) = RBC_CO2_kg - AI_CO2_kg`
- **IPMVP-Style Disclaimer**: This is a simulation-based counterfactual verification workflow inspired by IPMVP measurement & verification principles; it does **not** claim formal IPMVP certification.

## 5. Simulation Limitations & Public Dataset Formats

- Built-in simulator uses a 1-zone lumped RC thermal equivalent with synthetic zone distribution rather than full multi-zone CFD/EnergyPlus physics unless an external EnergyPlus/Sinergym installation is configured.
- Hotel PMS and Airport flight events are simulated operational schedules (`is_simulated=true`), not live integrations with commercial PMS or airport AODB systems.
- Future dataset import validation is provided via `scripts/import_public_dataset.py` supporting `ashrae_gep3`, `bdg2`, and `tmy3` CSV formats.
