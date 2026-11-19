from collections import Counter
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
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
from app.services.detector import analyze_road_image, detect_defects_from_image
from app.services.planning import compare_budgets, optimize, require_repair, sensitivity
from app.services.priority import ranked
from app.services.reports import change_status, create_report
from app.services.validation import parse_bbox

router = APIRouter()
DB = Annotated[Session, Depends(get_session)]


@router.post("/reports", status_code=201, response_model=ReportCreated)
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


@router.get("/defects/{defect_id}", response_model=DefectDetail)
def get_defect(defect_id: int, db: DB) -> dict:
    defect = next((d for d in ranked(db) if d["id"] == defect_id), None)
    if defect is None:
        raise HTTPException(404, "Дефект не найден")
    return {**defect, "status_history": history(db, defect_id)}


@router.patch("/defects/{defect_id}/status", response_model=DefectDetail)
def patch_status(defect_id: int, data: StatusInput, db: DB) -> dict:
    change_status(db, defect_id, data.status.value)
    db.commit()
    return get_defect(defect_id, db)


@router.get("/settings/weights", response_model=Weights)
def get_weights(db: DB) -> dict[str, float]:
    return weights(db)


@router.put("/settings/weights", response_model=Weights)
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
        "synthetic_data_present": bool(
            db.scalar(select(Report.id).where(Report.description.like("[SYNTHETIC]%")).limit(1))
        ),
    }


@router.post("/detect", status_code=201)
async def detect_and_report(
    db: DB,
    file: UploadFile = File(...),
    lat: float = Form(...),
    lon: float = Form(...),
    road_class: RoadClass = Form(RoadClass.local),
):
    """
    Принимает фото, прогоняет через ИИ и сразу регистрирует найденные ямы в БД
    """
    image_bytes = await file.read()
    detected_items = detect_defects_from_image(image_bytes)

    created_reports = []
    for item in detected_items:
        report_data = ReportInput(
            lat=lat,
            lon=lon,
            defect_type=item["defect_type"],
            severity=item["severity"],
            road_class=road_class,
            description=f"Auto-detected by AI (confidence: {item['confidence']:.2f})",
        )
        report = create_report(db, report_data)
        created_reports.append({"id": report.id, "defect_id": report.defect_id})

    db.commit()

    return {
        "status": "success",
        "detected_count": len(detected_items),
        "reports": created_reports,
    }


@router.post("/detect/preview")
async def detect_preview(
    file: UploadFile = File(...),
):
    """
    Только детекция дефектов на фото через ИИ без сохранения в базу данных.
    """
    image_bytes = await file.read()
    analysis = analyze_road_image(image_bytes)
    detected_items = analysis["defects"]
    return {
        "status": "success",
        "detected_count": len(detected_items),
        "defects": detected_items,
        "annotated_image": analysis["annotated_image"],
    }

