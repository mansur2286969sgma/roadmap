import os
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from app.models import Defect, Report
from app.schemas import ReportInput
from app.services.reports import create_report


def test_simultaneous_reports_share_one_defect(db):
    # Separate committed transactions exercise the empty-neighborhood race.
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    data = ReportInput(lat=54.91, lon=69.21, severity=3, road_class="main", defect_type="marking")

    def submit() -> int:
        with Session(engine) as session:
            report = create_report(session, data)
            defect_id = report.defect_id
            session.commit()
            return defect_id

    created_ids = set()
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            created_ids = set(executor.map(lambda _: submit(), range(4)))
        assert len(created_ids) == 1
        with Session(engine) as session:
            defect = session.get(Defect, next(iter(created_ids)))
            assert defect.confirmations_count == 4
    finally:
        with Session(engine) as session:
            # Only delete the records identified by this test's committed requests.
            if created_ids:
                session.execute(delete(Report).where(Report.defect_id.in_(created_ids)))
                session.execute(delete(Defect).where(Defect.id.in_(created_ids)))
                session.commit()
        engine.dispose()
