import httpx
import pytest

from app.services import detector
from app.services.detector import (
    DetectorError,
    estimate_severity,
    extract_annotated_image,
    parse_response,
    validate_image,
)

WORKFLOW_RESPONSE = {
    "outputs": [
        {
            "output_image": {"type": "base64", "value": "aW1n"},
            "predictions": {
                "predictions": [
                    {
                        "class": "Pothole",
                        "confidence": 0.91,
                        "width": 150,
                        "height": 90,
                        "x": 10,
                        "y": 20,
                        "detection_id": "a",
                    },
                    {
                        "class": "pothole",
                        "confidence": 0.91,
                        "width": 150,
                        "height": 90,
                        "detection_id": "a",
                    },
                    {"class": "manhole", "confidence": 0.55, "width": 40, "height": 40},
                ]
            },
        }
    ]
}


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [(10, 10, 2), (60, 50, 2), (60, 51, 3), (100, 61, 4), (200, 61, 5)],
)
def test_severity_thresholds(width, height, expected):
    assert estimate_severity(width, height) == expected


def test_parse_response_deduplicates_maps_and_sorts():
    result = parse_response(WORKFLOW_RESPONSE)
    assert result["annotated_image"] == "aW1n"
    assert [d["defect_type"] for d in result["defects"]] == ["pothole", "manhole"]
    assert result["defects"][0]["severity"] == 5
    assert result["defects"][0]["raw_class"] == "Pothole"


def test_unknown_class_is_not_guessed_and_empty_response_is_safe():
    unknown = parse_response({"predictions": [{"class": "tree", "confidence": 0.3}]}, (640, 480))
    assert unknown["defects"][0]["defect_type"] is None
    assert unknown["defects"][0]["area_m2"] is None
    assert parse_response({}) == {"defects": [], "annotated_image": None}
    assert extract_annotated_image({"outputs": "broken"}) is None
    assert extract_annotated_image({"outputs": [{"output_image": "raw"}]}) == "raw"


@pytest.mark.parametrize(
    ("content_type", "data", "message"),
    [
        ("text/plain", b"x", "Поддерживаются"),
        ("image/png", b"", "пустой"),
        ("image/jpeg", b"x" * (detector.MAX_IMAGE_BYTES + 1), "10 МБ"),
    ],
)
def test_validate_image_rejects_bad_uploads(content_type, data, message):
    with pytest.raises(ValueError, match=message):
        validate_image(content_type, data)


def test_validate_image_accepts_supported_types():
    for content_type in detector.ALLOWED_IMAGE_TYPES:
        validate_image(content_type, b"data")


def _client_with(handler):
    real = httpx.Client

    def factory(*args, **kwargs):
        return real(*args, transport=httpx.MockTransport(handler), **kwargs)

    return factory


def test_analyze_falls_back_to_legacy_url(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(404)
        return httpx.Response(200, json=WORKFLOW_RESPONSE)

    monkeypatch.setattr(detector, "ROBOFLOW_API_KEY", "test-key")
    monkeypatch.setattr(detector.httpx, "Client", _client_with(handler))
    result = detector.analyze_road_image(b"image")
    assert len(result["defects"]) == 2
    assert calls[1].startswith("/infer/workflows/")


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (lambda request: httpx.Response(500), "ошибку 500"),
        (lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("t")), "вовремя"),
        (lambda request: (_ for _ in ()).throw(httpx.ConnectError("c")), "недоступен"),
        (lambda request: httpx.Response(200, content=b"not json"), "недоступен"),
    ],
)
def test_analyze_wraps_network_errors(monkeypatch, handler, message):
    monkeypatch.setattr(detector, "ROBOFLOW_API_KEY", "test-key")
    monkeypatch.setattr(detector.httpx, "Client", _client_with(handler))
    with pytest.raises(DetectorError, match=message):
        detector.analyze_road_image(b"image")


def test_missing_key_is_explained_and_nothing_is_sent(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("no request without a key")

    monkeypatch.setattr(detector, "ROBOFLOW_API_KEY", "")
    monkeypatch.setattr(detector.httpx, "Client", forbidden)
    with pytest.raises(DetectorError, match="не настроено"):
        detector.analyze_road_image(b"jpg")
