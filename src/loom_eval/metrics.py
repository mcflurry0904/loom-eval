import itertools
from collections import Counter
from math import atan2, degrees, dist
from statistics import fmean

import numpy as np
from numpy.typing import NDArray

from .config import SuiteConfig, Thresholds, TimingLimits
from .projection import Projection
from .schemas import ActionRecord, Check, Data, Evaluation, Point, TouchStroke

Array = NDArray[np.float64]


def _densify(points: list[Point], max_step: float) -> list[Point]:
    """Bisect long edges into equal steps, retaining every original corner."""
    dense = points[:1]
    for start, end in itertools.pairwise(points):
        length = dist(start, end)
        count = 1
        while length > max_step * count:
            count *= 2
        x, y = start
        dx, dy = (end[0] - x) / count, (end[1] - y) / count
        dense.extend((x + i * dx, y + i * dy) for i in range(1, count))
        dense.append(end)
    return dense


def frechet(p: list[Point], q: list[Point], max_step: float = 8.0) -> float:
    if max_step <= 0:
        raise ValueError("max_step must be positive")
    # Discrete matching penalizes gaps on either side. Keep interpolation local
    # to this geometry metric so measured sample counts and timing stay raw.
    p = _densify(p, max_step)
    q = _densify(q, max_step)
    # Keep just the previous row and the current row.
    prev = [0.0] + [float("inf")] * len(q)
    for point in p:
        row = [float("inf")]
        for j, target in enumerate(q):
            row.append(max(dist(point, target), min(row[-1], prev[j], prev[j + 1])))
        prev = row
    return prev[-1]


def normals(p: list[Point], q: list[Point]) -> Array:
    path = np.asarray(p, dtype=float)
    v = np.diff(path, axis=0)
    offsets = np.asarray(q)[:, None, :] - path[:-1]
    fractions = (offsets * v).sum(axis=-1) / np.maximum((v * v).sum(axis=-1), 1e-20)
    residual = offsets - np.clip(fractions, 0, 1)[:, :, None] * v
    return np.asarray(np.linalg.norm(residual, axis=-1).min(axis=1), dtype=float)


def velocity(points: list[Point], times: list[float], minimum: float = 1.0) -> Array:
    t = np.asarray(times, dtype=float) - times[0]
    dt = np.diff(t)
    valid = (dt >= minimum) & (dt > 0)
    if not valid.any():
        return np.zeros(20)
    mid = ((t[1:] + t[:-1]) / 2)[valid] / t[-1]
    speed = np.linalg.norm(np.diff(points, axis=0), axis=1)[valid] * 1000 / dt[valid]
    return np.asarray(np.interp(np.linspace(0, 1, 20), mid, speed), dtype=float)


def swipe(a: ActionRecord, s: TouchStroke, proj: Projection) -> None:
    px = [e.point for e in s.events]
    mm = list(map(proj.pixel_to_mm, px))
    m = a.metrics
    for name, p, q, step in (("px", a.l2_projected_px, px, 8.0), ("mm", a.l2_mm, mm, 0.5)):
        d = normals(p, q)
        m[f"frechet_{name}"] = frechet(p, q, step)
        m[f"mean_normal_{name}"] = float(d.mean())
        m[f"max_normal_{name}"] = float(np.max(d))
    line = [proj.pixel_to_mm(a.l1_intent[k]) for k in ("start_px", "end_px")]
    m["planned_max_arc_mm"] = float(np.max(normals(line, a.l2_mm)))
    m["point_count"] = len(px)
    m["sample_rate_hz"] = (len(px) - 1) * 1000 / max(s.duration, 1.0)
    v = velocity(a.contact_mm or a.l2_mm, a.contact_time_ms or a.l2_time_ms, 0)
    m["planned_jitter_ms"] = (a.contact_time_ms or a.l2_time_ms)[-1] - a.l1_intent.get(
        "duration_ms", 0
    )
    w = velocity(mm, [e.t_host_ms for e in s.events])
    m.update(l2_velocity=v.tolist(), l4_velocity=w.tolist())
    if min(v.std(), w.std()) < 1e-8:
        m.update(velocity_corr=0.0, velocity_note="速度方差接近零或采样不足")
    else:
        m["velocity_corr"] = float(np.corrcoef(v, w)[0, 1])


