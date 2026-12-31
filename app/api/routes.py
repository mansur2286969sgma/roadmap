from collections import Counter
from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_session
from app.models import AppSetting, Defect, Photo, Report
from app.repositories.defects import history, rates, table_cost, weights
from app.schemas import (
    AreaSource,
    CompareInput,
    CostEstimate,
    DefectDetail,
    DefectOutput,
    DefectType,
    PhotoOutput,
    PhotoVisibility,
    PlanComparison,
    PlanInput,
    PlanOutput,
    Rates,
    ReportCreated,
    ReportInput,
    RequiredRepairInput,
    RequiredRepairOutput,
    RoadClass,
    SensitivityInput,
    SensitivityOutput,
    Status,
    StatusInput,
    TrackOutput,
    Weights,
)
from app.security import ai_day_limit, is_admin, rate_limit, require_admin
from app.services import photos
from app.services.analytics import summarize
from app.services.assessor import AssessorError
from app.services.condition import road_condition
from app.services.costs import estimate
from app.services.detector import DetectorError, analyze_road_image, validate_image
from app.services.export import defects_csv
from app.services.planning import compare_budgets, optimize, require_repair, sensitivity
from app.services.priority import ranked
from app.services.repair_check import check_repair
from app.services.reports import change_status, create_report, delete_defect
from app.services.validation import ensure_in_city, parse_bbox

router = APIRouter()
DB = Annotated[Session, Depends(get_session)]
Admin = Depends(require_admin)
ReportLimit = Depends(rate_limit("reports", lambda: settings.report_limit_per_hour))
DetectLimit = Depends(rate_limit("detect", lambda: settings.detect_limit_per_hour))
AiDayLimit = Depends(ai_day_limit)


@router.post("/reports", status_code=201, response_model=ReportCreated, dependencies=[ReportLimit])
def post_report(data: ReportInput, db: DB) -> dict:
    ensure_in_city(data.lat, data.lon)
    report = create_report(db, data)
    db.commit()
    return {"id": report.id, "defect_id": report.defect_id, "tracking_token": report.tracking_token}


@router.post(
    "/reports/{report_id}/photo",
    status_code=201,
    response_model=PhotoOutput,
    dependencies=[ReportLimit],
)
def post_report_photo(
    report_id: int,
    db: DB,
    file: Annotated[UploadFile, File(description="Фото дефекта: JPG, PNG или WebP до 10 МБ")],
    token: Annotated[str, Form(description="tracking_token из ответа POST /reports")],
) -> dict:
    """Прикрепляет одно фото к своему сообщению; метаданные фото удаляются."""
    report = db.get(Report, report_id)
    if (
        report is None
        or not report.tracking_token
        or not compare_digest(token, report.tracking_token)
    ):
        raise HTTPException(404, "Сообщение не найдено")
    if db.scalar(select(Photo.id).where(Photo.report_id == report_id)) is not None:
        raise HTTPException(409, "К этому сообщению уже приложено фото")
    photo = photos.store_photo(db, report.defect_id, file.file.read(), "report", report_id)
    db.commit()
    return photos.serialize(photo)


@router.get("/photos/{key}.jpg", include_in_schema=False)
def get_photo(key: str, db: DB) -> FileResponse:
    return _photo_response(key, db, thumb=False)


@router.get("/photos/{key}/thumb.jpg", include_in_schema=False)
def get_photo_thumb(key: str, db: DB) -> FileResponse:
    return _photo_response(key, db, thumb=True)


def _photo_response(key: str, db: DB, thumb: bool) -> FileResponse:
    path = photos.photo_file(key, thumb)
    hidden = db.scalar(select(Photo.hidden).where(Photo.file_key == key))
    if hidden is None or hidden or not path.exists():
        raise HTTPException(404, "Фото не найдено")
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"}
    )


@router.patch("/photos/{photo_id}", response_model=PhotoOutput, dependencies=[Admin])
def patch_photo(photo_id: int, data: PhotoVisibility, db: DB) -> dict:
    photo = db.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(404, "Фото не найдено")
    photo.hidden = data.hidden
    db.commit()
    return photos.serialize(photo)


