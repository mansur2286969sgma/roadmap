from datetime import UTC, datetime

from geoalchemy2 import Geography
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Defect(Base):
    __tablename__ = "defects"
    __table_args__ = (
        CheckConstraint("max_severity BETWEEN 1 AND 5"),
        CheckConstraint("confirmations_count >= 1"),
        CheckConstraint("defect_type IN ('pothole','bump','manhole','marking')"),
        CheckConstraint("road_class IN ('local','main','arterial')"),
        CheckConstraint("status IN ('new','confirmed','in_progress','fixed')"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    centroid = mapped_column(Geography("POINT", srid=4326), nullable=False)
    defect_type: Mapped[str] = mapped_column(String(20))
    max_severity: Mapped[int] = mapped_column(Integer)
    road_class: Mapped[str] = mapped_column(String(20))
    confirmations_count: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    first_reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    area_m2: Mapped[float | None] = mapped_column(Float)
    area_source: Mapped[str | None] = mapped_column(String(10))


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("severity BETWEEN 1 AND 5"),
        CheckConstraint("defect_type IN ('pothole','bump','manhole','marking')"),
        CheckConstraint("road_class IN ('local','main','arterial')"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    location = mapped_column(Geography("POINT", srid=4326), nullable=False)
    defect_type: Mapped[str] = mapped_column(String(20))
    severity: Mapped[int]
    road_class: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    tracking_token: Mapped[str | None] = mapped_column(String(32), unique=True)
    area_m2: Mapped[float | None] = mapped_column(Float)
    area_source: Mapped[str | None] = mapped_column(String(10))


class Photo(Base):
    __tablename__ = "photos"
    __table_args__ = (CheckConstraint("kind IN ('report','after')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id"))
    kind: Mapped[str] = mapped_column(String(10))
    file_key: Mapped[str] = mapped_column(String(32), unique=True)
    width: Mapped[int]
    height: Mapped[int]
    caption: Mapped[str | None] = mapped_column(Text)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only for "after" photos: what the vision model says about the repair.
    verdict: Mapped[str | None] = mapped_column(String(20))
    verdict_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StatusHistory(Base):
    __tablename__ = "status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    old_status: Mapped[str] = mapped_column(String(20))
    new_status: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RepairCost(Base):
    __tablename__ = "repair_costs"
    __table_args__ = (CheckConstraint("estimated_cost > 0 AND estimated_cost % 1000 = 0"),)
    defect_type: Mapped[str] = mapped_column(String(20), primary_key=True)
    severity: Mapped[int] = mapped_column(primary_key=True)
    estimated_cost: Mapped[int]


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