def grid(rows: list[ActionRecord], proj: Projection) -> Data:
    result: Data = {"samples": len(rows)}
    if not rows:
        return result
    for unit in ("px", "mm"):
        p = np.array([a.l2_projected_px[0] if unit == "px" else a.l2_mm[0] for a in rows])
        q = np.array([s.events[0].point for a in rows if (s := a.main)])
        if unit == "mm":
            q = np.array([proj.pixel_to_mm((x, y)) for x, y in q])
        delta = q - p
        errors = np.linalg.norm(delta, axis=1)
        for a, e, d in zip(rows, errors, delta, strict=True):
            a.metrics[f"error_{unit}"] = float(e)
            a.metrics[f"delta_{unit}"] = d.tolist()
        result[f"bias_{unit}"] = delta.mean(axis=0).tolist()
        result[f"rms_{unit}"] = float(np.sqrt(np.mean(errors**2)))
        result[f"max_{unit}"] = float(errors.max())
        if unit == "px":
            # Optimal planar rotation after removing translation.
            x, y = (p - p.mean(axis=0)).T
            u, v = (q - q.mean(axis=0)).T
            result["estimated_rotation_deg"] = degrees(atan2(x @ v - y @ u, x @ u + y @ v))
    for a in rows:
        a.metrics["plan_error_mm"] = dist(a.l2_mm[0], proj.pixel_to_mm(a.l1_intent["pixel_xy"]))
    planned = [a.metrics["plan_error_mm"] for a in rows]
    result.update(mean_plan_error_mm=fmean(planned), max_plan_error_mm=max(planned))
    return result


def timing(actions: list[ActionRecord], tips: list[str], limits: TimingLimits) -> Data:
    gradient = []
    bursts = [a for a in actions if a.burst]
    closed = []
    for a in actions:
        s = a.main
        if a.status != "completed" or not s or s.events[-1].action != "up":
            continue
        a.metrics.update(
            observed_ms=s.duration,
            dwell_error_ms=s.duration - a.dwell_ms,
            planned_jitter_ms=a.dwell_ms - a.l1_intent["dwell_ms"],
        )
        if a.burst:
            closed.append(s)
        else:
            gradient.append((a.dwell_ms, s.duration))
    gaps = [b.events[0].t_host_ms - a.events[-1].t_host_ms for a, b in itertools.pairwise(closed)]
    result: Data = {
        "samples": len(gradient),
        "burst_success_rate": len(closed) / len(bursts) if bursts else None,
        "burst_safety_violation": any("SAFETY_VIOLATION" in str(a.error) for a in bursts),
        "burst_min_gap_ms": min(gaps, default=None),
        "burst_mean_gap_ms": fmean(gaps) if gaps else None,
    }
    if gradient:
        req, obs = np.array(gradient).T
        result.update(
            mean_dwell_bias_ms=float((obs - req).mean()),
            dwell_rmse_ms=float(np.sqrt(np.mean((obs - req) ** 2))),
        )
        if np.ptp(req) > 1e-8:
            slope, bias = map(float, np.polyfit(req, obs, 1))
            result.update(slope=slope, intercept_ms=bias, net_contact_bias_ms=bias)
            if not limits.slope_min <= slope <= limits.slope_max:
                tips.append(
                    f"时序斜率 {slope:.3f} 超限，截距 {bias:+.1f} ms。请先核查仿真时基、采样和固件定时，再复测。暂勿据此调整 engage_delay_ms。"
                )
            elif abs(bias) > 5:
                direction = "调低" if bias > 0 else "调高"
                tips.append(
                    f"接触净偏置 {bias:+.1f} ms，建议检查 machine.yaml，{direction} engage_delay_ms 约 {abs(bias):.1f} ms，并用高速录像核实 release_delay_ms。"
                )
    return result


def _contact_area(major: float | None, minor: float | None) -> float:
    if major is not None and major > 0 and minor is not None and minor > 0:
        return major * minor
    return max(major or 0.0, minor or 0.0, 0.0)


