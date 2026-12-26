import numpy as np
import pytest

from loom_eval.attribution import attribute
from loom_eval.metrics import evaluate
from loom_eval.schemas import ActionRecord, RawTouchEvent


def action(module, p, q, duration=80, lag=0, kinds=None):
    a = ActionRecord(
        module=module,
        label="test",
        status="completed",
        trace_id="t",
        l1_intent={"pixel_xy": [10, 10], "start_px": p[0], "end_px": p[-1], "dwell_ms": 10},
        l2_projected_px=p,
        l2_mm=np.array(p) / 10,
        l2_time_ms=np.arange(len(p)) * 20,
        dwell_ms=duration,
    )
    kinds = kinds or ["down"] + ["move"] * (len(q) - 2) + ["up"]
    attribute(
        a,
        [
            RawTouchEvent(
                slot_id="p",
                action=k,
                x_px=x,
                y_px=y,
                t_client_ms=i,
                t_host_ms=i * (duration + lag) / (len(q) - 1),
                source="replay",
                touch_major=i + 1,
            )
            for i, (k, (x, y)) in enumerate(zip(kinds, q, strict=True))
        ],
    )
    return a


@pytest.mark.parametrize("angle", [0, 3])
def test_grid(angle, proj, cfg, suite):
    suite.swipe_fidelity.enabled = suite.timing_solenoid.enabled = False
    cfg.thresholds.grid_accuracy.max_rms_px = 10
    t = np.deg2rad(angle)
    points = np.array([[100, 200], [500, 500], [900, 2100]])
    moved = points @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + [10, -6]

    def score(q):
        return evaluate(
            [action("grid_accuracy", [x], [y, y]) for x, y in zip(points, q, strict=True)],
            proj,
            suite,
            cfg.thresholds,
        )

    result = score(moved)
    m = result.modules["grid_accuracy"]
    assert m["estimated_rotation_deg"] == pytest.approx(angle)
    if not angle:
        assert m["bias_px"] == pytest.approx([10, -6])
        assert m["rms_mm"] == pytest.approx(np.sqrt(136) / 10)
    assert result.overall_status == "FAIL"
    assert score(points).overall_status == "PASS" and m["mean_plan_error_mm"] > 20


@pytest.mark.parametrize("lag", [22, -35])
def test_timing(lag, proj, cfg, suite):
    suite.grid_accuracy.enabled = suite.swipe_fidelity.enabled = False
    cfg.thresholds.timing_solenoid.max_abs_dwell_bias_ms = 20
    rows = [action("timing_solenoid", [(0, 0)], [(0, 0)] * 2, d, lag) for d in (50, 85, 150, 300)]
    result = evaluate(rows, proj, suite, cfg.thresholds)
    m = result.modules["timing_solenoid"]
    assert m["slope"] == pytest.approx(1) and m["intercept_ms"] == pytest.approx(lag)
    assert result.overall_status == "FAIL" and "engage_delay_ms" in result.recommendations[0]


def test_sparse_swipe_midpoints(proj, cfg, suite):
    suite.grid_accuracy.enabled = suite.timing_solenoid.enabled = False
    plan = [(0, 0), (40, 0), (40, 40)]
    samples = [(0, 0), (20, 0), (40, 0), (40, 20), (40, 40)]
    a = action("swipe_fidelity", plan, samples)
    evaluate([a], proj, suite, cfg.thresholds)
    assert a.metrics["frechet_px"] == pytest.approx(0, abs=1e-8)
    assert a.metrics["frechet_mm"] == pytest.approx(0, abs=1e-8)
    assert a.l2_projected_px == plan
    assert a.metrics["point_count"] == len(samples)
    assert a.metrics["sample_rate_hz"] == 50


def test_swipe(proj, cfg, suite):
    suite.grid_accuracy.enabled = suite.timing_solenoid.enabled = False
    p = [(0, 0), (10, 10), (100, 90), (190, 10), (200, 0)]
    for q, expected in [(p, "PASS"), ([(i * 50, 0) for i in range(5)], "FAIL")]:
        a = action("swipe_fidelity", p, q)
        result = evaluate([a], proj, suite, cfg.thresholds)
        assert result.overall_status == expected
        assert a.metrics["velocity_corr"] == pytest.approx(int(q == p))
        assert a.metrics["frechet_px"] == (0 if q == p else 90)


