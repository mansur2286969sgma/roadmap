"""Compare AI severity with human labels:  python -m scripts.evaluate_severity eval

The folder is either a Roboflow export in COCO format (``_annotations.coco.json`` next to the
photos, in any subfolder) or photos plus ``labels.csv`` with columns ``file,label``.
A label is a grade 1-5 or a word: minor / medium / major.

Prints how often the vision model and the old box-size formula agree with people, and writes
every answer to ``results.csv`` in the same folder. Finished photos are not sent again.
"""

import argparse
import csv
import json
import random
import time
from collections import Counter
from pathlib import Path

from app.config import settings
from app.services.assessor import AssessorError, assess
from app.services.detector import estimate_severity

# Words from public datasets as the grades they cover.
WORDS = {
    "minor": {1, 2},
    "simple": {1, 2, 3},
    "medium": {2, 3},
    "moderate": {3},
    "major": {4, 5},
    "serious": {4, 5},
}
MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def grades(label: str) -> set[int] | None:
    label = label.strip().lower()
    if label in {"1", "2", "3", "4", "5"}:
        return {int(label)}
    return next((value for word, value in WORDS.items() if word in label), None)


def load_coco(path: Path) -> list[dict]:
    """One row per photo; its label is the most severe of its boxes."""
    data = json.loads(path.read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in data["categories"]}
    images = {i["id"]: i for i in data["images"]}
    best: dict[int, dict] = {}
    for box in data["annotations"]:
        expected, image = grades(names[box["category_id"]]), images[box["image_id"]]
        if expected is None:
            continue
        width, height = box["bbox"][2:4]
        row = {
            "file": path.parent / image["file_name"],
            "label": names[box["category_id"]],
            "expected": expected,
            "by_size": estimate_severity(width, height, (image["width"], image["height"])),
        }
        old = best.get(image["id"])
        rank = (max(expected), row["by_size"])
        if old is None or rank > (max(old["expected"]), old["by_size"]):
            best[image["id"]] = row
    return list(best.values())


def load(folder: Path) -> list[dict]:
    rows = [row for path in sorted(folder.rglob("*.coco.json")) for row in load_coco(path)]
    labels = folder / "labels.csv"
    if labels.exists():
        with labels.open(encoding="utf-8-sig", newline="") as source:
            for line in csv.DictReader(source):
                if expected := grades(line["label"]):
                    rows.append(
                        {
                            "file": folder / line["file"],
                            "label": line["label"],
                            "expected": expected,
                            "by_size": None,
                        }
                    )
    return [r for r in rows if r["file"].suffix.lower() in MIME and r["file"].exists()]


def sample(rows: list[dict], limit: int, seed: int = 7) -> list[dict]:
    """The same photos every run, with labels represented equally."""
    groups: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda r: str(r["file"])):
        groups.setdefault(row["label"], []).append(row)
    for group in groups.values():
        random.Random(seed).shuffle(group)
    picked: list[dict] = []
    while len(picked) < limit and any(groups.values()):
        for group in groups.values():
            if group and len(picked) < limit:
                picked.append(group.pop())
    return picked


def distance(grade: int, expected: set[int]) -> int:
    return min(abs(grade - value) for value in expected)


def summary(rows: list[dict], key: str) -> dict | None:
    graded = [(r[key], r["expected"]) for r in rows if r.get(key)]
    if not graded:
        return None
    misses = [distance(grade, expected) for grade, expected in graded]
    return {
        "photos": len(graded),
        "exact": misses.count(0),
        "within_one": sum(m <= 1 for m in misses),
        "mean_error": sum(misses) / len(misses),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--limit", type=int, default=30, help="How many photos to check")
    parser.add_argument("--pause", type=float, default=6, help="Seconds between requests")
    args = parser.parse_args()
    if not settings.gemini_api_key:
        raise SystemExit("Set GEMINI_API_KEY in .env first.")
    rows = sample(load(args.folder), args.limit)
    if not rows:
        raise SystemExit("No labelled photos found. See the top of scripts/evaluate_severity.py.")

    results = args.folder / "results.csv"
    done = {}
    if results.exists():
        with results.open(encoding="utf-8", newline="") as source:
            done = {(r["file"], r["model"]): r for r in csv.DictReader(source)}
    failed = 0
    for number, row in enumerate(rows, 1):
        name = row["file"].relative_to(args.folder).as_posix()
        saved = done.get((name, settings.gemini_model))
        if saved is None:
            try:
                mime = MIME[row["file"].suffix.lower()]
                answer = assess(row["file"].read_bytes(), mime, fallback=False)
            except AssessorError as error:
                failed += 1
                print(f"{number}/{len(rows)} {name}: {error}")
                if failed >= 3 and not any(r.get("ai") for r in rows):
                    raise SystemExit("Three failures in a row, stopped.") from None
                continue
            finally:
                time.sleep(args.pause)
            worst = max(answer.defects, key=lambda d: d.severity, default=None)
            saved = {
                "file": name,
                "model": settings.gemini_model,
                "label": row["label"],
                # 0 = the model saw no defect at all
                "ai": worst.severity if worst else 0,
                "by_size": row["by_size"] or "",
                "reason": worst.reason if worst else "",
            }
            new = not results.exists()
            with results.open("a", encoding="utf-8", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=list(saved))
                if new:
                    writer.writeheader()
                writer.writerow(saved)
        row["ai"] = int(saved["ai"])
        print(f"{number}/{len(rows)} {name}: people {row['label']}, AI {row['ai']}")

    answered = [r for r in rows if r.get("ai") is not None]
    print(f"\nModel {settings.gemini_model}, photos with an answer: {len(answered)}/{len(rows)}")
    print("Labels:", dict(Counter(r["label"] for r in answered)))
    print("Saw no defect:", sum(r["ai"] == 0 for r in answered))
    for title, key in [("AI", "ai"), ("Box size", "by_size")]:
        if result := summary(answered, key):
            print(
                f"{title:9} matches people {result['exact']}/{result['photos']}, "
                f"within one grade {result['within_one']}/{result['photos']}, "
                f"mean error {result['mean_error']:.2f}"
            )


if __name__ == "__main__":
    main()
