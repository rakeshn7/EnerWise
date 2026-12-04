import json
from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import expensive_op_limiter
from app.database.session import get_db
from app.models.advanced import PerformanceReport
from app.models.user import User
from app.schemas.advanced import PerformanceReportResponse, ReportGenerateRequest
from app.services.report_service import generate_performance_report, render_pdf_report

router = APIRouter(prefix="/reports", tags=["Performance Reports"])


def _to_response(r: PerformanceReport) -> PerformanceReportResponse:
    return PerformanceReportResponse(
        id=r.id,
        building_id=r.building_id,
        title=r.title,
        controller_filter=r.controller_filter,
        verification_run_id=r.verification_run_id,
        start_date=r.start_date,
        end_date=r.end_date,
        summary=json.loads(r.summary_json or "{}"),
        created_by_email=r.created_by_email,
        created_at=r.created_at,
    )


@router.get(
    "/{building_id}",
    response_model=List[PerformanceReportResponse],
    summary="List or auto-initialize downloadable performance reports for a building",
)
def list_reports(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_building_settings_or_create(db, building)
    rows = list(
        db.scalars(
            select(PerformanceReport)
            .where(PerformanceReport.building_id == building.id)
            .order_by(desc(PerformanceReport.created_at), desc(PerformanceReport.id))
            .limit(25)
        ).all()
    )
    if not rows:
        report, _ = generate_performance_report(
            db, building, settings, created_by_email=current_user.email
        )
        rows = [report]
    return [_to_response(r) for r in rows]


@router.post(
    "/{building_id}",
    response_model=PerformanceReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a new downloadable CSV/PDF performance report",
)
def create_report(
    building_id: int,
    payload: ReportGenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=True, request=request
    )
    if not expensive_op_limiter.allow(f"report:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Report generation rate limit exceeded.",
        )
    settings = get_building_settings_or_create(db, building)
    report, _ = generate_performance_report(
        db,
        building,
        settings,
        created_by_email=current_user.email,
        controller_filter=payload.controller_filter,
        start_date=payload.start_date,
        end_date=payload.end_date,
        verification_run_id=payload.verification_run_id,
    )
    return _to_response(report)


@router.get(
    "/{report_id}/download",
    summary="Download a performance report in CSV or PDF format",
)
def download_report(
    report_id: int,
    request: Request,
    format: Literal["csv", "pdf"] = Query(default="csv"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.get(PerformanceReport, report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report {report_id} not found.",
        )
    authorize_building_access(
        db, report.building_id, current_user, require_write=False, request=request
    )

    if format == "pdf":
        summary = json.loads(report.summary_json or "{}")
        pdf_bytes = render_pdf_report(summary)
        if pdf_bytes is None:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="PDF generation dependency (reportlab) is not installed.",
            )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="enerwise_report_{report.id}.pdf"'
            },
        )

    return Response(
        content=report.csv_content,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="enerwise_report_{report.id}.csv"'
        },
    )