def health(actions: list[ActionRecord], area: bool) -> Data:
    n = len(actions)
    result: Data = {"samples": n, "contact_area_cv": None}
    for anomaly, name in (
        ("missed", "miss_rate"),
        ("split", "split_touch_rate"),
        ("stuck", "stuck_touch_rate"),
    ):
        result[name] = sum(anomaly in a.anomalies for a in actions) / n if n else None
    if area:
        valid = [
            size
            for a in actions
            for s in a.l4_strokes
            for e in s.events
            if (size := _contact_area(e.touch_major, e.touch_minor)) > 0
        ]
        if valid:
            result["contact_area_cv"] = float(np.std(valid) / np.mean(valid))
    return result


def _failure(module: str, metric: str, count: int) -> Check:
    return Check(
        module=module, metric=metric, value=count, threshold="== 0", unit="", status="FAIL"
    )


def evaluate(
    actions: list[ActionRecord],
    proj: Projection,
    suite: SuiteConfig,
    limits: Thresholds,
    area: bool = False,
    alarms: int = 0,
) -> Evaluation:
    out = Evaluation()
    completed = [a for a in actions if a.status == "completed"]
    # Execution failures apply even when the optional touch metrics are disabled.
    failures = Counter(a.status for a in actions if a.status != "completed")
    for status, count in failures.items():
        out.checks.append(_failure("touch_health", f"{status}_actions", count))
    for module, bounds in limits.model_dump().items():
        if not getattr(suite, module).enabled:
            continue
        rows = [a for a in completed if a.module == module and a.main]
        if module == "grid_accuracy":
            data = grid(rows, proj)
            if rows:
                u, v = data["bias_px"]
                angle = data["estimated_rotation_deg"]
                out.recommendations.append(
                    f"系统偏移 ({u:+.2f}, {v:+.2f}) px，残余旋转 {angle:+.3f}°。偏差超限时检查手机定位与四点标定。"
                )
        elif module == "swipe_fidelity":
            for a in rows:
                if a.main:
                    swipe(a, a.main, proj)
            data = {"samples": len(rows)}
            # Gate the worst swipe for each criterion.
            for key in bounds:
                metric = key[4:]
                fn = min if key.startswith("min_") else max
                data[metric] = fn((a.metrics[metric] for a in rows), default=None)
        elif module == "timing_solenoid":
            data = timing(
                [a for a in actions if a.module == module],
                out.recommendations,
                limits.timing_solenoid,
            )
            if data["burst_safety_violation"]:
                out.checks.append(_failure(module, "burst_safety_violation", 1))
        else:
            data = health(completed, area)
        out.modules[module] = data
        for key, bound in bounds.items():
            lower = key.startswith("min_") or key == "slope_min"
            name = (
                "slope"
                if key.startswith("slope_")
                else key[4:]
                .replace("single_error", "max")
                .replace("abs_dwell_bias", "mean_dwell_bias")
            )
            value = data.get(name)
            unit = name.split("_")[-1]
            if name == "slope":
                if key == "slope_max":
                    continue
                hi = bounds["slope_max"]
                threshold = f"{bound} ≤ a ≤ {hi}"
                ok = value is not None and bound <= value <= hi
            else:
                absolute = name == "mean_dwell_bias_ms"
                threshold = ("|x| " if absolute else "") + (">=" if lower else "<=") + f" {bound}"
                ok = value is not None and (value >= bound if lower else abs(value) <= bound)
            check = Check(
                module=module,
                metric=name,
                value=value,
                threshold=threshold,
                unit=unit if unit in ("px", "mm", "ms", "hz") else "",
                status="PASS" if ok else "FAIL",
            )
            if name == "contact_area_cv" and value is None:
                check.status = "N/A"
            out.checks.append(check)
        data["status"] = (
            "FAIL" if any(c.module == module and c.status == "FAIL" for c in out.checks) else "PASS"
        )
    if alarms or any(c.status == "FAIL" for c in out.checks):
        out.overall_status = "FAIL"
    return out
