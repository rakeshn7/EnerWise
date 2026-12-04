"""Standalone CLI script to initialize and seed the Smart Energy Optimization Agent database."""
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.main import initialize_database  # noqa: E402


def main() -> None:
    initialize_database()
    print("Database initialized and seeded successfully.")


if __name__ == "__main__":
    main()
