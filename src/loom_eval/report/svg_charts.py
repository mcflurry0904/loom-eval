from itertools import pairwise
from math import dist

from ..schemas import ActionRecord, EvalReport, Point

BLUE = "#2563EB"
RED = "#DC2626"
GREY = "#9CA3AF"


def line(points: list[Point], color: str, dash: bool = False) -> str:
    coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    pattern = ' stroke-dasharray="6 4"' if dash else ""
    return f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="1.8" vector-effect="non-scaling-stroke"{pattern}/>'


def dot(x: float, y: float, r: float, color: str) -> str:
    return f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" fill="{color}"/>'


def speed_color(ratio: float) -> str:
    a, b, t = (
        ((13, 148, 136), (37, 99, 235), ratio * 2)
        if ratio < 0.5
        else ((37, 99, 235), (220, 38, 38), ratio * 2 - 1)
    )
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b, strict=True))


def screen(report: EvalReport, grid: bool) -> str:
    env = report.environment
    w, h = env["screen_resolution"]
    size = min(w, h) / 100
    name = "grid_accuracy" if grid else "swipe_fidelity"
    items = [f'<svg role="img" aria-label="{name}" viewBox="0 0 {w} {h}" class="screen">']
    if grid:
        items.append(
            '<defs><marker id="arrow" orient="auto" markerWidth="5" markerHeight="5" refX="4" refY="2.5"><path d="M0 0L5 2.5L0 5Z" fill="#DC2626"/></marker></defs>'
        )
        corners = env["calibration_points"]["physical_mm"]
        dx = env["safe_margin_mm"] * w / dist(corners[0], corners[1])
        dy = env["safe_margin_mm"] * h / dist(corners[1], corners[2])
        items.append(
            f'<rect x="{dx}" y="{dy}" width="{max(w - 2 * dx, 0)}" height="{max(h - 2 * dy, 0)}" fill="none" stroke="{GREY}" stroke-width="{size / 3}" stroke-dasharray="{size}"/>'
        )
    for a in report.actions:
        if a.module != name:
            continue
        if grid:
            x, y = a.l1_intent["pixel_xy"]
            r = 3.5 * size
            items.append(
                line([(x - r, y), (x + r, y)], GREY) + line([(x, y - r), (x, y + r)], GREY)
            )
            if not a.l2_projected_px:
                continue
            u, v = a.l2_projected_px[0]
            items.append(
                f'<circle cx="{u}" cy="{v}" r="{size * 2}" fill="none" stroke="{BLUE}" stroke-width="{size / 2}"/>'
            )
            if a.main:
                x, y = a.main.events[0].point
                if dist((x, y), (u, v)) > 0.001:
                    items.append(
                        f'<line x1="{u}" y1="{v}" x2="{u + 5 * (x - u)}" y2="{v + 5 * (y - v)}" stroke="{RED}" stroke-width="{size / 2}" marker-end="url(#arrow)"/>'
                    )
                items.append(dot(x, y, size, RED if a.anomalies else "#16A34A"))
        else:
            items.append(line([a.l1_intent["start_px"], a.l1_intent["end_px"]], GREY, True))
            items.append(line(a.l2_projected_px, BLUE))
            for i, s in enumerate(a.l4_strokes):
                speeds = [0.0] + [
                    dist(a1.point, a2.point) / max(1, a2.t_host_ms - a1.t_host_ms)
                    for a1, a2 in pairwise(s.events)
                ]
                peak = max(max(speeds), 1e-6)
                for e, speed in zip(s.events, speeds, strict=True):
                    items.append(dot(*e.point, size * 0.86, speed_color(speed / peak)))
                if i or s.events[-1].action != "up":
                    x, y = s.events[0 if i else -1].point
                    r = size * 3
                    items.append(
                        line([(x - r, y - r), (x + r, y + r)], RED)
                        + line([(x - r, y + r), (x + r, y - r)], RED)
                    )
    return "".join(items) + "</svg>"


def velocity(a: ActionRecord) -> str:
    v, w = a.metrics["l2_velocity"], a.metrics["l4_velocity"]
    peak = max(*v, *w, 1)
    svg = '<svg role="img" aria-label="velocity" viewBox="0 0 310 108">'
    svg += line([(30, 8), (30, 87), (300, 87)], GREY)
    for series, color in ((v, BLUE), (w, RED)):
        svg += line([(30 + 270 * i / 19, 87 - 74 * y / peak) for i, y in enumerate(series)], color)
    return (
        svg
        + f'<text x="26" y="12" text-anchor="end">{peak:.0f}</text><text x="26" y="102">0</text><text x="272" y="102">100%</text></svg>'
    )


def timing(report: EvalReport) -> str:
    data = report.modules["timing_solenoid"]
    points = [
        (a.dwell_ms, a.metrics["observed_ms"])
        for a in report.actions
        if not a.burst and "observed_ms" in a.metrics
    ]
    upper = max([100.0, *(max(p) for p in points)]) * 1.1

    def xy(x: float, y: float) -> Point:
        return 62 + x / upper * 460, 218 - y / upper * 194

    svg = '<svg role="img" aria-label="timing_solenoid" viewBox="0 0 560 270">'
    svg += line([xy(0, upper), xy(0, 0), xy(upper, 0)], GREY)
    for i in range(6):
        value = upper * i / 5
        x, y = xy(value, value)
        svg += f'<text x="{x}" y="235" text-anchor="middle">{value:.0f}</text><text x="54" y="{y + 4}" text-anchor="end">{value:.0f}</text>'
    svg += line([xy(0, 0), xy(upper, upper)], GREY, True)
    if "slope" in data:
        svg += '<defs><clipPath id="fit"><rect x="62" y="24" width="460" height="194"/></clipPath></defs><g clip-path="url(#fit)">'
        svg += line([xy(x, x * data["slope"] + data["intercept_ms"]) for x in (0.0, upper)], BLUE)
        svg += "</g>"
    for p in points:
        svg += dot(*xy(*p), 3.6, "#0D9488")
    return (
        svg
        + '<text x="235" y="257">L2 规划停留 (ms)</text><text transform="translate(16 175) rotate(-90)">L4 实测接触 (ms)</text></svg>'
    )
