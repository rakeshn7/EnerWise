"""CLI script to train and evaluate a Soft Actor-Critic (SAC) policy for a building."""
import argparse
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.api.deps import get_building_settings_or_create  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.building import Building  # noqa: E402
from app.rl.trainer import train_rl_policy  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Train SAC RL policy for a building.")
    parser.add_argument("--building-id", type=int, default=1)
    parser.add_argument("--timesteps", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    with SessionLocal() as db:
        building = db.get(Building, args.building_id)
        if building is None:
            raise SystemExit(f"Building {args.building_id} not found.")
        settings = get_building_settings_or_create(db, building)
        res = train_rl_policy(
            building, settings, total_timesteps=args.timesteps, seed=args.seed
        )
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
