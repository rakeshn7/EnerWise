# Smart Energy Optimization Agent (EnerWise)

An intelligent, hardware-agnostic commercial building energy optimization platform targeting **Airports**, **Hotels**, and large commercial facilities (TCS Tech Day Hackathon — Problem Statement 3).

## Core & Advanced Capabilities

1. **Comfort-Bounded Hybrid MPC + Safe Reinforcement Learning**:
   - Deterministic Rule-Based Controller (`RBC`), constrained SciPy `L-BFGS-B` Model Predictive Control (`MPC`), Stable-Baselines3 Soft Actor-Critic (`SAC`) in a custom Gymnasium environment (`BuildingHVACGymEnv`), and bounded `HYBRID` coordination.
   - Independent **Deterministic Safety Shield** validating thermal comfort, minimum ventilation, HVAC equipment bounds, setpoint step limits, and sensor integrity before any control action (including human manual overrides) reaches the simulated actuator.
2. **Airport Flight-Bank & Hotel PMS Surge Pre-Conditioning**:
   - Editable simulated Airport flight schedules (arrival/departure waves, flight delays, terminal zones) and Hotel PMS events (check-in/checkout waves, conferences, dining/lobby surges).
   - Event-aware occupancy and energy demand forecasting (6h, 12h, 24h) feeding a tariff-aware pre-conditioning planner with timeline visualization and automatic/manual-approval modes.
3. **IPMVP-Style Counterfactual Measurement & Verification Twin**:
   - Independent Dual Simulation Twin (`RBC` vs `MPC`/`RL`/`HYBRID`) under identical building specs, weather, event-aware occupancy, tariffs, initial temperature, and seed.
   - Fair comparison checks, honest negative-savings reporting, 9 comparative metrics, and downloadable **CSV** and **PDF** performance reports.
4. **Human-in-the-Loop Control & External Adapters**:
   - Approval queue with safety-bounded manual override and full audit trail.
   - Open-Meteo weather adapter (with deterministic local fallback), adapter readiness inspection for EnergyPlus / Sinergym / CityLearn, and public dataset CSV validation (`ASHRAE GEP3`, `BDG2`, `TMY3`).

## Project Structure

```
d:\EnerWise\
├── frontend/                  # React + TypeScript + Vite + Tailwind + Recharts UI
├── backend/                   # FastAPI + SQLAlchemy + Alembic + SciPy + LightGBM + SB3
│   ├── app/
│   │   ├── api/               # REST routers (auth, buildings, monitoring, simulation, forecast, optimization, rl, events, preconditioning, safety, verification, approvals, reports, integrations)
│   │   ├── controllers/       # RBC & Hybrid MPC+RL coordinator
│   │   ├── forecasting/       # LightGBM / HistGradientBoosting / Physics demand forecaster
│   │   ├── integrations/      # Open-Meteo, EnergyPlus/Sinergym/CityLearn adapters & CSV validators
│   │   ├── optimization/      # Constrained SciPy MPC optimizer
│   │   ├── rl/                # Gymnasium environment + Stable-Baselines3 SAC training & eval
│   │   ├── safety/            # Independent Deterministic Safety Shield
│   │   ├── simulation/        # BuildingSimulatorInterface & ThermalRCBuildingSimulator
│   │   ├── models/            # 21 SQLAlchemy ORM tables (Prompt 1 + Prompt 2)
│   │   └── services/          # Events, Pre-conditioning, Verification Twin, Approvals, Reports, Analytics
│   ├── alembic/               # Database migrations
│   └── tests/                 # Pytest unit & full-workflow integration tests
├── data/sample/               # Reference Airport and Hotel environment profiles
├── docs/                      # Architecture, RL training, thermal model, and verification docs
├── scripts/                   # seed_data.py, train_rl.py, import_public_dataset.py, verify_live_api.py
├── docker-compose.yml         # Optional TimescaleDB + Redis + Backend + Frontend stack
└── .env.example               # Environment configuration template
```

## How to Run on Windows (PowerShell)

### 1. Backend

```powershell
cd d:\EnerWise\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- **Swagger API Documentation**: `http://localhost:8000/docs`
- **Health Check**: `http://localhost:8000/api/health`

### 2. Frontend

```powershell
cd d:\EnerWise\frontend
npm install
npm run dev
```

- **Web Application**: `http://localhost:5173`

## How to Run on Linux / macOS

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

### Demo Operator Credentials

When `ENABLE_DEMO_SEED=true`, startup automatically seeds a demo facility manager account and both Airport and Hotel environments with 72h telemetry, flight/PMS events, pre-conditioning plans, safety logs, and verification runs:

- **Email**: `facility.manager@enerwise.io`
- **Password**: `EnerWiseDemo2026!`

## Running Automated Tests, RL Training & Builds

```powershell
# Backend tests (37 unit, integration, and security regression tests)
cd d:\EnerWise\backend
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\pip-audit.exe

# Optional CLI SAC RL training for Building 1
.\.venv\Scripts\python.exe ..\scripts\train_rl.py --building-id 1 --timesteps 3000 --seed 42

# Frontend tests, vulnerability audit & production build
cd d:\EnerWise\frontend
npm test
npm audit
npm run build
```

See [docs/architecture.md](docs/architecture.md), [docs/rl_and_simulation.md](docs/rl_and_simulation.md), and [docs/security_and_deployment.md](docs/security_and_deployment.md) for control loop diagrams, RL specifications, counterfactual verification formulas, and security hardening controls.
