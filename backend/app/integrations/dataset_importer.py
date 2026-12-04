import io
from pathlib import Path
from typing import Dict, List
import pandas as pd


SUPPORTED_DATASET_SCHEMAS: Dict[str, Dict[str, object]] = {
    "ashrae_gep3": {
        "name": "ASHRAE Great Energy Predictor III",
        "required_columns": ["building_id", "meter", "timestamp", "meter_reading"],
        "notes": "Hourly commercial building meter readings (meter=0 electricity in kWh).",
    },
    "bdg2": {
        "name": "Building Data Genome Project 2 (BDG2)",
        "required_columns": ["timestamp"],
        "notes": "Wide-format meter matrix (electricity_cleaned.csv) + metadata.csv.",
    },
    "tmy3": {
        "name": "TMY3 Typical Meteorological Year Weather",
        "required_columns": ["Date (MM/DD/YYYY)", "Time (HH:MM)", "Dry-bulb (C)", "RHum (%)"],
        "notes": "Standard NREL TMY3 hourly weather CSV format.",
    },
}


def validate_and_preview_public_dataset(
    csv_path: Path, dataset_format: str, max_rows: int = 24
) -> Dict[str, object]:
    if dataset_format not in SUPPORTED_DATASET_SCHEMAS:
        raise ValueError(
            f"Unsupported dataset format '{dataset_format}'. Supported: {list(SUPPORTED_DATASET_SCHEMAS)}"
        )
    if not csv_path.exists():
        raise FileNotFoundError(f"Dataset file not found: {csv_path}")

    df = pd.read_csv(csv_path, nrows=max_rows)
    schema = SUPPORTED_DATASET_SCHEMAS[dataset_format]
    missing = [col for col in schema["required_columns"] if col not in df.columns]  # type: ignore[attr-defined]
    if missing:
        raise ValueError(
            f"CSV missing required {schema['name']} columns: {missing}"
        )

    return {
        "format": dataset_format,
        "dataset_name": schema["name"],
        "preview_rows": len(df),
        "columns": list(df.columns),
        "sample": df.head(5).to_dict(orient="records"),
    }


def validate_uploaded_csv_bytes(
    raw_bytes: bytes, dataset_format: str, max_rows: int = 24
) -> Dict[str, object]:
    if dataset_format not in SUPPORTED_DATASET_SCHEMAS:
        raise ValueError(
            f"Unsupported dataset format '{dataset_format}'. Supported: {list(SUPPORTED_DATASET_SCHEMAS)}"
        )
    if not raw_bytes:
        raise ValueError("Uploaded CSV file is empty.")

    try:
        df = pd.read_csv(io.BytesIO(raw_bytes), nrows=max_rows)
    except Exception as exc:
        raise ValueError(f"Invalid CSV syntax or encoding: {exc}") from exc

    schema = SUPPORTED_DATASET_SCHEMAS[dataset_format]
    missing = [col for col in schema["required_columns"] if col not in df.columns]  # type: ignore[attr-defined]
    if missing:
        raise ValueError(
            f"CSV missing required {schema['name']} columns: {missing}"
        )

    return {
        "format": dataset_format,
        "dataset_name": schema["name"],
        "preview_rows": len(df),
        "columns": list(df.columns),
        "sample": df.head(5).to_dict(orient="records"),
    }
