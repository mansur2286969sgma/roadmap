"""Road defect detection: Roboflow finds defects, a vision model grades the worst one.

``detect`` talks to Roboflow, ``assessor.assess`` to Gemini, ``combine`` merges the two answers.
Parsing, severity estimation and merging are pure functions, testable without network access.
"""

import base64
import io
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from PIL import Image, UnidentifiedImageError

from app.schemas import DefectType
from app.services.assessor import Assessment, AssessorError, assess
from app.services.costs import area_from_box

# The key is a secret: it lives only in .env. Without it the site works, photo recognition is off.
ROBOFLOW_API_KEY = os.getenv("ROBOFLOW_API_KEY", "").strip()
# ``or`` keeps the defaults when Compose passes an empty variable.
WORKSPACE_NAME = os.getenv("ROBOFLOW_WORKSPACE") or "mansur2286969sgmas-workspace"
WORKFLOW_ID = os.getenv("ROBOFLOW_WORKFLOW_ID") or "road-hazard-detection-starter-1794400535881"
TIMEOUT_SECONDS = 45.0
# Two models never draw exactly the same box; below this they mean different defects.
MIN_OVERLAP = 0.15

MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}

CLASS_MAPPING = {
    "pothole": DefectType.pothole,
    "potholes": DefectType.pothole,
    "pit": DefectType.pothole,
    "crack": DefectType.pothole,
    "cracks": DefectType.pothole,
    "alligator crack": DefectType.pothole,
    "bump": DefectType.bump,
    "speed_bump": DefectType.bump,
    "manhole": DefectType.manhole,
    "marking": DefectType.marking,
}


class DetectorError(RuntimeError):
    """The detection service is unavailable or returned an unusable answer."""


def validate_image(content_type: str | None, data: bytes) -> None:
    """Raise ValueError with a user-facing message for unsupported uploads."""
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise ValueError("Поддерживаются только изображения JPG, PNG и WebP")
    if not data:
        raise ValueError("Файл изображения пустой")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Изображение больше 10 МБ. Уменьшите размер и попробуйте снова")


