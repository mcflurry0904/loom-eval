import pytest

from loom_eval.config import (
    Web,
    load_config,
    load_suite,
    resolve_eval_config_path,
    resolve_suite_path,
)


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


def test_standard_swipe_durations(suite, proj):
    from loom_eval.suites.builder import build_cases

    standard_cases = build_cases(suite, proj.slot)
    assert len(standard_cases) == 28
    swipes = [a.intent for a in standard_cases if a.intent["type"] == "swipe"]
    assert [s["duration_ms"] for s in swipes] == [850, 850, 500, 500, 950, 950]