@pytest.mark.parametrize("kinds", ["down up down up", "down move"])
def test_health(kinds, proj, cfg, suite):
    suite.swipe_fidelity.enabled = suite.timing_solenoid.enabled = False
    a = action("grid_accuracy", [(0, 0)], [(0, 0)] * len(kinds.split()), kinds=kinds.split())
    result = evaluate([a], proj, suite, cfg.thresholds, True)
    assert result.overall_status == "FAIL"
    assert result.modules["touch_health"]["contact_area_cv"] > 0
    assert any(
        c.metric in ("stuck_touch_rate", "split_touch_rate") and c.value == 1 for c in result.checks
    )
    assert evaluate([], proj, suite, cfg.thresholds).overall_status == "FAIL"


def test_clock_scaling(proj, cfg, suite):
    suite.grid_accuracy.enabled = suite.swipe_fidelity.enabled = False
    rows = [
        action("timing_solenoid", [(0, 0)], [(0, 0)] * 2, d, d + 12) for d in (50, 85, 150, 300)
    ]
    result = evaluate(rows, proj, suite, cfg.thresholds)
    assert result.modules["timing_solenoid"]["slope"] == pytest.approx(2)
    assert result.modules["timing_solenoid"]["status"] == "FAIL"
    assert "暂勿" in result.recommendations[0]


def test_rejected_without_health_module(proj, cfg, suite):
    suite.swipe_fidelity.enabled = suite.timing_solenoid.enabled = False
    suite.touch_health.enabled = False
    good = action("grid_accuracy", [(0, 0)], [(0, 0)] * 2)
    rejected = good.model_copy(update={"status": "rejected", "l4_strokes": []})
    result = evaluate([good, rejected], proj, suite, cfg.thresholds)
    assert result.modules["grid_accuracy"]["status"] == "PASS"
    assert result.overall_status == "FAIL"
    assert any(c.metric == "rejected_actions" and c.status == "FAIL" for c in result.checks)


def test_burst_safety_independent_of_status(proj, cfg, suite):
    suite.grid_accuracy.enabled = suite.swipe_fidelity.enabled = False
    rows = [action("timing_solenoid", [(0, 0)], [(0, 0)] * 2, d) for d in (50, 150, 60)]
    rows[-1].burst = True
    assert evaluate(rows, proj, suite, cfg.thresholds).overall_status == "PASS"
    rows[-1].error = {"code": "SAFETY_VIOLATION"}
    result = evaluate(rows, proj, suite, cfg.thresholds)
    assert result.overall_status == result.modules["timing_solenoid"]["status"] == "FAIL"
    assert [c.metric for c in result.checks if c.status == "FAIL"] == ["burst_safety_violation"]


@pytest.mark.parametrize(
    ("axes", "expected_cv", "status"),
    [
        ([(10, 2), (10, 6)], 0.5, "FAIL"),
        ([(2, 3), (3, 2)], 0.0, "PASS"),
        ([(None, 2), (6, 0), (-1, None)], 0.5, "FAIL"),
        ([(0, 0), (None, -1)], None, "N/A"),
    ],
)
def test_contact_area_cv(axes, expected_cv, status, proj, cfg, suite):
    suite.swipe_fidelity.enabled = suite.timing_solenoid.enabled = False
    a = action("grid_accuracy", [(0, 0)], [(0, 0)] * len(axes))
    for event, (major, minor) in zip(a.main.events, axes, strict=True):
        event.touch_major, event.touch_minor = major, minor
    result = evaluate([a], proj, suite, cfg.thresholds, area=True)
    assert result.modules["touch_health"]["contact_area_cv"] == expected_cv
    check = next(c for c in result.checks if c.metric == "contact_area_cv")
    assert check.status == status
