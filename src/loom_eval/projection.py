from math import dist

from loom_motion.calibration import CoordinateMapper
from loom_motion.config import CalibrationPoints, PhoneConfig, PhonesConfig
from pydantic import BaseModel, ConfigDict, NonNegativeFloat

from .schemas import Data, Plan, Point, Slot


class Segment(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str
    target_xy_mm: Point | None = None
    duration_ms: NonNegativeFloat = 0


class Projection:
    def __init__(self, slot: Slot):
        self.slot = slot
        phone = PhoneConfig(
            screen_resolution=slot.screen_resolution,
            safe_margin_mm=slot.safe_margin_mm,
            calibration_points=CalibrationPoints(
                pixel=slot.calibration_points["pixel"],
                physical_mm=slot.calibration_points["physical_mm"],
            ),
        )
        self.mapper = CoordinateMapper(PhonesConfig(phones={slot.slot_id: phone}))

    def pixel_to_mm(self, p: Point) -> Point:
        return self.mapper.pixel_to_mm(self.slot.slot_id, p)

    def mm_to_pixel(self, p: Point) -> Point:
        return self.mapper.mm_to_pixel(self.slot.slot_id, p)

    def extract(self, snapshot: Data) -> Plan:
        start = None
        points: list[Point] = []
        times = [0.0]
        contact: list[Point] = []
        clock = [0.0]
        speeds: list[float] = []
        dwell = elapsed = 0.0
        for raw in snapshot["segments"]:
            s = Segment.model_validate(raw)
            if not points:
                if s.kind == "rapid":
                    start = s.target_xy_mm
                elif s.kind == "z_down":
                    if start is None:
                        raise ValueError("missing rapid before z_down")
                    points.append(start)
                    contact.append(start)
                continue
            if s.kind == "z_up":
                return Plan(
                    l2_mm=points,
                    l2_projected_px=list(map(self.mm_to_pixel, points)),
                    l2_time_ms=times,
                    dwell_ms=dwell,
                    speed_mm_s=speeds,
                    contact_mm=contact,
                    contact_time_ms=clock,
                )
            elapsed += s.duration_ms
            if s.kind == "dwell":
                dwell += s.duration_ms
            elif s.kind == "linear" and s.target_xy_mm is not None:
                speeds.append(
                    dist(points[-1], s.target_xy_mm) * 1000 / s.duration_ms
                    if s.duration_ms
                    else 0.0
                )
                points.append(s.target_xy_mm)
                times.append(elapsed)
            else:
                raise ValueError("invalid contact segment")
            contact.append(points[-1])
            clock.append(elapsed)
        raise ValueError("incomplete contact plan")
