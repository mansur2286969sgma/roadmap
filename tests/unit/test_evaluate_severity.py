import csv
import json
import sys

from PIL import Image

from app.services.assessor import Assessment, Grading
from scripts import evaluate_severity as ev


def dataset(folder, count=4):
    (folder / "train").mkdir()
    images, boxes = [], []
    for i in range(count):
        Image.new("RGB", (640, 480)).save(folder / "train" / f"{i}.jpg")
        images.append({"id": i, "file_name": f"{i}.jpg", "width": 640, "height": 480})
        boxes.append({"image_id": i, "category_id": 1 + i % 2, "bbox": [0, 0, 200, 100]})
    boxes.append({"image_id": 0, "category_id": 2, "bbox": [0, 0, 20, 20]})  # 0.jpg becomes major
    names = [{"id": 0, "name": "x"}, {"id": 1, "name": "medium_pothole"}]
    data = {
        "categories": [*names, {"id": 2, "name": "major_pothole"}],
        "images": images,
        "annotations": boxes,
    }
    (folder / "train" / "_annotations.coco.json").write_text(json.dumps(data))


def test_labels_become_grades():
    assert ev.grades("4") == {4} and ev.grades("major_pothole") == {4, 5}
    assert ev.grades("tree") is None
    assert ev.distance(3, {4, 5}) == 1 and ev.distance(5, {4, 5}) == 0


def test_photo_takes_its_worst_label_and_sample_is_balanced(tmp_path):
    dataset(tmp_path, 8)
    rows = ev.load(tmp_path)
    assert next(r for r in rows if r["file"].name == "0.jpg")["label"] == "major_pothole"
    picked = ev.sample(rows, 4)
    assert sorted(r["label"] for r in picked) == ["major_pothole"] * 2 + ["medium_pothole"] * 2
    assert picked == ev.sample(rows, 4)


def test_run_reports_agreement_and_does_not_ask_twice(tmp_path, monkeypatch, capsys):
    dataset(tmp_path)
    (tmp_path / "own.png").write_bytes((tmp_path / "train" / "0.jpg").read_bytes())
    (tmp_path / "labels.csv").write_text("file,label\nown.png,5\nmissing.jpg,3\n")
    calls = []

    def fake(data, mime, fallback):
        assert not fallback
        calls.append(mime)
        small, big = (
            Assessment(defect_type="pothole", severity=s, scale_visible=False) for s in (2, 4)
        )
        return Grading(defects=[small, big])  # a photo is as bad as its worst defect

    monkeypatch.setattr(ev, "assess", fake)
    monkeypatch.setattr(ev.settings, "gemini_api_key", "k")
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path), "--pause", "0"])
    ev.main()
    out = capsys.readouterr().out
    assert len(calls) == 5 and "image/png" in calls
    # major x3 match grade 4; medium is one grade away; own photo labelled 5 is one away
    assert "AI        matches people 3/5, within one grade 5/5, mean error 0.40" in out
    assert "Box size  matches people 2/4" in out
    ev.main()
    assert len(calls) == 5
    with (tmp_path / "results.csv").open() as source:
        assert len(list(csv.DictReader(source))) == 5