@router.post(
    "/defects/{defect_id}/photos",
    status_code=201,
    response_model=PhotoOutput,
    dependencies=[Admin],
)
def post_after_photo(
    defect_id: int,
    db: DB,
    file: Annotated[UploadFile, File(description="Фото после ремонта")],
    caption: Annotated[str | None, Form(max_length=500)] = None,
) -> dict:
    """Фото «после ремонта» от администратора."""
    photos.ensure_defect(db, defect_id)
    photo = photos.store_photo(db, defect_id, file.file.read(), "after", caption=caption)
    db.commit()
    return photos.serialize(photo)


@router.post(
    "/photos/{photo_id}/check", response_model=PhotoOutput, dependencies=[Admin, AiDayLimit]
)
def post_repair_check(photo_id: int, db: DB) -> dict:
    """ИИ сравнивает фото «после ремонта» с последним фото жителей. Статус не меняется."""
    after = db.get(Photo, photo_id)
    if after is None or after.kind != "after":
        raise HTTPException(404, "Фото после ремонта не найдено")
    before = photos.photo_before(db, after.defect_id)
    if before is None:
        raise HTTPException(409, "Сравнить не с чем: нет фото до ремонта")
    pair = [photos.photo_file(photo.file_key, thumb=False) for photo in (before, after)]
    if not all(path.exists() for path in pair):
        raise HTTPException(404, "Файл фото не найден")
    defect_type = db.get(Defect, after.defect_id).defect_type
    try:
        result = check_repair(*(path.read_bytes() for path in pair), defect_type)
    except AssessorError as error:
        raise HTTPException(502, f"ИИ не сравнил фото: {error}") from error
    after.verdict, after.verdict_note = result.verdict.value, result.note or None
    db.commit()
    return photos.serialize(after)


@router.get("/track/{token}", response_model=TrackOutput)
def track(token: str, db: DB) -> dict:
    """Статус дефекта по личной ссылке автора сообщения."""
    report = photos.report_by_token(db, token)
    has_photo = db.scalar(select(Photo.id).where(Photo.report_id == report.id)) is not None
    return {
        "report": {
            "id": report.id,
            "severity": report.severity,
            "description": report.description,
            "created_at": report.created_at,
        },
        "has_photo": has_photo,
        "defect": get_defect(report.defect_id, db, None),
    }


@router.get("/defects", response_model=list[DefectOutput])
def get_defects(
    db: DB,
    status: Status | None = None,
    defect_type: DefectType | None = None,
    bbox: str | None = None,
) -> list[dict]:
    items = ranked(
        db,
        status.value if status else None,
        defect_type.value if defect_type else None,
        parse_bbox(bbox),
    )
    covers = photos.cover_thumbs(db)
    return [{**d, "cover_photo": covers.get(d["id"])} for d in items]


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
def get_defect(
    defect_id: int, db: DB, x_admin_token: Annotated[str | None, Header()] = None
) -> dict:
    defect = next((d for d in ranked(db) if d["id"] == defect_id), None)
    if defect is None:
        raise HTTPException(404, "Дефект не найден")
    gallery = photos.defect_photos(db, defect_id, include_hidden=is_admin(x_admin_token))
    return {
        **defect,
        "cover_photo": next((p["thumb_url"] for p in gallery if not p["hidden"]), None),
        "status_history": history(db, defect_id),
        "photos": gallery,
        "reports": photos.defect_reports(db, defect_id),
    }


@router.patch("/defects/{defect_id}/status", response_model=DefectDetail, dependencies=[Admin])
def patch_status(defect_id: int, data: StatusInput, db: DB) -> dict:
    change_status(db, defect_id, data.status.value)
    db.commit()
    return get_defect(defect_id, db, settings.admin_token or None)


@router.delete("/defects/{defect_id}", status_code=204, dependencies=[Admin])
def remove_defect(defect_id: int, db: DB) -> None:
    """Удаляет дефект вместе с сообщениями и фото. Восстановить нельзя."""
    keys = delete_defect(db, defect_id)
    db.commit()
    photos.delete_files(keys)


@router.get("/settings/weights", response_model=Weights)
def get_weights(db: DB) -> dict[str, float]:
    return weights(db)


