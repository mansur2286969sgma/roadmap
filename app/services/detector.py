import base64
import os
from typing import Any

import httpx

from app.schemas import DefectType

ROBOFLOW_API_KEY = os.getenv("ROBOFLOW_API_KEY", "qtJQlngbQyX9tcWY0j0r")
WORKSPACE_NAME = os.getenv("ROBOFLOW_WORKSPACE", "mansur2286969sgmas-workspace")
WORKFLOW_ID = os.getenv("ROBOFLOW_WORKFLOW_ID", "road-hazard-detection-starter-1794400535881")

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


def _extract_predictions_recursive(obj: Any) -> list[dict[str, Any]]:
    """
    Рекурсивно ищет массив 'predictions' в любом уровне вложенности ответа Roboflow Workflow
    (включая случай out['predictions']['predictions']).
    """
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        preds = obj.get("predictions")
        if isinstance(preds, list):
            for item in preds:
                if isinstance(item, dict) and ("class" in item or "confidence" in item):
                    found.append(item)
        # Продолжаем искать во всех вложенных словарях (даже если ключ называется predictions)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found.extend(_extract_predictions_recursive(v))
    elif isinstance(obj, list):
        for elem in obj:
            if isinstance(elem, (dict, list)):
                found.extend(_extract_predictions_recursive(elem))
    return found


def _extract_annotated_image(data: Any) -> str | None:
    """
    Извлекает base64 картинку с отрисованными рамками (output_image) из ответа Workflow.
    """
    try:
        outputs = data.get("outputs", [])
        if outputs and isinstance(outputs, list):
            out_img = outputs[0].get("output_image")
            if isinstance(out_img, dict) and out_img.get("value"):
                return out_img["value"]
            elif isinstance(out_img, str):
                return out_img
    except Exception:
        pass
    return None


def analyze_road_image(image_bytes: bytes) -> dict[str, Any]:
    """
    Отправляет изображение в Roboflow Workflow API и возвращает список дефектов + картинку с рамками.
    """
    img_b64 = base64.b64encode(image_bytes).decode("utf-8")

    url = f"https://serverless.roboflow.com/{WORKSPACE_NAME}/workflows/{WORKFLOW_ID}"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ROBOFLOW_API_KEY}",
        "x-api-key": ROBOFLOW_API_KEY,
    }
    payload = {
        "api_key": ROBOFLOW_API_KEY,
        "use_cache": True,
        "inputs": {
            "image": {"type": "base64", "value": img_b64}
        },
    }

    with httpx.Client(timeout=45.0) as client:
        response = client.post(url, json=payload, headers=headers)
        if response.status_code == 404:
            legacy_url = f"https://serverless.roboflow.com/infer/workflows/{WORKSPACE_NAME}/{WORKFLOW_ID}"
            response = client.post(legacy_url, json=payload, headers=headers)

        response.raise_for_status()
        data = response.json()

    predictions = _extract_predictions_recursive(data)
    annotated_b64 = _extract_annotated_image(data)

    # Убираем дубли по detection_id (если есть)
    seen_ids = set()
    unique_predictions = []
    for p in predictions:
        det_id = p.get("detection_id")
        if det_id:
            if det_id in seen_ids:
                continue
            seen_ids.add(det_id)
        unique_predictions.append(p)

    detected = []
    for pred in unique_predictions:
        raw_class = str(pred.get("class", "pothole")).lower().strip()
        confidence = float(pred.get("confidence", 0.8))

        defect_type = CLASS_MAPPING.get(raw_class, DefectType.pothole)
        # Оцениваем серьёзность от 1 до 5 с учётом размера рамки и уверенности
        width = float(pred.get("width") or 100)
        height = float(pred.get("height") or 50)
        area = width * height
        if area > 12000:
            severity = 5
        elif area > 6000:
            severity = 4
        elif area > 3000:
            severity = 3
        else:
            severity = 2

        detected.append({
            "defect_type": defect_type,
            "raw_class": pred.get("class", "pothole"),
            "severity": severity,
            "confidence": confidence,
            "bbox": {
                "x": pred.get("x"),
                "y": pred.get("y"),
                "width": width,
                "height": height,
            },
        })

    return {
        "defects": detected,
        "annotated_image": annotated_b64,
    }


def detect_defects_from_image(image_bytes: bytes) -> list[dict[str, Any]]:
    return analyze_road_image(image_bytes)["defects"]
