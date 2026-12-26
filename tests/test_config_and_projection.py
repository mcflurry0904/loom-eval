import pytest

from loom_eval.config import (
    Web,
    load_config,
    load_suite,
    resolve_eval_config_path,
    resolve_suite_path,
)
from loom_eval.projection import CalibrationError, Projection


@pytest.mark.parametrize("preset", [None, "virtual", "web_target"])
def test_config(monkeypatch, preset):
    path = resolve_eval_config_path(preset=preset)
    monkeypatch.chdir("src/loom_eval")
    assert resolve_eval_config_path(preset=preset) == resolve_eval_config_path(path)
    cfg = load_config(path)
    assert cfg.target.mode == ("web_target" if preset == "web_target" else "virtual_stage")
    assert (
        len(
            load_suite(
                resolve_suite_path(cfg.runner.default_suite, path)
            ).grid_accuracy.normalized_points
        )
        == 9
    )
    with pytest.raises(ValueError):
        Web(port=8770)


def test_projection(proj):
    p = (321.0, 1234.0)
    assert proj.mm_to_pixel(proj.pixel_to_mm(p)) == pytest.approx(p, abs=1e-7)
    segments = [
        {"kind": "dwell", "duration_ms": 300},
        {"kind": "rapid", "target_xy_mm": [5, 4]},
        {"kind": "rapid", "target_xy_mm": [10, 20]},
        {"kind": "z_down"},
        {"kind": "dwell", "duration_ms": 50},
        {"kind": "z_up"},
    ]
    plan = proj.extract({"segments": segments})
    assert plan.dwell_ms == 50 and plan.l2_projected_px[0] == pytest.approx((100, 200))
    segments.insert(-1, {"kind": "linear", "duration_ms": 100, "target_xy_mm": [10, 30]})
    swipe = proj.extract({"segments": segments})
    assert swipe.l2_time_ms == [0, 150] and swipe.speed_mm_s == [100]
    assert swipe.l2_projected_px[-1] == pytest.approx((100, 300))
    with pytest.raises(ValueError):
        proj.extract({"segments": segments[:-1]})


def test_perspective_projection_with_large_offset(slot):
    # A mirrored trapezoid with a distant origin exercises both normalization and perspective.
    points = slot.calibration_points
    points["physical_mm"] = [
        (1_000_000, 2_000_000),
        (1_000_108, 2_000_000),
        (1_000_054, 1_999_880),
        (1_000_000, 1_999_880),
    ]
    projection = Projection(slot)
    for pixel, mm in zip(points["pixel"], points["physical_mm"], strict=True):
        assert projection.pixel_to_mm(pixel) == pytest.approx(mm, abs=1e-7)
        assert projection.mm_to_pixel(mm) == pytest.approx(pixel, abs=1e-6)
    # The pixel center maps to the intersection of the trapezoid's diagonals.
    assert projection.pixel_to_mm((540, 1200)) == pytest.approx((1_000_036, 1_999_920), abs=1e-7)
    with pytest.raises(CalibrationError, match="infinity"):
        projection.pixel_to_mm((0, -2400))


@pytest.mark.parametrize("field", ["pixel", "physical_mm"])
@pytest.mark.parametrize(
    ("corners", "error"),
    [
        ([(0, 0), (2, 0), (2, 2)], "calibration_points"),
        ([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)], "calibration_points"),
        ([(0, 0), (2, 0), (2, float("nan")), (0, 2)], "calibration_points"),
        ([(0, 0), (2, 0), (2, 0), (0, 2)], "strictly convex"),
        ([(0, 0), (1, 0), (2, 0), (0, 2)], "strictly convex"),
        ([(0, 0), (2, 0), (0.5, 0.5), (0, 2)], "strictly convex"),
        ([(0, 0), (2, 2), (2, 0), (0, 2)], "strictly convex"),
        ([(0, 0), (1, 0), (1, 1e-10), (0, 1e-10)], "ill-conditioned"),
    ],
)
def test_invalid_calibration(slot, field, corners, error):
    slot.calibration_points[field] = corners
    with pytest.raises(ValueError, match=error):
        Projection(slot)


def test_mapper_phone_and_margin(proj):
    mapper = proj.mapper
    phone_id = proj.slot.slot_id
    assert mapper.is_inside_phone_safe_zone(phone_id, 2, 100)
    assert not mapper.is_inside_phone_safe_zone(phone_id, 1, 100)
    assert not mapper.is_inside_phone_safe_zone(phone_id, -5, 100)
    with pytest.raises(CalibrationError, match="unknown phone"):
        mapper.mm_to_pixel("other", (10, 10))


def test_standard_swipe_durations(suite, proj):
    from loom_eval.suites.builder import build_cases

    standard_cases = build_cases(suite, proj.slot)
    assert len(standard_cases) == 28
    swipes = [a.intent for a in standard_cases if a.intent["type"] == "swipe"]
    assert [s["duration_ms"] for s in swipes] == [850, 850, 500, 500, 950, 950]
