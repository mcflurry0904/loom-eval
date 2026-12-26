from collections.abc import Iterable, Sequence
from html import escape
from pathlib import Path

from ..schemas import ActionRecord, Change, EvalReport
from . import svg_charts as charts

CSS = """
*{box-sizing:border-box}body{background:#FFFFFF;color:#111827;margin:auto;max-width:1120px;padding:30px 4%;font:14px/1.6 Consolas,'Microsoft YaHei',monospace;font-variant-numeric:tabular-nums}
h1,h2,h3{font-family:system-ui,sans-serif;line-height:1.3}h1{font-size:24px;margin:0 0 10px}h2{font-size:19px;margin:32px 0 12px;border-top:1px solid #E5E7EB;padding-top:18px}
header,.pair{display:flex;align-items:center;gap:28px}header{overflow-wrap:anywhere}header b{font-size:36px;padding:10px 18px}
small,p,th{color:#6B7280}b{display:inline-block;border-radius:4px;padding:1px 8px;background:#F3F4F6;color:#6B7280}
.PASS,.改善{background:#F0FDF4;color:#16A34A}.FAIL,.退化{background:#FEF2F2;color:#DC2626}.WARN{background:#FFFBEB;color:#D97706}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:13px}
th,td{text-align:right;border-bottom:1px solid #E5E7EB;padding:5px 10px}th{background:#F7F8FA;font-weight:500}
th:first-child,td:first-child{text-align:left}aside{background:#F7F8FA;padding:12px 18px;border-left:3px solid #2563EB;margin:16px 0}
.pair>div{flex:1;min-width:0}.screen{width:25%;max-height:560px;outline:1px solid #E5E7EB;margin:2px}
svg{display:block;width:100%;max-width:650px;margin:auto}text{fill:#6B7280;font-size:11px}
.profiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}figure{margin:0;padding:6px}figcaption{text-align:center;font-size:12px}
details{border-bottom:1px solid #E5E7EB}summary{cursor:pointer;padding:8px}pre{height:auto;max-height:300px;overflow:auto;font-size:12px;background:#F7F8FA;padding:12px}
@media(max-width:730px){header,.pair{display:block}.screen{width:auto;height:380px;margin:14px auto}header b{margin-bottom:12px}.profiles{grid-template-columns:1fr}}
@media print{body{padding:0}svg,figure,tr{break-inside:avoid}pre{display:none}}
"""
NAMES = {
    "grid_accuracy": "九宫格标定",
    "swipe_fidelity": "滑动保真度",
    "timing_solenoid": "时序与电磁铁",
    "touch_health": "触控健康",
}
FAILURE_NAMES = {
    "rejected_actions": "网关拒单",
    "error_actions": "动作执行错误",
    "burst_safety_violation": "连点安全拦截",
}


def fmt(x: object) -> str:
    if x is None:
        return "N/A"
    if isinstance(x, float):
        return f"{x:.3f}"
    return escape(str(x))


def badge(s: str) -> str:
    return f'<b class="{escape(s)}">{escape(s)}</b>'


def table(head: str, rows: Iterable[Sequence[object]], badges: bool = False) -> str:
    title = "".join(f"<th>{escape(h)}</th>" for h in head.split("|"))
    body = []
    for row in rows:
        cells = [fmt(v) for v in row]
        if badges:
            cells[-1] = badge(str(row[-1]))
        body.append("<tr><td>" + "</td><td>".join(cells) + "</td></tr>")
    return f'<div class="scroll"><table><thead><tr>{title}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def page(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>{escape(title)}</title><style>{CSS}</style><body>{body}</body></html>"""


def detail(a: ActionRecord) -> str:
    issue = a.anomalies or a.status != "completed"
    attrs = ' open class="FAIL"' if issue else ""
    text = " · ".join([a.trace_id, a.label, a.status, *a.anomalies])
    return f"<details{attrs}><summary>{escape(text)}</summary><pre>{escape(a.model_dump_json(indent=2))}</pre></details>"


