"""Road defect detection: Roboflow finds defects, a vision model grades every one of them.

``detect`` talks to Roboflow, ``assessor.assess`` to Gemini, ``combine`` merges the two answers.
Parsing, severity estimation and merging are pure functions, testable without network access.
"""

import base64
import io
import os
from typing import Any

import httpx
from PIL import Image, UnidentifiedImageError

from app.schemas import DefectType
from app.services.assessor import Assessment, AssessorError, Grading, assess
from app.services.costs import area_from_box

# The key is a secret: it lives only in .env. Without it the site works, photo recognition is off.
ROBOFLOW_API_KEY = os.getenv("ROBOFLOW_API_KEY", "").strip()
# ``or`` keeps the defaults when Compose passes an empty variable.
WORKSPACE_NAME = os.getenv("ROBOFLOW_WORKSPACE") or "mansur2286969sgmas-workspace"
WORKFLOW_ID = os.getenv("ROBOFLOW_WORKFLOW_ID") or "road-hazard-detection-starter-1794400535881"
TIMEOUT_SECONDS = 45.0
# Two models never draw exactly the same box; below this they mean different defects.
MIN_OVERLAP = 0.15
# More boxes than this make the grading slow; the rest keep the estimate from the box size.
MAX_REGIONS = 12
# A find that only one of the two models made is worth a look, but not a high grade.
MAX_UNCONFIRMED_SEVERITY = 3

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
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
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
                "doubted": False,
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


def has_place(box: dict[str, Any] | None) -> bool:
    return bool(box) and None not in (box.get("x"), box.get("y"))


def region(box: dict[str, Any], size: tuple[int, int]) -> list[int]:
    """A detector box in the notation of the vision model: ymin, xmin, ymax, xmax in 0-1000."""

    def scaled(value: float, total: int) -> int:
        return round(min(max(value / total, 0), 1) * 1000)

    half_width, half_height = box["width"] / 2, box["height"] / 2
    return [
        scaled(box["y"] - half_height, size[1]),
        scaled(box["x"] - half_width, size[0]),
        scaled(box["y"] + half_height, size[1]),
        scaled(box["x"] + half_width, size[0]),
    ]


def enclosing(boxes: list[dict[str, Any]]) -> dict[str, float]:
    """One box around several: the detector sometimes outlines parts of the same pit."""
    left = min(b["x"] - b["width"] / 2 for b in boxes)
    right = max(b["x"] + b["width"] / 2 for b in boxes)
    top = min(b["y"] - b["height"] / 2 for b in boxes)
    bottom = max(b["y"] + b["height"] / 2 for b in boxes)
    return {
        "x": (left + right) / 2,
        "y": (top + bottom) / 2,
        "width": right - left,
        "height": bottom - top,
    }


def with_grade(
    found: list[dict[str, Any]],
    grade: Assessment,
    box: dict[str, float] | None,
    detector_answered: bool = True,
) -> dict[str, Any]:
    """One defect of the final list. ``found`` is what the detector had for it, maybe nothing."""
    places = [d["bbox"] for d in found if has_place(d["bbox"])]
    unconfirmed = detector_answered and not found
    limit = MAX_UNCONFIRMED_SEVERITY if unconfirmed else 5
    return {
        "defect_type": grade.defect_type,
        "raw_class": found[0]["raw_class"] if found else "vision",
        "severity": min(grade.severity, limit),
        "unconfirmed": unconfirmed,
        "severity_source": "vision",
        "reason": grade.reason or None,
        "scale_reference": grade.scale_reference if grade.scale_visible else None,
        "doubted": False,
        "area_m2": grade.area_m2,
        "confidence": max((d["confidence"] for d in found), default=None),
        "bbox": enclosing(places) if places else box,
    }


def combine(
    detection: dict[str, Any],
    grading: Grading | None,
    size: tuple[int, int] | None = None,
    detector_answered: bool = True,
) -> dict[str, Any]:
    """Put the vision model's grades on the detected defects and sort by severity.

    Region numbers in ``grading`` are positions in ``detection["defects"]``, starting from 1.
    ``agreement`` tells the interface how far to trust the result: ``None`` - only the box size was
    used, ``True`` - the vision model graded it, ``False`` - it saw no defect where the detector did.
    """
    if grading is None:
        return {**detection, "agreement": None}
    waiting = dict(enumerate(detection["defects"], 1))
    result = []
    for grade in grading.defects:
        box = grade.pixel_box(size)
        numbers = [n for n in dict.fromkeys(grade.regions) if n in waiting]
        if not numbers and waiting and not grade.regions:
            # "New" defects sometimes repeat a region the model has not mentioned.
            nearest = max(waiting, key=lambda n: overlap(waiting[n]["bbox"], box))
            if overlap(waiting[nearest]["bbox"], box) >= MIN_OVERLAP:
                numbers = [nearest]
        if not numbers and grade.regions:
            continue  # the same region graded twice
        found = [waiting.pop(n) for n in numbers]
        result.append(with_grade(found, grade, box, detector_answered))
    agreement = True if result else (False if detection["defects"] else None)
    result += [{**d, "doubted": n in grading.not_defects} for n, d in waiting.items()]
    # A rough estimate never outranks a real grade: the form is filled from the first defect.
    result.sort(key=lambda d: (d["doubted"], d["severity_source"] != "vision", -d["severity"]))
    return {**detection, "defects": result, "agreement": agreement}


def analyze_road_image(
    image_bytes: bytes, mime_type: str = "image/jpeg", language: str = "ru"
) -> dict[str, Any]:
    """Detect defects, then grade each one. One service may fail as long as the other answers.

    ``vision_error`` says why there are no grades from the vision model.
    """
    failure = vision_error = grading = None
    size = image_size(image_bytes)
    try:
        detection = detect(image_bytes)
    except DetectorError as error:
        failure, detection = error, {"defects": [], "annotated_image": None}
    regions = []
    for defect in detection["defects"][:MAX_REGIONS]:
        # Numbers must stay in step with the list, so stop at the first box without a place.
        if not size or not has_place(defect["bbox"]):
            break
        regions.append(region(defect["bbox"], size))
    try:
        grading = assess(image_bytes, mime_type, regions, language=language)
    except AssessorError as error:
        vision_error = str(error)
        if failure:
            raise failure from error
    return {**combine(detection, grading, size, not failure), "vision_error": vision_error}
