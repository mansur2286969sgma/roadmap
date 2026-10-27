from math import radians

import pytest
from geoalchemy2 import Geometry
from sqlalchemy import cast, func, select

from app.models import Defect
from app.schemas import ReportInput
from app.services.reports import change_status, create_report


def report(lat=54.87, lon=69.15, kind="pothole", severity=2):
    return ReportInput(lat=lat, lon=lon, defect_type=kind, severity=severity, road_class="local")


def test_same_type_merges_and_other_type_does_not(db):
    first = create_report(db, report())
    second = create_report(db, report(severity=5))
    third = create_report(db, report(kind="bump"))
    assert first.defect_id == second.defect_id != third.defect_id
    defect = db.get(Defect, first.defect_id)
    assert (defect.confirmations_count, defect.max_severity) == (2, 5)


@pytest.mark.parametrize("distance,merged", [(0, True), (14.99, True), (15.01, False), (30, False)])
def test_radius_boundary(db, distance, merged):
    first = create_report(db, report())
    projected = db.execute(
        select(
            func.ST_X(
                cast(
                    func.ST_Project(
                        func.ST_GeogFromText("SRID=4326;POINT(69.15 54.87)"), distance, radians(90)
                    ),
                    Geometry,
                )
            ),
            func.ST_Y(
                cast(
                    func.ST_Project(
                        func.ST_GeogFromText("SRID=4326;POINT(69.15 54.87)"), distance, radians(90)
                    ),
                    Geometry,
                )
            ),
        )
    ).one()
    second = create_report(db, report(lon=projected[0], lat=projected[1]))
    assert (first.defect_id == second.defect_id) == merged


def test_fixed_defect_starts_new_cluster(db):
    first = create_report(db, report())
    for status in ("confirmed", "in_progress", "fixed"):
        change_status(db, first.defect_id, status)
    second = create_report(db, report())
    assert first.defect_id != second.defect_id
