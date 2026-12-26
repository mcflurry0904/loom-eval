from math import dist

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveInt

from .schemas import Data, Model, Plan, Point, Slot

Array = NDArray[np.float64]


class CalibrationError(ValueError):
    """Invalid calibration or undefined projection."""


class CalibrationPoints(Model):
    pixel: list[Point] = Field(min_length=4, max_length=4)
    physical_mm: list[Point] = Field(min_length=4, max_length=4)


class PhoneConfig(Model):
    screen_resolution: tuple[PositiveInt, PositiveInt]
    safe_margin_mm: NonNegativeFloat
    calibration_points: CalibrationPoints


class PhonesConfig(Model):
    phones: dict[str, PhoneConfig]


def _normalize(points: list[Point]) -> tuple[Array, Array]:
    """Check cyclic corner order and apply Hartley normalization."""
    corners = np.asarray(points, dtype=np.float64)
    dx, dy = (np.roll(corners, -1, axis=0) - corners).T
    turns = dx * np.roll(dy, -1) - dy * np.roll(dx, -1)
    if not (np.all(turns > 0) or np.all(turns < 0)):
        raise CalibrationError("calibration quadrilateral must be strictly convex")

    center = corners.mean(axis=0)
    centered = corners - center
    radius = np.linalg.norm(centered, axis=1).mean()
    if not np.isfinite(radius) or radius == 0:
        raise CalibrationError("degenerate calibration points")
    scale = np.sqrt(2.0) / radius
    transform = np.array(
        [[scale, 0, -scale * center[0]], [0, scale, -scale * center[1]], [0, 0, 1]]
    )
    return centered * scale, transform


def _homography(points: CalibrationPoints) -> Array:
    src, t_src = _normalize(points.pixel)
    dst, t_dst = _normalize(points.physical_mm)
    # Fix h33 = 1 in normalized coordinates, leaving two equations per corner.
    system = np.empty((8, 8))
    for i, ((u, v), (x, y)) in enumerate(zip(src, dst, strict=True)):
        system[2 * i] = (u, v, 1, 0, 0, 0, -u * x, -v * x)
        system[2 * i + 1] = (0, 0, 0, u, v, 1, -u * y, -v * y)
    condition = np.linalg.cond(system)
    if not np.isfinite(condition) or condition > 1e8:
        raise CalibrationError("singular or ill-conditioned calibration")
    coefficients = np.linalg.solve(system, dst.ravel())
    normalized = np.append(coefficients, 1.0).reshape(3, 3)
    matrix = np.linalg.solve(t_dst, normalized @ t_src)
    if not np.isfinite(matrix).all() or matrix[2, 2] == 0:
        raise CalibrationError("invalid homography")
    return np.asarray(matrix / matrix[2, 2], dtype=np.float64)


def _project(matrices: dict[str, Array], phone_id: str, point: Point) -> Point:
    matrix = matrices.get(phone_id)
    if matrix is None:
        raise CalibrationError(f"unknown phone: {phone_id}")
    x, y, w = matrix @ np.array([*point, 1.0])
    if abs(w) < 1e-12:
        raise CalibrationError("point projects to infinity")
    return float(x / w), float(y / w)


class CoordinateMapper:
    """Cache forward and inverse four-point homographies per phone."""

    def __init__(self, phones: PhonesConfig):
        self.phones = phones.phones
        self.matrices: dict[str, Array] = {}
        self.inverses: dict[str, Array] = {}
        for phone_id, phone in self.phones.items():
            try:
                matrix = _homography(phone.calibration_points)
                self.matrices[phone_id] = matrix
                self.inverses[phone_id] = np.linalg.inv(matrix)
            except np.linalg.LinAlgError as exc:
                raise CalibrationError(f"singular calibration for {phone_id}") from exc

    def pixel_to_mm(self, phone_id: str, pixel: Point) -> Point:
        return _project(self.matrices, phone_id, pixel)

    def mm_to_pixel(self, phone_id: str, mm: Point) -> Point:
        return _project(self.inverses, phone_id, mm)

    def is_inside_phone_safe_zone(self, phone_id: str, x_mm: float, y_mm: float) -> bool:
        u, v = self.mm_to_pixel(phone_id, (x_mm, y_mm))
        phone = self.phones[phone_id]
        width, height = phone.screen_resolution
        if not (0 <= u <= width and 0 <= v <= height):
            return False
        if phone.safe_margin_mm == 0:
            return True
        corners = np.asarray(phone.calibration_points.physical_mm)
        dx, dy = (np.roll(corners, -1, axis=0) - corners).T
        x, y = (np.array([x_mm, y_mm]) - corners).T
        distances = np.abs(dx * y - dy * x) / np.hypot(dx, dy)
        return bool(np.all(distances >= phone.safe_margin_mm - 1e-9))


class Segment(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str
    target_xy_mm: Point | None = None
    duration_ms: NonNegativeFloat = 0


class Projection:
    def __init__(self, slot: Slot):
        self.slot = slot
        phone = PhoneConfig.model_validate(slot, from_attributes=True)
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
