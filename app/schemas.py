from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DefectType(StrEnum):
    pothole = "pothole"
    bump = "bump"
    manhole = "manhole"
    marking = "marking"


class RoadClass(StrEnum):
    local = "local"
    main = "main"
    arterial = "arterial"


class Status(StrEnum):
    new = "new"
    confirmed = "confirmed"
    in_progress = "in_progress"
    fixed = "fixed"


class AreaSource(StrEnum):
    photo = "photo"
    manual = "manual"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ReportInput(StrictModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    defect_type: DefectType
    severity: int = Field(ge=1, le=5, strict=True)
    road_class: RoadClass
    description: str | None = Field(default=None, max_length=500)
    area_m2: float | None = Field(default=None, gt=0, le=100)
    area_source: AreaSource = AreaSource.manual


class StatusInput(StrictModel):
    status: Status


Weight = Annotated[float, Field(ge=0, le=1)]


class Weights(StrictModel):
    severity: Weight = 0.4
    confirmations: Weight = 0.25
    road_class: Weight = 0.2
    age: Weight = 0.15

    @model_validator(mode="after")
    def valid_sum(self):
        if abs(sum(self.model_dump().values()) - 1) > 1e-6:
            raise ValueError("Сумма весов должна равняться 1")
        return self


class Rates(StrictModel):
    """Conditional repair rates in tenge. Manholes are priced per piece, not per area."""

    callout: int = Field(ge=0, le=10_000_000)
    per_m2: dict[Literal["pothole", "bump", "marking"], Annotated[int, Field(gt=0, le=1_000_000)]]

    @model_validator(mode="after")
    def all_types(self):
        if len(self.per_m2) != 3:
            raise ValueError("Нужны расценки для ям, кочек и разметки")
        return self


class Factor(StrEnum):
    severity = "severity"
    confirmations = "confirmations"
    road_class = "road_class"
    age = "age"


class PlanInput(StrictModel):
    budget: int = Field(ge=0, le=100_000_000, strict=True)
    weights: Weights | None = None


class SensitivityInput(PlanInput):
    factor: Factor = Factor.severity


class CompareInput(PlanInput):
    comparison_budget: int = Field(ge=0, le=100_000_000, strict=True)


class RequiredRepairInput(PlanInput):
    required_defect_id: int = Field(gt=0, strict=True)


class Contribution(BaseModel):
    normalized: float
    weight: float
    contribution: float


class DefectOutput(BaseModel):
    id: int
    lat: float
    lon: float
    defect_type: DefectType
    max_severity: int
    road_class: RoadClass
    confirmations_count: int
    status: Status
    first_reported_at: datetime
    updated_at: datetime
    estimated_cost: int
    cost_low: int
    cost_high: int
    area_m2: float | None = None
    area_source: AreaSource | None = None
    priority: float
    type_danger: float
    explanation: dict[str, Contribution]
    cover_photo: str | None = None


class CostEstimate(BaseModel):
    estimated_cost: int
    cost_low: int
    cost_high: int


class ReportCreated(BaseModel):
    id: int
    defect_id: int
    tracking_token: str


class PhotoOutput(BaseModel):
    id: int
    kind: Literal["report", "after"]
    url: str
    thumb_url: str
    width: int
    height: int
    caption: str | None
    hidden: bool
    verdict: str | None = None
    verdict_note: str | None = None
    created_at: datetime


class ReportNote(BaseModel):
    id: int
    severity: int
    description: str | None
    created_at: datetime


class PhotoVisibility(BaseModel):
    hidden: bool


class HistoryOutput(BaseModel):
    old_status: Status
    new_status: Status
    changed_at: datetime


class DefectDetail(DefectOutput):
    status_history: list[HistoryOutput]
    photos: list[PhotoOutput] = []
    reports: list[ReportNote] = []


class TrackOutput(BaseModel):
    report: ReportNote
    has_photo: bool
    defect: DefectDetail


class RejectedDefect(BaseModel):
    defect: DefectOutput
    reason: str
    reason_code: str


class PlanOutput(BaseModel):
    budget: int
    spent: int
    remaining: int
    total_benefit: float
    selected: list[DefectOutput]
    rejected: list[RejectedDefect]
    cost_unit: int


class SensitivityScenario(BaseModel):
    change_percent: int
    weights: Weights
    selection_changed: bool
    added_ids: list[int]
    removed_ids: list[int]
    plan: PlanOutput


class SensitivityOutput(BaseModel):
    factor: Factor
    baseline: PlanOutput
    scenarios: list[SensitivityScenario]


class PlanComparison(BaseModel):
    baseline: PlanOutput
    alternative: PlanOutput
    added_ids: list[int]
    removed_ids: list[int]
    benefit_delta: float
    spent_delta: int
    repairs_delta: int


class RequiredRepairOutput(PlanComparison):
    required_defect_id: int
