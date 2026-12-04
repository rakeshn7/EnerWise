"""CLI helper to validate and preview public building energy & weather datasets (ASHRAE GEP3, BDG2, TMY3)."""
import argparse
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.integrations.dataset_importer import (  # noqa: E402
    SUPPORTED_DATASET_SCHEMAS,
    validate_and_preview_public_dataset,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate and preview ASHRAE/BDG2/TMY3 CSV files.")
    parser.add_argument("--format", choices=list(SUPPORTED_DATASET_SCHEMAS.keys()), required=True)
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()

    result = validate_and_preview_public_dataset(args.file, args.format)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
