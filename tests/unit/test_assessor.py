import json

import httpx
import pytest

from app.services import assessor, detector
from app.services.assessor import Assessment, AssessorError, assess, parse_answer
from app.services.detector import DetectorError, combine

ANSWER = {
    "defect_found": True,
    "defect_type": "pothole",
    "scale_visible": True,
    "scale_reference": "колесо",
    "length_m": 1.0,
    "width_m": 0.6,
    "reason": "Глубокая яма, видно щебень.",
    "severity": 4,
}


def reply(answer) -> dict:
    text = answer if isinstance(answer, str) else json.dumps(answer)
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def found(kind="pothole", severity=5) -> dict:
    return {
        "defect_type": kind,
        "raw_class": kind,
        "severity": severity,
        "severity_source": "size",
        "reason": None,
        "scale_reference": None,
        "area_m2": 3.0,
        "confidence": 0.9,
        "bbox": {},
    }


def detection(*defects) -> dict:
    return {"defects": list(defects), "annotated_image": "img"}


@pytest.fixture
def gemini(monkeypatch):
    """Replace the network: ``gemini(handler)`` answers instead of Google."""
    real = httpx.Client

    def install(handler):
        monkeypatch.setattr(assessor.settings, "gemini_api_key", "secret-key")
        monkeypatch.setattr(
            assessor.httpx,
            "Client",
            lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
        )

    return install


def test_request_carries_photo_and_key_only_in_header(gemini):
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), key=request.headers["x-goog-api-key"])
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=reply(ANSWER))

    gemini(handler)
    result = assess(b"photo", "image/png")
    assert result.severity == 4 and result.area_m2 == 0.5
    assert seen["key"] == "secret-key" and "secret-key" not in seen["url"]
    image = seen["body"]["contents"][0]["parts"][0]["inline_data"]
    assert image == {"mime_type": "image/png", "data": "cGhvdG8="}
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"


def test_without_key_nothing_is_sent(monkeypatch):
    def forbidden(**kwargs):
        raise AssertionError("no request without a key")

    monkeypatch.setattr(assessor.settings, "gemini_api_key", "")
    monkeypatch.setattr(assessor.httpx, "Client", forbidden)
    with pytest.raises(AssessorError, match="не задан"):
        assess(b"photo")


def google_error(code, **error) -> httpx.Response:
    return httpx.Response(code, json={"error": {"code": code, "message": "secret-key", **error}})


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(429), r"лимит запросов \(429\)"),
        (google_error(401, details=[{"reason": "BAD"}]), r"не принял ключ \(401, BAD\)"),
        (google_error(400, status="FAILED_PRECONDITION"), r"\(400, FAILED_PRECONDITION\)"),
        (httpx.Response(404, json=[]), "не найдена"),
        (httpx.Response(503), "перегружен"),
        (httpx.Response(200, content=b"not json"), "разобрать"),
        (httpx.Response(200, json={"candidates": []}), "разобрать"),
        (httpx.Response(200, json=reply("not json")), "разобрать"),
        (httpx.Response(200, json=reply({**ANSWER, "severity": 9})), "разобрать"),
        (httpx.Response(200, json=reply({**ANSWER, "defect_type": "tree"})), "разобрать"),
    ],
)
def test_any_failure_is_explained_and_never_shows_the_key(gemini, caplog, response, reason):
    gemini(lambda request: response)
    with pytest.raises(AssessorError, match=reason) as caught:
        assess(b"photo")
    assert "skipped" in caplog.text
    assert "secret-key" not in caplog.text + str(caught.value)


def test_timeout_is_explained(gemini):
    def slow(request):
        raise httpx.ReadTimeout("slow")

    gemini(slow)
    with pytest.raises(AssessorError, match="вовремя"):
        assess(b"photo")


def test_size_needs_a_visible_scale_and_manholes_have_none():
    def area(**changes):
        return Assessment(**{**ANSWER, **changes}).area_m2

    assert area() == 0.5
    assert area(scale_visible=False) is None
    assert area(width_m=None) is None
    assert area(defect_type="manhole") is None


def test_thoughts_are_skipped_and_long_text_is_cut():
    data = reply({**ANSWER, "reason": "я" * 500})
    data["candidates"][0]["content"]["parts"].insert(0, {"text": "hm", "thought": True})
    assert len(parse_answer(data).reason) == 200


def test_grade_replaces_the_box_estimate_on_the_matching_defect():
    result = combine(detection(found("manhole"), found("pothole")), Assessment(**ANSWER))
    assert result["agreement"] is True and result["annotated_image"] == "img"
    main, other = result["defects"]
    assert (main["defect_type"], main["severity"], main["severity_source"]) == (
        "pothole",
        4,
        "vision",
    )
    assert main["area_m2"] == 0.5 and main["confidence"] == 0.9
    assert other["defect_type"] == "manhole" and other["severity_source"] == "size"


def at(x, y, **changes) -> dict:
    return {**found(), "bbox": {"x": x, "y": y, "width": 100, "height": 60}, **changes}


def test_grade_goes_to_the_pit_the_model_looked_at():
    # 1000 x 500 photo, the model boxed the pit on the right
    answer = Assessment(**{**ANSWER, "box_2d": [140, 640, 260, 750]})
    left, right = at(200, 300, severity=5), at(700, 100, severity=2)
    result = combine(detection(left, right), answer, (1000, 500))["defects"]
    assert result[0]["bbox"] == right["bbox"] and result[0]["severity"] == 4
    assert result[1] == left


def test_pit_missed_by_the_detector_is_added_with_its_own_box():
    answer = Assessment(**{**ANSWER, "box_2d": [800, 0, 1000, 200]})
    first, second = combine(detection(at(700, 100)), answer, (1000, 500))["defects"]
    assert first["bbox"] == pytest.approx({"x": 100, "y": 450, "width": 200, "height": 100})
    assert first["confidence"] is None and second["severity_source"] == "size"
    alone = combine(detection(), answer, (1000, 500))["defects"]
    assert alone[0]["bbox"] == first["bbox"]


@pytest.mark.parametrize("box", [None, [1, 2, 3], [5, 5, 5, 9], [0, 0, 2000, 10], "x", [None] * 4])
def test_broken_box_does_not_lose_the_grade(box):
    answer = parse_answer(reply({**ANSWER, "box_2d": box}))
    assert answer.severity == 4 and answer.pixel_box((100, 100)) is None


def test_combine_without_grade_with_disagreement_and_with_detector_miss():
    one = detection(found())
    assert combine(one, None) == {**one, "agreement": None}
    nothing = Assessment(**{**ANSWER, "defect_found": False})
    assert combine(one, nothing) == {**one, "agreement": False}
    assert combine(detection(), nothing)["agreement"] is None
    missed = combine(detection(), Assessment(**ANSWER))["defects"]
    assert len(missed) == 1 and missed[0]["confidence"] is None


def test_one_service_is_enough(monkeypatch):
    def broken(_):
        raise DetectorError("недоступен")

    monkeypatch.setattr(detector, "detect", broken)
    monkeypatch.setattr(detector, "assess", lambda *_: Assessment(**ANSWER))
    assert detector.analyze_road_image(b"x")["defects"][0]["severity"] == 4

    def ungraded(*_):
        raise AssessorError("нет ключа")

    monkeypatch.setattr(detector, "assess", ungraded)
    with pytest.raises(DetectorError, match="недоступен"):
        detector.analyze_road_image(b"x")
    monkeypatch.setattr(detector, "detect", lambda _: detection(found()))
    rough = detector.analyze_road_image(b"x")
    assert rough["vision_error"] == "нет ключа" and rough["agreement"] is None
