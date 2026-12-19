from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, PositiveInt

Point = tuple[float, float]
Data = dict[str, Any]
Verdict = Literal["PASS", "FAIL"]


class Model(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class Slot(Model):
    slot_id: str
    model_name: str | None = None
    screen_resolution: tuple[PositiveInt, PositiveInt]
    calibration_points: dict[str, list[Point]]
    safe_margin_mm: NonNegativeFloat = 0


class ClockSyncResult(Model):
    offset_ms: float = 0
    rtt_median_ms: float = 0
    rounds: int = 0


class RawTouchEvent(Model):
    slot_id: str
    action: Literal["down", "move", "up", "cancel"]
    x_px: float
    y_px: float
    t_client_ms: float
    t_host_ms: float
    pointer_id: int = 0
    touch_major: float | None = None
    touch_minor: float | None = None
    pressure: float | None = None
    source: Literal["virtual_stage", "web_target", "native_bridge", "replay"]

    @property
    def point(self) -> Point:
        return self.x_px, self.y_px


class TouchStroke(Model):
    events: list[RawTouchEvent]

    @property
    def duration(self) -> float:
        return self.events[-1].t_host_ms - self.events[0].t_host_ms


class Plan(Model):
    l2_projected_px: list[Point] = []
    l2_mm: list[Point] = []
    l2_time_ms: list[float] = []
    dwell_ms: float = 0
    contact_mm: list[Point] = []
    contact_time_ms: list[float] = []
    speed_mm_s: list[float] = []


class GatewayReceipt(Model):
    trace_id: str
    status: Literal["completed"]
    timing: Data = {}
    execution: Data = {}
    plan_snapshot: Data
    gcode_lines: list[str] = []


class ActionRecord(Plan):
    trace_id: str
    module: str
    label: str
    burst: bool = False
    l1_intent: Data
    options: Data = {}
    status: Literal["completed", "rejected", "error"]
    plan_snapshot: Data = {}
    gcode_lines: list[str] = []
    l3_execution: Data = {}
    timing: Data = {}
    events: list[Data] = []
    error: Data = {}
    l4_strokes: list[TouchStroke] = []
    orphans: list[RawTouchEvent] = []
    anomalies: list[str] = []
    metrics: Data = {}

    @property
    def main(self) -> TouchStroke | None:
        return max(self.l4_strokes, key=lambda s: (len(s.events), s.duration), default=None)


class Check(Model):
    module: str
    metric: str
    value: float | None
    threshold: str
    unit: str
    status: Literal["PASS", "FAIL", "N/A"]


class Evaluation(Model):
    overall_status: Verdict = "PASS"
    checks: list[Check] = []
    modules: dict[str, Data] = {}
    recommendations: list[str] = []


class EvalReport(Evaluation):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    created_at_iso: str
    environment: Data
    suite_name: str
    summary: Data
    actions: list[ActionRecord]


class Change(Model):
    module: str
    metric: str
    old: float | None
    new: float | None
    delta: float | None
    trend: str