def image_size(data: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except (UnidentifiedImageError, OSError):
        return None


def estimate_severity(width: float, height: float, size: tuple[int, int] | None = None) -> int:
    """Map bounding-box area to a 2–5 severity score.

    Thresholds are set for a 640×480 frame. With the real size known the box is rescaled to it,
    otherwise the same pit would score higher just because the camera has more megapixels.
    """
    area = width * height
    if size:
        area *= 640 * 480 / (size[0] * size[1])
    if area > 12_000:
        return 5
    if area > 6_000:
        return 4
    if area > 3_000:
        return 3
    return 2


def extract_predictions(obj: Any) -> list[dict[str, Any]]:
    """Find every prediction dict at any nesting level of a Workflow response."""
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        preds = obj.get("predictions")
        if isinstance(preds, list):
            found.extend(
                item
                for item in preds
                if isinstance(item, dict) and ("class" in item or "confidence" in item)
            )
        for value in obj.values():
            if isinstance(value, dict | list):
                found.extend(extract_predictions(value))
    elif isinstance(obj, list):
        for element in obj:
            if isinstance(element, dict | list):
                found.extend(extract_predictions(element))
    return found


def extract_annotated_image(data: Any) -> str | None:
    """Return the base64 image with drawn boxes (``output_image``), if present."""
    if not isinstance(data, dict):
        return None
    outputs = data.get("outputs")
    if not isinstance(outputs, list) or not outputs or not isinstance(outputs[0], dict):
        return None
    image = outputs[0].get("output_image")
    if isinstance(image, dict) and isinstance(image.get("value"), str):
        return image["value"]
    if isinstance(image, str):
        return image
    return None


def parse_response(data: Any, size: tuple[int, int] | None = None) -> dict[str, Any]:
    """Convert a raw Workflow response into defects + annotated image."""
    seen: set[str] = set()
    detected = []
    for pred in extract_predictions(data):
        detection_id = pred.get("detection_id")
        if detection_id:
            if detection_id in seen:
                continue
            seen.add(detection_id)
        raw_class = str(pred.get("class", "pothole"))
        width = float(pred.get("width") or 100)
        height = float(pred.get("height") or 50)
        # An unknown class is not guessed: the vision model or the person names the type.
        kind = CLASS_MAPPING.get(raw_class.lower().strip())
        measured = (
            size
            and kind not in (None, DefectType.manhole)
            and pred.get("width")
            and pred.get("height")
        )
        detected.append(
            {
                "defect_type": kind,
                "raw_class": raw_class,
                "severity": estimate_severity(width, height, size),
                "severity_source": "size",
                "reason": None,
                "scale_reference": None,
                "area_m2": area_from_box(width, height, size[0]) if measured else None,
                "confidence": float(pred.get("confidence", 0.8)),
                "bbox": {"x": pred.get("x"), "y": pred.get("y"), "width": width, "height": height},
            }
        )
    detected.sort(key=lambda d: (-d["severity"], -d["confidence"]))
    return {"defects": detected, "annotated_image": extract_annotated_image(data)}


def detect(image_bytes: bytes) -> dict[str, Any]:
    """Send an image to the Roboflow Workflow API and return parsed defects."""
    if not ROBOFLOW_API_KEY:
        raise DetectorError("Распознавание фото не настроено. Выберите тип и серьёзность вручную")
    payload = {
        "api_key": ROBOFLOW_API_KEY,
        "use_cache": True,
        "inputs": {"image": {"type": "base64", "value": base64.b64encode(image_bytes).decode()}},
    }
    url = f"https://serverless.roboflow.com/{WORKSPACE_NAME}/workflows/{WORKFLOW_ID}"
    legacy_url = f"https://serverless.roboflow.com/infer/workflows/{WORKSPACE_NAME}/{WORKFLOW_ID}"
    headers = {"Authorization": f"Bearer {ROBOFLOW_API_KEY}", "x-api-key": ROBOFLOW_API_KEY}
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, headers=headers) as client:
            response = client.post(url, json=payload)
            if response.status_code == 404:
                response = client.post(legacy_url, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException as error:
        raise DetectorError(
            "Сервис распознавания не ответил вовремя. Попробуйте ещё раз"
        ) from error
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        raise DetectorError(f"Сервис распознавания вернул ошибку {code}") from error
    except (httpx.HTTPError, ValueError) as error:
        raise DetectorError("Сервис распознавания недоступен. Проверьте интернет") from error
    return parse_response(data, image_size(image_bytes))


def overlap(a: dict[str, Any] | None, b: dict[str, Any] | None) -> float:
    """Intersection over union of two centre-based boxes, 0 when one is unknown."""
    if not a or not b or None in (a.get("x"), a.get("y"), b.get("x"), b.get("y")):
        return 0.0

    def shared(axis: str, side: str) -> float:
        low = max(a[axis] - a[side] / 2, b[axis] - b[side] / 2)
        return max(0.0, min(a[axis] + a[side] / 2, b[axis] + b[side] / 2) - low)

    common = shared("x", "width") * shared("y", "height")
    union = a["width"] * a["height"] + b["width"] * b["height"] - common
    return common / union if union > 0 else 0.0


def graded_defect(
    defects: list[dict[str, Any]], assessment: Assessment, box: dict[str, float] | None
) -> dict[str, Any]:
    """The detected defect the vision model was looking at, or a new one if it is not there."""
    missed = {"raw_class": "vision", "confidence": None, "bbox": box}
    if not defects:
        return missed
    if box and any(overlap(d["bbox"], d["bbox"]) for d in defects):
        nearest = max(defects, key=lambda d: overlap(d["bbox"], box))
        return nearest if overlap(nearest["bbox"], box) >= MIN_OVERLAP else missed
    # No place given. Same type first: a manhole must not get the grade of a pit.
    return next((d for d in defects if d["defect_type"] == assessment.defect_type), defects[0])


def combine(
    detection: dict[str, Any], assessment: Assessment | None, size: tuple[int, int] | None = None
) -> dict[str, Any]:
    """Put the vision model's grade on the defect it looked at and move it to the top.

    ``agreement`` tells the interface how far to trust the result: ``None`` - only the box size was
    used, ``True`` - the vision model graded it, ``False`` - it saw no defect where the detector did.
    """
    defects = detection["defects"]
    if assessment is None:
        return {**detection, "agreement": None}
    if not assessment.defect_found:
        return {**detection, "agreement": False if defects else None}
    graded = {
        "defect_type": assessment.defect_type,
        "severity": assessment.severity,
        "severity_source": "vision",
        "reason": assessment.reason or None,
        "scale_reference": assessment.scale_reference if assessment.scale_visible else None,
        "area_m2": assessment.area_m2,
    }
    main = graded_defect(defects, assessment, assessment.pixel_box(size))
    rest = [d for d in defects if d is not main]
    return {**detection, "defects": [{**main, **graded}, *rest], "agreement": True}


def analyze_road_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> dict[str, Any]:
    """Detect and grade defects. One service may fail as long as the other one answers.

    ``vision_error`` says why there is no grade from the vision model.
    """
    failure = vision_error = None
    detection: dict[str, Any] = {"defects": [], "annotated_image": None}
    assessment = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        grading = pool.submit(assess, image_bytes, mime_type)
        try:
            detection = detect(image_bytes)
        except DetectorError as error:
            failure = error
        try:
            assessment = grading.result()
        except AssessorError as error:
            vision_error = str(error)
    if failure and assessment is None:
        raise failure
    result = combine(detection, assessment, image_size(image_bytes))
    return {**result, "vision_error": vision_error}
