from datetime import datetime, timezone

import pytest

from app.database.seed import create_default_zones_and_settings
from app.models.building import Building
from app.services.report_service import generate_performance_report
from app.services.verification_service import (
    compute_savings_metrics,
    run_counterfactual_verification,
    validate_comparison_fairness,
)


def _create_test_building(db_session) -> tuple[Building, object]:
    b = Building(
        name="Verification Test Airport",
        building_type="airport",
        location="Bengaluru",
        capacity=3500,
        num_zones=4,
        floor_area_sqm=40000.0,
        operating_start_hour=0,
        operating_end_hour=23,
        comfort_temp_min_c=21.0,
        comfort_temp_max_c=24.5,
        min_ventilation_pct=35.0,
        hvac_capacity_kw=850.0,
        base_load_kw=200.0,
    )
    db_session.add(b)
    db_session.flush()
    settings = create_default_zones_and_settings(db_session, b)
    db_session.commit()
    return b, settings


def test_savings_metrics_handles_zero_and_negative_savings_honestly():
    # Zero denominator handled safely
    zero_res = compute_savings_metrics(
        rbc_energy_kwh=0.0,
        ai_energy_kwh=10.0,
        rbc_cost=0.0,
        ai_cost=2.0,
        rbc_peak_kw=0.0,
        ai_peak_kw=10.0,
        rbc_co2_kg=0.0,
        ai_co2_kg=4.2,
    )
    assert zero_res["energy_savings_pct"] == 0.0
    assert zero_res["energy_savings_kwh"] < 0

    # Negative savings preserved honestly without hiding
    neg_res = compute_savings_metrics(
        rbc_energy_kwh=1000.0,
        ai_energy_kwh=1100.0,
        rbc_cost=160.0,
        ai_cost=176.0,
        rbc_peak_kw=200.0,
        ai_peak_kw=215.0,
        rbc_co2_kg=420.0,
        ai_co2_kg=462.0,
    )
    assert neg_res["energy_savings_kwh"] == pytest.approx(-100.0)
    assert neg_res["energy_savings_pct"] == pytest.approx(-10.0)
    assert neg_res["cost_savings"] == pytest.approx(-16.0)
    assert neg_res["peak_demand_reduction_kw"] == pytest.approx(-15.0)
    assert neg_res["co2_reduction_kg"] == pytest.approx(-42.0)


def test_fair_comparison_rejects_incomparable_runs():
    comparable, note = validate_comparison_fairness(
        baseline_building_id=1,
        reporting_building_id=2,
        baseline_duration_hours=24,
        reporting_duration_hours=24,
        baseline_initial_temp_c=22.5,
        reporting_initial_temp_c=22.5,
        baseline_seed=42,
        reporting_seed=42,
    )
    assert comparable is False
    assert "building" in note.lower()

    comp_dur, note_dur = validate_comparison_fairness(
        baseline_building_id=1,
        reporting_building_id=1,
        baseline_duration_hours=12,
        reporting_duration_hours=24,
        baseline_initial_temp_c=22.5,
        reporting_initial_temp_c=22.5,
        baseline_seed=42,
        reporting_seed=42,
    )
    assert comp_dur is False
    assert "duration" in note_dur.lower()


def test_counterfactual_twin_and_csv_pdf_report_generation(db_session):
    b, settings = _create_test_building(db_session)
    v_run = run_counterfactual_verification(
        db_session,
        b,
        settings,
        reporting_controller="HYBRID",
        duration_hours=12,
        seed=42,
        start_time=datetime(2026, 6, 15, 6, 0, tzinfo=timezone.utc),
    )

    assert v_run.comparable is True
    assert v_run.rbc_energy_kwh > 0
    assert v_run.ai_energy_kwh > 0
    assert "not formal ipmvp" in v_run.methodology_notes.lower() or "inspired" in v_run.methodology_notes.lower()

    report, pdf_bytes = generate_performance_report(
        db_session,
        b,
        settings,
        created_by_email="tester@enerwise.io",
        verification_run_id=v_run.id,
    )
    assert report.id is not None
    assert "Energy Savings" in report.csv_content or "Baseline" in report.csv_content
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF-")
