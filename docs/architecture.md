# System Architecture — Smart Energy Optimization Agent

## 1. End-to-End Prompt 2 Workflow

```
INPUT DATA (Sensors, Outdoor Weather / Open-Meteo Fallback, Tariffs, Building Config)
    │
    ▼
OCCUPANCY & ENERGY DEMAND FORECASTING (LightGBM / HistGradientBoosting / Physics Fallback)
    │
    ▼
EVENT-AWARE DEMAND PREDICTION (Airport Flight Bank + Simulated Hotel PMS Schedules)
    │
    ▼
SURGE PRE-CONDITIONING PLANNER (Tariff-Aware Zone Cooling Recommendations)
    │
    ▼
HYBRID CONTROL ENGINE
  ├── Conventional Rule-Based Controller (RBC)
  ├── Constrained Model Predictive Control (SciPy L-BFGS-B Rolling Horizon)
  ├── Soft Actor-Critic (SAC) Reinforcement Learning Policy (when trained)
  └── Hybrid MPC + RL Coordinator (bounded adaptive residual around MPC)
    │
    ▼
DETERMINISTIC SAFETY SHIELD (Independent of RL/ML)
  ├── Validates thermal comfort [T_min, T_max], min ventilation, equipment bounds, max step ΔT, sensor integrity
  └── Permits, Projects/Clamps, or Rejects -> Deterministic RBC Fallback
    │
    ▼
HUMAN-IN-THE-LOOP APPROVAL (Optional Approval / Safety-Bounded Override)
    │
    ▼
BUILDING SIMULATION & COUNTERFACTUAL VERIFICATION TWIN (Twin A: RBC vs Twin B: AI)
    │
    ▼
ANALYTICS DASHBOARD & DOWNLOADABLE CSV/PDF PERFORMANCE REPORTS
```

## 2. Building Thermal Dynamics Model (RC Equivalent)

Implemented in `backend/app/simulation/engine.py` (`simulate_thermal_step`):
- Envelope conductive/solar gain: `Q_env = (T_outdoor - T_indoor) / thermal_resistance`
- Internal occupancy heat gain: `Q_occ = 2.1 * (occupancy / capacity) + operating_bias`
- Ventilation fan power: `P_vent = 0.06 * hvac_capacity_kw * (ventilation_pct / 100)`
- Chiller/heating electrical power scaled by `hvac_cop` and building `thermal_capacitance`.
- Shared identically by `ThermalRCBuildingSimulator`, `ModelPredictiveController`, `BuildingHVACGymEnv`, and `verification_service` so planning, RL training, and counterfactual verification evaluate consistent physics.

## 3. External & Future Adapter Architecture

`BuildingSimulatorInterface` (`backend/app/simulation/interface.py`) cleanly decouples simulation from the API and optimization stack. Adapter inspection (`GET /api/integrations/status`) reports real installation availability for Open-Meteo, Stable-Baselines3/Gymnasium, EnergyPlus, Sinergym, and CityLearn, while keeping local simulation operational with zero external dependencies.
