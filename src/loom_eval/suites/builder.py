from dataclasses import dataclass

from ..config import SuiteConfig
from ..schemas import Data, Point, Slot


@dataclass(frozen=True)
class Case:
    module: str
    label: str
    intent: Data
    burst: bool = False


def build_cases(suite: SuiteConfig, slot: Slot) -> list[Case]:
    w, h = slot.screen_resolution

    def px(p: Point) -> list[float]:
        return [w * p[0], h * p[1]]

    def tap(p: Point, d: float) -> Data:
        return {"type": "tap", "phone_id": slot.slot_id, "pixel_xy": px(p), "dwell_ms": d}

    cases = []
    grid = suite.grid_accuracy
    if grid.enabled:
        for repeat in range(grid.repeats):
            for i, p in enumerate(grid.normalized_points, 1):
                cases.append(Case("grid_accuracy", f"grid_{i}_{repeat + 1}", tap(p, grid.dwell_ms)))
    if suite.swipe_fidelity.enabled:
        for s in suite.swipe_fidelity.swipes:
            cases.append(
                Case(
                    "swipe_fidelity",
                    s.label,
                    {
                        "type": "swipe",
                        "phone_id": slot.slot_id,
                        "start_px": px(s.start_norm),
                        "end_px": px(s.end_norm),
                        "duration_ms": s.duration_ms,
                    },
                )
            )
    t = suite.timing_solenoid
    if t.enabled:
        for duration in t.dwell_gradient_ms:
            for i in range(t.repeats_per_level):
                cases.append(
                    Case(
                        "timing_solenoid",
                        f"dwell_{duration:g}_{i + 1}",
                        tap(t.point_norm, duration),
                    )
                )
        for i in range(t.burst_tap_count):
            cases.append(
                Case("timing_solenoid", f"burst_{i + 1}", tap(t.point_norm, t.burst_dwell_ms), True)
            )
    return cases