@router.put("/settings/weights", response_model=Weights, dependencies=[Admin])
def put_weights(data: Weights, db: DB) -> dict[str, float]:
    setting = db.get(AppSetting, "weights", with_for_update=True)
    setting.value = data.model_dump()
    db.commit()
    return setting.value


@router.get("/settings/rates", response_model=Rates)
def get_rates(db: DB) -> Rates:
    return rates(db)


@router.put("/settings/rates", response_model=Rates, dependencies=[Admin])
def put_rates(data: Rates, db: DB) -> dict:
    setting = db.get(AppSetting, "repair_rates", with_for_update=True)
    setting.value = data.model_dump()
    db.commit()
    return setting.value


@router.get("/estimate", response_model=CostEstimate)
def get_estimate(
    db: DB,
    defect_type: DefectType,
    severity: Annotated[int, Query(ge=1, le=5)],
    area_m2: Annotated[float | None, Query(gt=0, le=100, allow_inf_nan=False)] = None,
    area_source: AreaSource = AreaSource.manual,
) -> dict:
    """Предварительная смета до отправки сообщения."""
    return estimate(
        defect_type.value,
        severity,
        table_cost(db, defect_type.value, severity),
        rates(db),
        area_m2,
        area_source.value,
    )


@router.get("/road-condition")
def get_road_condition(db: DB) -> dict:
    """Индекс состояния 0–100 по квадратам 500 м, худшие первыми."""
    return road_condition(ranked(db), settings.map_lat)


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
        "latest_repair": photos.latest_repair(db),
        "synthetic_data_present": bool(
            db.scalar(select(Report.id).where(Report.description.like("[SYNTHETIC]%")).limit(1))
        ),
    }


@router.get("/analytics")
def analytics(db: DB) -> dict:
    dates = [created.astimezone(UTC).date() for created in db.scalars(select(Report.created_at))]
    return summarize(ranked(db), dates, today=datetime.now(UTC).date())


Language = Literal["ru", "en"]
Upload = Annotated[UploadFile, File(description="Фото дороги: JPG, PNG или WebP до 10 МБ")]


async def _analyze(file: UploadFile, language: str = "ru") -> dict:
    image_bytes = await file.read()
    validate_image(file.content_type, image_bytes)
    try:
        # Recognition takes seconds: in a worker thread it does not freeze the site for others.
        return await run_in_threadpool(analyze_road_image, image_bytes, file.content_type, language)
    except DetectorError as error:
        raise HTTPException(502, str(error)) from error


@router.post("/detect", status_code=201, dependencies=[ReportLimit, DetectLimit, AiDayLimit])
async def detect_and_report(
    db: DB,
    file: Upload,
    lat: Annotated[float, Form(ge=-90, le=90)],
    lon: Annotated[float, Form(ge=-180, le=180)],
    road_class: Annotated[RoadClass, Form()] = RoadClass.local,
) -> dict:
    """Распознаёт дефекты на фото и сразу регистрирует их как сообщения."""
    ensure_in_city(lat, lon)
    analysis = await _analyze(file)
    # Nobody checks this path by hand, so unrecognised and doubtful finds are skipped.
    detected = [d for d in analysis["defects"] if d["defect_type"] and not d.get("doubted")]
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
                area_m2=item.get("area_m2"),
                area_source=AreaSource.photo,
                description="Распознано ИИ" + (f": {item['reason']}" if item.get("reason") else ""),
            ),
        )
        created.append({"id": report.id, "defect_id": report.defect_id})
    db.commit()
    return {"status": "success", "detected_count": len(detected), "reports": created}


@router.post("/detect/preview", dependencies=[DetectLimit, AiDayLimit])
async def detect_preview(file: Upload, language: Annotated[Language, Form()] = "ru") -> dict:
    """Только распознавание, без записи в базу. language — язык объяснений ИИ."""
    analysis = await _analyze(file, language)
    return {
        "status": "success",
        "detected_count": len(analysis["defects"]),
        "defects": analysis["defects"],
        "annotated_image": analysis["annotated_image"],
        "agreement": analysis.get("agreement"),
        "vision_error": analysis.get("vision_error"),
    }
