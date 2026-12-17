from collections import Counter
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_session
from app.models import AppSetting, Report
from app.repositories.defects import history, weights
from app.schemas import (
    CompareInput,
    DefectDetail,
    DefectOutput,
    DefectType,
    PlanComparison,
    PlanInput,
    PlanOutput,
    ReportCreated,
    ReportInput,
    RequiredRepairInput,
    RequiredRepairOutput,
    RoadClass,
    SensitivityInput,
    SensitivityOutput,
    Status,
    StatusInput,
    Weights,
)
from app.security import rate_limit, require_admin
from app.services.analytics import summarize
from app.services.detector import DetectorError, analyze_road_image, validate_image
from app.services.export import defects_csv
from app.services.planning import compare_budgets, optimize, require_repair, sensitivity
from app.services.priority import ranked
from app.services.reports import change_status, create_report
from app.services.validation import parse_bbox

router = APIRouter()
DB = Annotated[Session, Depends(get_session)]
Admin = Depends(require_admin)
ReportLimit = Depends(rate_limit("reports", lambda: settings.report_limit_per_hour))
DetectLimit = Depends(rate_limit("detect", lambda: settings.detect_limit_per_hour))


@router.post("/reports", status_code=201, response_model=ReportCreated, dependencies=[ReportLimit])
def post_report(data: ReportInput, db: DB) -> dict:
    report = create_report(db, data)
    db.commit()
    return {"id": report.id, "defect_id": report.defect_id}


@router.get("/defects", response_model=list[DefectOutput])
def get_defects(
    db: DB,
    status: Status | None = None,
    defect_type: DefectType | None = None,
    bbox: str | None = None,
) -> list[dict]:
    return ranked(
        db,
        status.value if status else None,
        defect_type.value if defect_type else None,
        parse_bbox(bbox),
    )


@router.get("/defects/export.csv", response_class=Response)
def export_defects(
    db: DB,
    status: Status | None = None,
    defect_type: DefectType | None = None,
) -> Response:
    items = ranked(db, status.value if status else None, defect_type.value if defect_type else None)
    return Response(
        defects_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="road-priority-defects.csv"'},
    )


@router.get("/defects/{defect_id}", response_model=DefectDetail)
def get_defect(defect_id: int, db: DB) -> dict:
    defect = next((d for d in ranked(db) if d["id"] == defect_id), None)
    if defect is None:
        raise HTTPException(404, "Дефект не найден")
    return {**defect, "status_history": history(db, defect_id)}


@router.patch("/defects/{defect_id}/status", response_model=DefectDetail, dependencies=[Admin])
def patch_status(defect_id: int, data: StatusInput, db: DB) -> dict:
    change_status(db, defect_id, data.status.value)
    db.commit()
    return get_defect(defect_id, db)


@router.get("/settings/weights", response_model=Weights)
def get_weights(db: DB) -> dict[str, float]:
    return weights(db)


@router.put("/settings/weights", response_model=Weights, dependencies=[Admin])
def put_weights(data: Weights, db: DB) -> dict[str, float]:
    setting = db.get(AppSetting, "weights", with_for_update=True)
    setting.value = data.model_dump()
    db.commit()
    return setting.value


@router.post("/plan", response_model=PlanOutput)
def plan(data: PlanInput, db: DB) -> dict:
    return optimize(
        ranked(db, factors=data.weights.model_dump() if data.weights else None), data.budget
    )


@router.post("/plan/sensitivity", response_model=SensitivityOutput)
def plan_sensitivity(data: SensitivityInput, db: DB) -> dict:
    factors = data.weights.model_dump() if data.weights else weights(db)
    now = datetime.now(UTC)
    return sensitivity(
        ranked(db, now=now, factors=factors), data.budget, factors, data.factor.value
    )


@router.post("/plan/compare", response_model=PlanComparison)
def plan_compare(data: CompareInput, db: DB) -> dict:
    items = ranked(db, factors=data.weights.model_dump() if data.weights else None)
    return compare_budgets(items, data.budget, data.comparison_budget)


@router.post("/plan/required", response_model=RequiredRepairOutput)
def plan_required(data: RequiredRepairInput, db: DB) -> dict:
    items = ranked(db, factors=data.weights.model_dump() if data.weights else None)
    return require_repair(items, data.budget, data.required_defect_id)


@router.get("/stats")
def stats(db: DB) -> dict:
    items = ranked(db)
    return {
        "reports_count": db.scalar(select(func.count()).select_from(Report)),
        "defects_count": len(items),
        "by_type": dict(Counter(d["defect_type"] for d in items)),
        "by_status": dict(Counter(d["status"] for d in items)),
        "top_10": [d for d in items if d["status"] in {"new", "confirmed"}][:10],
        "map": {"lat": settings.map_lat, "lon": settings.map_lon, "bbox": settings.demo_bbox},
        "admin_required": bool(settings.admin_token),
        "synthetic_data_present": bool(
            db.scalar(select(Report.id).where(Report.description.like("[SYNTHETIC]%")).limit(1))
        ),
    }


@router.get("/analytics")
def analytics(db: DB) -> dict:
    dates = [created.date() for created in db.scalars(select(Report.created_at))]
    return summarize(ranked(db), dates, today=datetime.now(UTC).date())


Upload = Annotated[UploadFile, File(description="Фото дороги: JPG, PNG или WebP до 10 МБ")]


async def _analyze(file: UploadFile) -> dict:
    image_bytes = await file.read()
    validate_image(file.content_type, image_bytes)
    try:
        return analyze_road_image(image_bytes)
    except DetectorError as error:
        raise HTTPException(502, str(error)) from error


@router.post("/detect", status_code=201, dependencies=[DetectLimit, ReportLimit])
async def detect_and_report(
    db: DB,
    file: Upload,
    lat: Annotated[float, Form(ge=-90, le=90)],
    lon: Annotated[float, Form(ge=-180, le=180)],
    road_class: Annotated[RoadClass, Form()] = RoadClass.local,
) -> dict:
    """Распознаёт дефекты на фото и сразу регистрирует их как сообщения."""
    detected = (await _analyze(file))["defects"]
    created = []
    for item in detected:
        report = create_report(
            db,
            ReportInput(
                lat=lat,
                lon=lon,
                defect_type=item["defect_type"],
                severity=item["severity"],
                road_class=road_class,
                description=f"Auto-detected by AI (confidence: {item['confidence']:.2f})",
            ),
        )
        created.append({"id": report.id, "defect_id": report.defect_id})
    db.commit()
    return {"status": "success", "detected_count": len(detected), "reports": created}


@router.post("/detect/preview", dependencies=[DetectLimit])
async def detect_preview(file: Upload) -> dict:
    """Только распознавание, без записи в базу."""
    analysis = await _analyze(file)
    return {
        "status": "success",
        "detected_count": len(analysis["defects"]),
        "defects": analysis["defects"],
        "annotated_image": analysis["annotated_image"],
    }
