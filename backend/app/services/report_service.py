import csv
import importlib.util
import io
import json
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc, utc_now
from app.models.advanced import PerformanceReport, SafetyValidationLog, VerificationRun
from app.models.building import Building, BuildingSettings
from app.models.energy import EnergyConsumptionRecord
from app.services.calculations import compute_peak_demand_kw

REPORTLAB_AVAILABLE = importlib.util.find_spec("reportlab") is not None


def render_pdf_report(summary: Dict[str, Any]) -> Optional[bytes]:
    if not REPORTLAB_AVAILABLE:
        return None
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    width, height = letter
    y = height - 50

    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, "Smart Energy Optimization Agent — Performance Report")
    y -= 20
    c.setFont("Helvetica", 9)
    c.drawString(50, y, f"Building: {summary['building_name']} ({summary['building_type']}) · {summary['location']}")
    y -= 14
    c.drawString(50, y, f"Window: {summary['start_date']} to {summary['end_date']} · Controller Filter: {summary['controller_filter']}")
    y -= 22

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "Energy, Cost & Emissions Summary")
    y -= 16
    c.setFont("Helvetica", 10)
    lines = [
        f"Baseline RBC Consumption: {summary['baseline_energy_kwh']} kWh | Cost: ${summary['baseline_cost']}",
        f"AI / Active Consumption: {summary['ai_energy_kwh']} kWh | Cost: ${summary['ai_cost']}",
        f"Energy Savings: {summary['energy_savings_kwh']} kWh ({summary['energy_savings_pct']}%) | Cost Savings: ${summary['cost_savings']}",
        f"Peak Demand (Active vs RBC): {summary['ai_peak_kw']} kW vs {summary['baseline_peak_kw']} kW",
        f"Estimated CO2 Emissions (Active vs RBC): {summary['ai_co2_kg']} kg vs {summary['baseline_co2_kg']} kg",
        f"Safety Shield Actions — Permitted: {summary['safety_permitted']} | Corrected: {summary['safety_corrected']} | Fallback/Rejected: {summary['safety_fallback']}",
    ]
    for line in lines:
        c.drawString(55, y, line)
        y -= 15

    y -= 10
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "Verification & Methodology Note")
    y -= 15
    c.setFont("Helvetica", 8.5)
    note = summary.get("methodology_note", "")
    # Wrap long lines cleanly
    for chunk_start in range(0, len(note), 95):
        c.drawString(50, y, note[chunk_start : chunk_start + 95])
        y -= 12

    c.showPage()
    c.save()
    return buf.getvalue()


