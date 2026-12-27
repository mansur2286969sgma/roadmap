"""Generate deterministic synthetic clusters without reading third-party road data."""

import argparse
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.models import Defect, Report
from app.schemas import ReportInput
from app.services.demo import clear_synthetic, demo_cleared, mark_demo_cleared
from app.services.reports import change_status, create_report
from app.services.validation import parse_bbox


def seed(count: int = 400) -> int:
    if not 300 <= count <= 500:
        raise ValueError("Demo seed requires 300-500 reports")
    rng = random.Random(20261028)
    west, south, east, north = parse_bbox(settings.demo_bbox)
    now = datetime.now(UTC)
    clusters = []
    for _ in range(140):
        # Synthetic locations do not claim alignment with actual roads.
        for _attempt in range(1000):
            lon = rng.uniform(west + (east - west) * 0.15, east - (east - west) * 0.15)
            lat = rng.uniform(south + (north - south) * 0.15, north - (north - south) * 0.15)
            if all(
                ((lon - c["lon"]) * 64000) ** 2 + ((lat - c["lat"]) * 111000) ** 2 > 60**2
                for c in clusters
            ):
                break
        else:
            raise ValueError("Demo bbox is too small to place 140 separated clusters")
        clusters.append(
            {
                "lon": lon,
                "lat": lat,
                "kind": rng.choices(["pothole", "bump", "manhole", "marking"], [5, 2, 2, 1])[0],
                "road": rng.choices(["local", "main", "arterial"], [5, 3, 2])[0],
                "severity": rng.randint(1, 5),
                "age": rng.uniform(15, 89),
            }
        )
    events = []
    for index in range(count):
        i = index if index < len(clusters) else int(rng.triangular(0, len(clusters), 0))
        i = min(i, len(clusters) - 1)
        cluster = clusters[i]
        age = cluster["age"] if index < len(clusters) else rng.uniform(0, cluster["age"])
        data = ReportInput(
            lon=cluster["lon"] + rng.uniform(-0.000035, 0.000035),
            lat=cluster["lat"] + rng.uniform(-0.00002, 0.00002),
            defect_type=cluster["kind"],
            road_class=cluster["road"],
            severity=max(1, min(5, cluster["severity"] + rng.choice([-1, 0, 0, 1]))),
            description=f"[SYNTHETIC] Синтетическое сообщение, демонстрационный участок {i + 1}.",
        )
        events.append((now - timedelta(days=age), data))
    with SessionLocal() as session:
        # Prevent concurrent seed invocations from filling the same empty database twice.
        session.execute(select(func.pg_advisory_xact_lock(8240)))
        if session.scalar(select(func.count()).select_from(Report)):
            print("Database already contains reports; seed skipped.")
            return 0
        for at, data in sorted(events, key=lambda event: event[0]):
            create_report(session, data, created_at=at)
        defects = list(session.scalars(select(Defect).order_by(Defect.id)))
        for defect in defects:
            target = rng.choices(["new", "confirmed", "in_progress", "fixed"], [4, 3, 2, 1])[0]
            sequence = ["confirmed", "in_progress", "fixed"]
            for status in sequence[: sequence.index(target) + 1] if target != "new" else []:
                change_status(
                    session,
                    defect.id,
                    status,
                    changed_at=now - timedelta(seconds=3 - sequence.index(status)),
                )
        session.commit()
    print(f"Seeded {count} SYNTHETIC reports in {len(defects)} clusters.")
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=400)
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="Container start: seed only with AUTO_SEED=true, otherwise remove demo data",
    )
    args = parser.parse_args()
    if args.if_empty:
        if not settings.auto_seed:
            # Only real reports belong on the site: drop demo data left from earlier versions.
            with SessionLocal() as session:
                cleared_by_hand = demo_cleared(session)
                removed = clear_synthetic(session)["reports_removed"]
                # Keep AUTO_SEED=true able to bring the demo back later.
                mark_demo_cleared(session, cleared_by_hand)
                session.commit()
            if removed:
                print(f"Removed {removed} synthetic demo reports.")
            return
        with SessionLocal() as session:
            if demo_cleared(session):
                print("Demo data was cleared on purpose; automatic seed skipped.")
                return
    if seed(args.count):
        with SessionLocal() as session:
            mark_demo_cleared(session, False)
            session.commit()


if __name__ == "__main__":
    main()
