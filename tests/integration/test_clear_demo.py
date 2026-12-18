from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import settings
from app.models import Defect, Photo, Report
from app.schemas import ReportInput
from app.services.demo import clear_synthetic, demo_cleared
from app.services.photos import store_photo
from app.services.reports import change_status, create_report


def add(db, lat, lon, synthetic, severity=2, road="local", days=1):
    description = "[SYNTHETIC] demo" if synthetic else "Настоящая яма"
    data = ReportInput(
        lat=lat,
        lon=lon,
        defect_type="pothole",
        severity=severity,
        road_class=road,
        description=description,
    )
    return create_report(db, data, created_at=datetime.now(UTC) - timedelta(days=days))


def jpeg():
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 30)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_clear_keeps_real_reports_and_recomputes_mixed_defects(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "photo_dir", str(tmp_path))
    demo_only = add(db, 54.80, 69.10, True)
    change_status(db, demo_only.defect_id, "confirmed")
    store_photo(db, demo_only.defect_id, jpeg(), "after")
    mixed_demo = add(db, 54.81, 69.11, True, severity=5, road="arterial", days=30)
    mixed_real = add(db, 54.81, 69.11, False, severity=3, road="main", days=2)
    real_only = add(db, 54.82, 69.12, False)
    assert mixed_demo.defect_id == mixed_real.defect_id
    assert len(list(tmp_path.iterdir())) == 2

    result = clear_synthetic(db)

    assert result == {
        "reports_removed": 2,
        "defects_removed": 1,
        "defects_kept": 1,
        "reports_left": result["reports_left"],
    }
    assert db.get(Defect, demo_only.defect_id) is None
    assert db.scalar(select(Photo).where(Photo.defect_id == demo_only.defect_id)) is None
    assert list(tmp_path.iterdir()) == []
    mixed = db.get(Defect, mixed_real.defect_id)
    db.refresh(mixed)
    assert (mixed.confirmations_count, mixed.max_severity, mixed.road_class) == (1, 3, "main")
    assert mixed.first_reported_at == mixed_real.created_at
    assert db.get(Defect, real_only.defect_id) is not None
    assert demo_cleared(db) is True
    assert not db.scalars(select(Report).where(Report.description.like("[SYNTHETIC]%"))).all()