def render_html(r: EvalReport) -> str:
    env = r.environment
    clock = env["clock_sync"]
    summary = r.summary
    body = f"""<header>{badge(r.overall_status)}<div><h1>Loom 保真度检验单</h1>
    {fmt(r.suite_name)} · {fmt(r.run_id)} · {fmt(r.created_at_iso)}<br>
    {fmt(env["rack_id"])} / {fmt(env["rack_driver"])} · {fmt(env["phone_id"])} · {fmt(env["profile"])} · {fmt(env["touch_source"])}<br>
    时钟偏移 {fmt(clock["offset_ms"])} ms · RTT {fmt(clock["rtt_median_ms"])} ms · 耗时 {fmt(summary["duration_sec"])} s<br>
    完成 {summary["completed_actions"]} / {summary.get("planned_actions", summary["total_actions"])}　拒单 {summary["rejected_actions"]}　错误 {summary.get("error_actions", 0)}　报警 {summary["hardware_alarms"]}</div></header>
    <h2>执行门禁　L4 vs L2</h2>"""
    failures = [
        f"{NAMES[c.module]} · {FAILURE_NAMES.get(c.metric, c.metric)}"
        for c in r.checks
        if c.status == "FAIL"
    ]
    if failures:
        body += '<aside class="FAIL">未通过　' + escape("、".join(failures)) + "</aside>"
    body += table(
        "模块|指标|实测|门禁|单位|结论",
        [(NAMES[c.module], c.metric, c.value, c.threshold, c.unit, c.status) for c in r.checks],
        True,
    )
    if r.recommendations:
        body += "<aside>" + "<br>".join(map(escape, r.recommendations)) + "</aside>"
    if "grid_accuracy" in r.modules:
        g = r.modules["grid_accuracy"]
        body += "<h2>九宫格标定</h2><p>灰十字 L1 意图　蓝圈 L2 理论　实点 L4 落点　红箭头为偏差向量 ×5</p>"
        body += '<div class="pair">' + charts.screen(r, True) + "<div>"
        body += table(
            "位置|Δu px|Δv px|误差 px|误差 mm",
            [
                (a.label, *a.metrics["delta_px"], a.metrics["error_px"], a.metrics["error_mm"])
                for a in r.actions
                if "error_px" in a.metrics
            ],
        )
        body += f"<p>L2 vs L1 拟人偏移仅供观察，均值 {fmt(g.get('mean_plan_error_mm'))} mm，最大 {fmt(g.get('max_plan_error_mm'))} mm。</p></div></div>"
    if "swipe_fidelity" in r.modules:
        swipes = [a for a in r.actions if "l2_velocity" in a.metrics]
        body += "<h2>滑动轨迹与速度剖面</h2><p>虚线 L1　蓝线 L2　L4 采样由慢至快为青、蓝、红。红叉标记断点。</p>"
        body += (
            '<div class="pair">'
            + charts.screen(r, False)
            + '<div><p>归一化时间 · 速度 mm/s　蓝线 L2　红线 L4</p><div class="profiles">'
        )
        for a in swipes:
            body += f"<figure><figcaption>{fmt(a.label)}</figcaption>{charts.velocity(a)}{fmt(a.metrics.get('velocity_note', ''))}</figure>"
        body += "</div></div></div>"
        fields = [
            "frechet_px",
            "frechet_mm",
            "mean_normal_px",
            "max_normal_px",
            "sample_rate_hz",
            "velocity_corr",
            "planned_max_arc_mm",
        ]
        body += table(
            "动作|Fréchet px|Fréchet mm|法向均值 px|最大 px|Hz|r|规划弧高 mm",
            [(a.label, *(a.metrics[k] for k in fields)) for a in swipes],
        )
    if "timing_solenoid" in r.modules:
        t = r.modules["timing_solenoid"]
        body += (
            "<h2>时序与电磁铁标定</h2><p>虚线为理想值，蓝线为实测回归。斜率 "
            + fmt(t.get("slope"))
            + "，截距 "
            + fmt(t.get("intercept_ms"))
            + " ms。</p>"
        )
        body += charts.timing(r)
        body += table(
            "梯度|L1 ms|L2 ms|L4 ms|偏差 ms",
            [
                (
                    a.label,
                    a.l1_intent["dwell_ms"],
                    a.dwell_ms,
                    a.metrics.get("observed_ms"),
                    a.metrics.get("dwell_error_ms"),
                )
                for a in r.actions
                if a.module == "timing_solenoid" and not a.burst
            ],
        )
        body += table(
            "连点成功率|安全拦截|最短间隔 ms|平均间隔 ms",
            [
                (
                    t["burst_success_rate"],
                    "是" if t["burst_safety_violation"] else "否",
                    t["burst_min_gap_ms"],
                    t["burst_mean_gap_ms"],
                )
            ],
        )
    body += "<h2>触控健康与动作明细</h2>"
    if "touch_health" in r.modules:
        health = r.modules["touch_health"]
        body += table(
            "漏点率|断触率|粘手率|接触面积 CV",
            [
                [
                    health[k]
                    for k in (
                        "miss_rate",
                        "split_touch_rate",
                        "stuck_touch_rate",
                        "contact_area_cv",
                    )
                ]
            ],
        )
    body += "".join(map(detail, r.actions))
    return page(r.run_id, body)


def write_html(report: EvalReport, path: Path) -> None:
    path.write_text(render_html(report), encoding="utf8")


def write_diff(old: EvalReport, new: EvalReport, changes: list[Change], path: Path) -> None:
    body = f"<h1>回归对比　{badge(old.overall_status)} → {badge(new.overall_status)}</h1><p>{fmt(old.run_id)} → {fmt(new.run_id)}</p>"
    body += table(
        "模块|指标|基准|本次|Δ|变化",
        [(NAMES[c.module], c.metric, c.old, c.new, c.delta, c.trend) for c in changes],
        True,
    )
    path.write_text(page("Loom 回归对比", body), encoding="utf8")
