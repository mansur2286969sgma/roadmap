import io
import json
import threading
import time

import httpx
import pytest
from PIL import Image

from app.services import assessor, detector
from app.services.assessor import Assessment, AssessorError, Grading, assess, parse_answer
from app.services.detector import DetectorError, combine

ANSWER = {
    "regions": [],
    "defect_type": "pothole",
    "scale_visible": True,
    "scale_reference": "колесо",
    "length_m": 1.0,
    "width_m": 0.6,
    "reason": "Глубокая яма, видно щебень.",
    "severity": 4,
}


def reply(*defects) -> dict:
    text = json.dumps({"defects": defects, "not_defects": []})
    if defects and isinstance(defects[0], str):
        text = defects[0]
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def grade(*regions, **changes) -> Assessment:
    return Assessment(**{**ANSWER, "regions": list(regions), **changes})


def found(kind="pothole", severity=5) -> dict:
    return {
        "defect_type": kind,
        "raw_class": kind,
        "severity": severity,
        "severity_source": "size",
        "reason": None,
        "scale_reference": None,
        "doubted": False,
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
    result = assess(b"photo", "image/png", [[1, 2, 3, 4], [5, 6, 7, 8]]).defects[0]
    assert result.severity == 4 and result.area_m2 == 0.5
    assert seen["key"] == "secret-key" and "secret-key" not in seen["url"]
    image = seen["body"]["contents"][0]["parts"][0]["inline_data"]
    assert image == {"mime_type": "image/png", "data": "cGhvdG8="}
    prompt = seen["body"]["contents"][0]["parts"][1]["text"]
    assert "1: [1, 2, 3, 4]\n2: [5, 6, 7, 8]" in prompt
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
        (httpx.Response(200, json=reply('{"defects": 5}')), "разобрать"),
        (httpx.Response(200, json=reply({**ANSWER, "severity": 9})), "разобрать"),
        (httpx.Response(200, json=reply({**ANSWER, "defect_type": "tree"})), "разобрать"),
    ],
)
def test_any_failure_is_explained_and_never_shows_the_key(gemini, caplog, response, reason):
    gemini(lambda request: response)
    with pytest.raises(AssessorError, match=reason) as caught:
        assess(b"photo")
    assert "failed" in caplog.text
    assert "secret-key" not in caplog.text + str(caught.value)


def asked_models(gemini, answers) -> tuple[list[str], str | None]:
    """Run ``assess`` against {model: statuses}; return the models asked and the error."""
    asked = []

    def handler(request):
        model = request.url.path.split("/")[-1].split(":")[0].removeprefix("gemini-")
        asked.append(model)
        code = answers.get(model, [503]).pop(0)
        return httpx.Response(code, json=reply(ANSWER) if code == 200 else {})

    gemini(handler)
    try:
        assess(b"photo")
    except AssessorError as error:
        return asked, str(error)
    return asked, None


def test_overload_goes_to_spare_models_and_back_to_the_main_one(gemini):
    asked = asked_models(gemini, {"3.7-flash": [503], "3.8-flash": [404], "3.6-flash": [200]})
    assert asked == (["3.7-flash", "3.8-flash", "3.6-flash"], None)
    models = ["3.7-flash", "3.8-flash", "3.6-flash", "3.5-flash-lite", "3.7-flash"]
    assert asked_models(gemini, {"3.7-flash": [503, 200]}) == (models, None)
    asked, problem = asked_models(gemini, {"3.7-flash": [503, 503]})
    assert asked == models and "перегружен" in problem


def test_silent_model_gets_a_rival_and_the_first_answer_wins(gemini, monkeypatch):
    monkeypatch.setattr(assessor, "RIVAL_AFTER_SECONDS", 0.05)
    release = threading.Event()

    def handler(request):
        if "3.7" in request.url.path:
            release.wait(5)  # the main model hangs
            return httpx.Response(503)
        return httpx.Response(200, json=reply(ANSWER))

    gemini(handler)
    started = time.monotonic()
    assert assess(b"photo").defects[0].severity == 4
    assert time.monotonic() - started < 2
    release.set()


def test_everything_silent_ends_at_the_deadline(gemini, monkeypatch):
    monkeypatch.setattr(assessor, "RIVAL_AFTER_SECONDS", 0.02)
    monkeypatch.setattr(assessor, "TOTAL_SECONDS", 0.3)
    release = threading.Event()

    def handler(request):
        release.wait(5)
        return httpx.Response(503)

    gemini(handler)
    with pytest.raises(AssessorError, match="вовремя"):
        assess(b"photo")
    release.set()


def test_used_up_limit_skips_the_model_and_a_wrong_key_stops_at_once(gemini):
    assert asked_models(gemini, {"3.7-flash": [429], "3.8-flash": [200]}) == (
        ["3.7-flash", "3.8-flash"],
        None,
    )
    asked, problem = asked_models(gemini, {"3.7-flash": [401]})
    assert asked == ["3.7-flash"] and "ключ" in problem


def test_accuracy_check_never_mixes_models(gemini):
    asked = []

    def busy(request):
        asked.append(request.url.path)
        return httpx.Response(503)

    gemini(busy)
    with pytest.raises(AssessorError, match="перегружен"):
        assess(b"photo", fallback=False)
    assert len(asked) == 1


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
    assert len(parse_answer(data).defects[0].reason) == 200


def test_gravel_without_a_hole_cannot_get_a_high_grade():
    assert grade(hole_visible=False, severity=4).severity == 2
    assert grade(hole_visible=False, severity=1).severity == 1
    assert grade(hole_visible=True, severity=4).severity == 4
    assert grade(hole_visible=False, severity=4, defect_type="manhole").severity == 4


