from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from geoalchemy2 import Geometry
from sqlalchemy import func, select

from app.models import Defect, Report
from app.schemas import ReportInput
from app.services.demo import demo_cleared
from app.services.reports import create_report
from app.services.validation import parse_bbox
from scripts import seed as seed_module


def test_seed_is_synthetic_bounded_and_idempotent(db, monkeypatch):
    @contextmanager
    def session_context():
        yield db

    monkeypatch.setattr(seed_module, "SessionLocal", session_context)
    assert seed_module.seed() == 400
    assert db.scalar(select(func.count()).select_from(Report)) == 400
    assert db.scalar(select(func.count()).select_from(Defect)) == 140
    assert (
        db.scalar(
            select(func.count()).select_from(Report).where(Report.description.like("[SYNTHETIC]%"))
        )
        == 400
    )
    cutoff = datetime.now(UTC) - timedelta(days=90)
    assert db.scalar(select(func.min(Report.created_at))) >= cutoff
    west, south, east, north = parse_bbox(seed_module.settings.demo_bbox)
    outside = db.scalar(
        select(func.count())
        .select_from(Report)
        .where(
            ~func.ST_Covers(
                func.ST_MakeEnvelope(west, south, east, north, 4326),
                func.cast(Report.location, Geometry),
            )
        )
    )
    assert outside == 0
    assert seed_module.seed() == 0


def test_start_without_auto_seed_removes_demo_and_keeps_real_reports(db, monkeypatch):
    @contextmanager
    def session_context():
        yield db

    monkeypatch.setattr(seed_module, "SessionLocal", session_context)
    monkeypatch.setattr(seed_module.settings, "auto_seed", False)
    monkeypatch.setattr("sys.argv", ["seed", "--if-empty"])
    base = {"defect_type": "pothole", "severity": 3, "road_class": "main"}
    create_report(db, ReportInput(lat=54.86, lon=69.13, description="[SYNTHETIC] x", **base))
    real = create_report(db, ReportInput(lat=54.88, lon=69.17, description="Яма", **base))
    seed_module.main()
    assert db.scalars(select(Report.id)).all() == [real.id]
    assert demo_cleared(db) is False
