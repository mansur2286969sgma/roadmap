import json

import pytest

from app.services import repair_check
from app.services.repair_check import Verdict, check_repair, parse_check


def reply(**changes) -> dict:
    answer = {"landmarks": "бордюр", "same_place": "yes", "note": " Ровно. ", "verdict": "fixed"}
    text = json.dumps({**answer, **changes})
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_verdict_and_note_are_read():
    result = parse_check(reply())
    assert (result.verdict, result.note) == (Verdict.fixed, "Ровно.")
    assert parse_check(reply(verdict="partial", same_place="unsure")).verdict is Verdict.partial


def test_repair_is_not_confirmed_without_the_same_place():
    assert parse_check(reply(same_place="no")).verdict is Verdict.different_place
    unsure = parse_check(reply(same_place="unsure"))
    assert unsure.verdict is Verdict.unclear and "место" in unsure.note


@pytest.mark.parametrize("changes", [{"verdict": "great"}, {"verdict": None}])
def test_unknown_verdict_is_not_guessed(changes):
    with pytest.raises(ValueError):
        parse_check(reply(**changes))


def test_photos_are_sent_in_order_with_the_defect_named(monkeypatch):
    sent = {}

    def fake(images, prompt, schema, parse):
        sent.update(images=[image for _, image in images], prompt=prompt)
        return parse(reply())

    monkeypatch.setattr(repair_check, "ask_models", fake)
    assert check_repair(b"before", b"after", "manhole").verdict is Verdict.fixed
    assert sent["images"] == [b"before", b"after"] and "manhole cover" in sent["prompt"]