def test_one_broken_entry_does_not_lose_the_others():
    answer = parse_answer(reply({**ANSWER, "severity": 9}, ANSWER))
    assert [d.severity for d in answer.defects] == [4]
    assert parse_answer(reply()) == Grading()


@pytest.mark.parametrize("box", [None, [1, 2, 3], [5, 5, 5, 9], [0, 0, 2000, 10], "x", [None] * 4])
def test_broken_box_does_not_lose_the_grade(box):
    answer = parse_answer(reply({**ANSWER, "box_2d": box})).defects[0]
    assert answer.severity == 4 and answer.pixel_box((100, 100)) is None


def at(x, y, **changes) -> dict:
    return {**found(), "bbox": {"x": x, "y": y, "width": 100, "height": 60}, **changes}


SIZE = (1000, 500)


def test_every_region_gets_its_own_grade_and_the_worst_goes_first():
    near, far = at(200, 400, severity=5), at(700, 100, severity=2, confidence=0.6)
    grading = Grading(defects=[grade(1, severity=2), grade(2, severity=5, reason="Глубокая")])
    result = combine(detection(near, far), grading, SIZE)
    first, second = result["defects"]
    assert result["agreement"] is True and result["annotated_image"] == "img"
    assert (first["bbox"], first["severity"], first["reason"]) == (far["bbox"], 5, "Глубокая")
    assert (second["bbox"], second["severity"]) == (near["bbox"], 2)
    assert first["confidence"] == 0.6 and first["area_m2"] == 0.5
    assert {d["severity_source"] for d in result["defects"]} == {"vision"}


def test_two_boxes_of_one_pit_become_one_defect():
    grading = Grading(defects=[grade(1, 2)])
    (pit,) = combine(detection(at(100, 100), at(160, 120)), grading, SIZE)["defects"]
    assert pit["bbox"] == {"x": 130, "y": 110, "width": 160, "height": 80}


def test_doubtful_and_forgotten_regions_stay_below_the_graded_ones():
    boxes = detection(at(100, 100), at(300, 100), at(500, 100))
    grading = Grading(defects=[grade(3, severity=1), grade(3), grade(9)], not_defects=[1])
    graded, forgotten, doubted = combine(boxes, grading, SIZE)["defects"]
    assert (graded["bbox"]["x"], graded["severity"]) == (500, 1)
    assert (forgotten["bbox"]["x"], forgotten["severity_source"]) == (300, "size")
    assert doubted["bbox"]["x"] == 100 and doubted["doubted"] and not forgotten["doubted"]


def test_missed_pit_is_added_and_an_unnumbered_repeat_is_recognised():
    boxes = detection(at(700, 100))
    new = grade(box_2d=[800, 0, 1000, 200])
    repeat = grade(box_2d=[140, 640, 260, 750], severity=5)
    first, second = combine(boxes, Grading(defects=[new, repeat]), SIZE)["defects"]
    assert first["bbox"] == at(700, 100)["bbox"] and first["severity"] == 5
    assert second["bbox"] == pytest.approx({"x": 100, "y": 450, "width": 200, "height": 100})
    assert second["confidence"] is None


def test_find_of_one_model_gets_no_high_grade_while_the_detector_works():
    new = grade(box_2d=[800, 0, 1000, 200], severity=5)
    (seen,) = combine(detection(), Grading(defects=[new]), SIZE)["defects"]
    assert (seen["severity"], seen["unconfirmed"]) == (3, True)
    (alone,) = combine(detection(), Grading(defects=[new]), SIZE, False)["defects"]
    assert (alone["severity"], alone["unconfirmed"]) == (5, False)
    (both,) = combine(detection(at(1, 1)), Grading(defects=[grade(1, severity=5)]), SIZE)["defects"]
    assert (both["severity"], both["unconfirmed"]) == (5, False)


def test_agreement_without_grades():
    one = detection(at(100, 100))
    assert combine(one, None) == {**one, "agreement": None}
    denied = combine(one, Grading(not_defects=[1]))
    assert denied["agreement"] is False and denied["defects"][0]["doubted"]
    assert combine(detection(), Grading())["agreement"] is None


def test_detector_boxes_are_sent_to_the_model_as_numbered_regions(monkeypatch):
    image = io.BytesIO()
    Image.new("RGB", SIZE).save(image, "JPEG")
    sent = []

    def grading(data, mime, regions, **_):
        sent.append(regions)
        return Grading()

    monkeypatch.setattr(detector, "assess", grading)
    monkeypatch.setattr(detector, "detect", lambda _: detection(at(700, 100), at(990, 490)))
    detector.analyze_road_image(image.getvalue())
    # the second box sticks out of the photo and is cut at its edge
    assert sent == [[[140, 650, 260, 750], [920, 940, 1000, 1000]]]


def test_one_service_is_enough(monkeypatch):
    def broken(_):
        raise DetectorError("недоступен")

    monkeypatch.setattr(detector, "detect", broken)
    monkeypatch.setattr(detector, "assess", lambda *_, **__: Grading(defects=[grade()]))
    assert detector.analyze_road_image(b"x")["defects"][0]["severity"] == 4

    def ungraded(*_, **__):
        raise AssessorError("нет ключа")

    monkeypatch.setattr(detector, "assess", ungraded)
    with pytest.raises(DetectorError, match="недоступен"):
        detector.analyze_road_image(b"x")
    monkeypatch.setattr(detector, "detect", lambda _: detection(found()))
    rough = detector.analyze_road_image(b"x")
    assert rough["vision_error"] == "нет ключа" and rough["agreement"] is None


def test_prompt_asks_for_reasons_in_the_page_language():
    russian, english = (assessor.build_prompt([], language) for language in ("ru", "en"))
    assert russian != english
    assert "{language}" not in russian + english