def generate_performance_report(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    created_by_email: str,
    controller_filter: str = "ALL",
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    verification_run_id: Optional[int] = None,
) -> Tuple[PerformanceReport, Optional[bytes]]:
    end_dt = ensure_utc(end_date) if end_date else utc_now()
    start_dt = ensure_utc(start_date) if start_date else end_dt - timedelta(days=3)

    ver_run: Optional[VerificationRun] = None
    if verification_run_id is not None:
        ver_run = db.get(VerificationRun, verification_run_id)
    if ver_run is None:
        ver_run = db.scalar(
            select(VerificationRun)
            .where(VerificationRun.building_id == building.id)
            .order_by(desc(VerificationRun.created_at))
            .limit(1)
        )

    stmt = select(EnergyConsumptionRecord).where(
        EnergyConsumptionRecord.building_id == building.id,
        EnergyConsumptionRecord.recorded_at >= start_dt,
        EnergyConsumptionRecord.recorded_at <= end_dt,
    )
    if controller_filter.upper() in {"RBC", "MPC", "RL", "HYBRID"}:
        stmt = stmt.where(EnergyConsumptionRecord.controller_mode == controller_filter.upper())
    energy_rows = list(db.scalars(stmt.order_by(EnergyConsumptionRecord.recorded_at)).all())

    safety_logs = list(
        db.scalars(
            select(SafetyValidationLog).where(SafetyValidationLog.building_id == building.id)
        ).all()
    )
    safety_permitted = sum(1 for s in safety_logs if s.decision == "PERMITTED")
    safety_corrected = sum(1 for s in safety_logs if s.decision == "CORRECTED")
    safety_fallback = sum(
        1 for s in safety_logs if s.decision in {"REJECTED", "FALLBACK_TO_RBC"}
    )

    if ver_run is not None:
        ai_kwh = ver_run.ai_energy_kwh
        rbc_kwh = ver_run.rbc_energy_kwh
        ai_cost = ver_run.ai_cost
        rbc_cost = ver_run.rbc_cost
        ai_peak = ver_run.ai_peak_kw
        rbc_peak = ver_run.rbc_peak_kw
        ai_co2 = ver_run.ai_co2_kg
        rbc_co2 = ver_run.rbc_co2_kg
        savings_kwh = ver_run.energy_savings_kwh
        savings_pct = ver_run.energy_savings_pct
        cost_savings = ver_run.cost_savings
        methodology = ver_run.methodology_notes
    else:
        ai_kwh = round(sum(r.energy_kwh for r in energy_rows), 2)
        rbc_kwh = round(sum(r.baseline_rbc_energy_kwh for r in energy_rows), 2)
        ai_cost = round(sum(r.energy_cost for r in energy_rows), 2)
        rbc_cost = round(sum(r.baseline_rbc_cost for r in energy_rows), 2)
        ai_peak = compute_peak_demand_kw([r.power_kw for r in energy_rows])
        rbc_peak = compute_peak_demand_kw([r.baseline_rbc_energy_kwh for r in energy_rows])
        ai_co2 = round(sum(r.co2_emissions_kg for r in energy_rows), 2)
        rbc_co2 = round(sum(r.baseline_rbc_co2_kg for r in energy_rows), 2)
        savings_kwh = round(rbc_kwh - ai_kwh, 2)
        savings_pct = round((savings_kwh / rbc_kwh) * 100.0, 2) if rbc_kwh > 0 else 0.0
        cost_savings = round(rbc_cost - ai_cost, 2)
        methodology = (
            "Simulation-based performance report comparing stored building energy consumption "
            "against counterfactual Rule-Based Control (RBC) baseline. Results are simulation-based."
        )

    summary = {
        "building_name": building.name,
        "building_type": building.building_type,
        "location": building.location,
        "controller_filter": controller_filter,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "baseline_energy_kwh": rbc_kwh,
        "ai_energy_kwh": ai_kwh,
        "energy_savings_kwh": savings_kwh,
        "energy_savings_pct": savings_pct,
        "baseline_cost": rbc_cost,
        "ai_cost": ai_cost,
        "cost_savings": cost_savings,
        "baseline_peak_kw": rbc_peak,
        "ai_peak_kw": ai_peak,
        "baseline_co2_kg": rbc_co2,
        "ai_co2_kg": ai_co2,
        "safety_permitted": safety_permitted,
        "safety_corrected": safety_corrected,
        "safety_fallback": safety_fallback,
        "comfort_range_c": f"{settings.temp_min_c}-{settings.temp_max_c}",
        "ventilation_min_pct": settings.ventilation_min_pct,
        "methodology_note": methodology,
        "is_simulated": True,
    }

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(["Section", "Metric", "Value", "Unit / Notes"])
    writer.writerow(["Building", "Name", building.name, building.building_type])
    writer.writerow(["Building", "Location", building.location, ""])
    writer.writerow(["Conditions", "Comfort Range", summary["comfort_range_c"], "deg C"])
    writer.writerow(["Conditions", "Minimum Ventilation", settings.ventilation_min_pct, "%"])
    writer.writerow(["Baseline (RBC)", "Energy Consumption", rbc_kwh, "kWh"])
    writer.writerow(["Baseline (RBC)", "Operating Cost", rbc_cost, "USD"])
    writer.writerow(["Baseline (RBC)", "Peak Demand", rbc_peak, "kW"])
    writer.writerow(["Baseline (RBC)", "Estimated CO2", rbc_co2, "kg CO2e"])
    writer.writerow(["AI / Active", "Energy Consumption", ai_kwh, "kWh"])
    writer.writerow(["AI / Active", "Operating Cost", ai_cost, "USD"])
    writer.writerow(["AI / Active", "Peak Demand", ai_peak, "kW"])
    writer.writerow(["AI / Active", "Estimated CO2", ai_co2, "kg CO2e"])
    writer.writerow(["Savings", "Energy Savings", savings_kwh, f"kWh ({savings_pct}%)"])
    writer.writerow(["Savings", "Cost Savings", cost_savings, "USD"])
    writer.writerow(["Safety Shield", "Permitted / Corrected / Fallback", f"{safety_permitted}/{safety_corrected}/{safety_fallback}", "actions"])
    writer.writerow(["Methodology", "Note", methodology, "Simulation-based"])

    report = PerformanceReport(
        building_id=building.id,
        title=f"{building.name} — Energy Verification Report ({end_dt.strftime('%Y-%m-%d')})",
        controller_filter=controller_filter,
        verification_run_id=ver_run.id if ver_run else None,
        start_date=start_dt,
        end_date=end_dt,
        summary_json=json.dumps(summary),
        csv_content=csv_buf.getvalue(),
        created_by_email=created_by_email,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    pdf_bytes = render_pdf_report(summary)
    return report, pdf_bytes
