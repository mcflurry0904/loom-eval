import asyncio
import json
import time
from math import cos, radians, sin
from unittest.mock import AsyncMock

import httpx
import pytest
from websockets.asyncio.server import serve

from loom_eval.gateway_client import GatewayClient
from loom_eval.runner import BenchmarkRunner
from loom_eval.schemas import RawTouchEvent
from loom_eval.sources.replay import ReplayTouchSource


def rig(cfg, suite, proj, fault="", events=None):
    source = ReplayTouchSource()
    cfg.runner.inter_action_quiet_ms = cfg.runner.post_action_settle_ms = 0
    suite.timing_solenoid.burst_inter_action_quiet_ms = 0
    traces = []
    # Rejected requests use the runner's wall clock for their attribution window.
    start_ms = time.time() * 1000

    async def mock(req):
        if req.url.path.endswith("/status"):
            return httpx.Response(
                200,
                json={"state": "alarm" if fault == "preflight" else "idle", "driver": "virtual"},
            )
        if req.url.path.endswith("/slots"):
            return httpx.Response(200, json={"slots": [proj.slot.model_dump()]})
        assert req.url.path == "/api/v1/racks/rack_01/actions"
        body = json.loads(req.content)
        intent = body["intent"]
        opts = body["options"]
        trace = req.headers["X-Loom-Trace-Id"]
        i = len(traces)
        assert (
            trace.startswith("tr_eval_") and trace.endswith(f"_{i + 1:03d}") and trace not in traces
        )
        traces.append(trace)
        assert opts["include_plan"] and not opts["dry_run"] and opts["profile"] == "human_default"
        if cfg.gateway.seed is None:
            assert "seed" not in opts
        else:
            assert opts["seed"] == cfg.gateway.seed + i
        if events:
            await events(trace)
        if fault == "malformed":
            return httpx.Response(
                200,
                json={
                    "trace_id": trace,
                    "status": "completed",
                    "timing": ["invalid"],
                    "plan_snapshot": {},
                },
            )
        if fault == "server":
            return httpx.Response(503, text="failure")
        if fault == "timeout":
            raise httpx.ReadTimeout("timeout")
        if fault == "invalid" and i == 9:
            return httpx.Response(400, json={"error": {"code": "INVALID_INTENT"}})
        if fault == "reject" and i == 27:
            return httpx.Response(422, json={"error": {"code": "SAFETY_VIOLATION"}})
        t = start_ms + 2000 * (i + 1)
        swipe = intent["type"] == "swipe"
        if swipe:
            x, y = intent["start_px"]
            u, v = intent["end_px"]
            steps = 40
            points = [
                (x + (u - x) * (j / steps) ** 2, y + (v - y) * (j / steps) ** 2)
                for j in range(steps + 1)
            ]
            dt = intent["duration_ms"] / steps
        else:
            x, y = intent["pixel_xy"]
            points = [(x + 4, y + 1)] * 2
            dt = intent["dwell_ms"] + 3
        segments = [
            {"kind": "rapid", "target_xy_mm": proj.pixel_to_mm(points[0])},
            {"kind": "z_down"},
        ]
        for point in points[1:]:
            segments.append(
                {
                    "kind": "linear" if swipe else "dwell",
                    "duration_ms": dt,
                    "target_xy_mm": proj.pixel_to_mm(point) if swipe else None,
                }
            )
        segments.append({"kind": "z_up"})

        def push(k, p, ms):
            x, y = p
            if fault == "shift":
                x += 35
            if fault == "rotate":
                r = radians(3)
                x, y = x * cos(r) - y * sin(r), x * sin(r) + y * cos(r)
            source.push(
                RawTouchEvent(
                    slot_id="phone_01",
                    action=k,
                    x_px=x,
                    y_px=y,
                    t_client_ms=ms,
                    t_host_ms=ms,
                    source="replay",
                )
            )

        for j, p in enumerate(points):
            k = "down" if j == 0 else "up" if j == len(points) - 1 else "move"
            if fault == "miss" and i == 0 or fault == "stuck" and k == "up" and i == 1:
                continue
            push(k, p, t + j * dt + (40 if fault == "lag" and k == "up" and not swipe else 0))
        end = t + dt * (len(points) - 1)
        if fault == "split" and i % 5 == 0:
            push("down", points[-1], end + 20)
            push("up", points[-1], end + 30)
        return httpx.Response(
            200,
            json={
                "trace_id": trace,
                "status": "completed",
                "timing": {"accepted_at_ms": t, "finished_at_ms": end + 50},
                "execution": {"gcode_lines_sent": 1},
                "gcode_lines": ["G0"],
                "plan_snapshot": {
                    "segments": segments,
                    "estimated_total_ms": dt * (len(points) - 1),
                },
                "extra": 1,
            },
        )

    gw = GatewayClient(cfg.gateway, transport=httpx.MockTransport(mock), subscribe=bool(events))
    return BenchmarkRunner(cfg, suite, source, gw)


async def test_normal(cfg, suite, proj):
    report = await rig(cfg, suite, proj).run()
    assert report.overall_status == "PASS"
    assert report.summary["completed_actions"] == 28
    assert len(report.checks) == 17 and report.checks[-1].status == "N/A"
    assert report.modules["grid_accuracy"]["mean_plan_error_mm"] > 0
    assert report.modules["timing_solenoid"]["burst_success_rate"] == 1


@pytest.mark.parametrize(
    ("fault", "module", "metric", "value"),
    [
        ("shift", "grid_accuracy", "rms_px", 35),
        ("rotate", "grid_accuracy", "estimated_rotation_deg", 3),
        ("stuck", "touch_health", "stuck_touch_rate", 1 / 28),
        ("miss", "touch_health", "miss_rate", 1 / 28),
        ("split", "touch_health", "split_touch_rate", 6 / 28),
        ("lag", "timing_solenoid", "net_contact_bias_ms", 40),
    ],
)
async def test_injection(cfg, suite, proj, fault, module, metric, value):
    r = await rig(cfg, suite, proj, fault).run()
    assert r.overall_status == "FAIL"
    assert r.modules[module][metric] == pytest.approx(value)
    assert any(c.module == module and c.status == "FAIL" for c in r.checks)


@pytest.mark.parametrize(
    "fault", ["server", "timeout", "reject", "invalid", "preflight", "malformed"]
)
async def test_errors(cfg, suite, proj, fault):
    cfg.gateway.seed = None
    runner = rig(cfg, suite, proj, fault)
    if fault == "preflight":
        with pytest.raises(RuntimeError, match="alarm"):
            await runner.run()
        assert not runner.gateway.sent
        return
    r = await runner.run()
    assert r.overall_status == "FAIL"
    failed = {c.metric: c.value for c in r.checks if c.status == "FAIL"}
    if fault in ("invalid", "reject"):
        assert r.summary["rejected_actions"] == failed["rejected_actions"] == 1
        assert r.modules["touch_health"]["samples"] == 27
        assert r.modules["touch_health"]["status"] == "FAIL"
    else:
        assert failed["error_actions"] == r.summary["error_actions"] == len(r.actions) == 1
    if fault == "invalid":
        assert len(r.actions) == 28 and r.actions[9].status == "rejected"
        assert r.actions[9].error["http_status"] == 400
        assert failed == {"rejected_actions": 1}
    elif fault == "reject":
        assert r.actions[-1].error["http_status"] == 422
        assert r.modules["timing_solenoid"]["burst_safety_violation"]
        assert r.modules["timing_solenoid"]["status"] == "FAIL"
        assert failed["burst_safety_violation"] == 1


async def test_gateway_cleanup_after_socket_error(cfg):
    async with asyncio.timeout(2):
        async with GatewayClient(cfg.gateway, subscribe=False) as gw:
            gw.ws = AsyncMock()
            gw.ws.close.side_effect = OSError
            gw.reader = asyncio.create_task(asyncio.Event().wait())
            await asyncio.sleep(0)
    gw.ws.close.assert_awaited_once()
    assert gw.reader.cancelled() and gw.http.is_closed


async def test_alarm(cfg, suite, proj, unused_tcp_port):
    cfg.gateway.base_url = f"http://127.0.0.1:{unused_tcp_port}"
    queue = asyncio.Queue()

    async def handler(ws):
        assert ws.request.path == "/ws/v1/racks/rack_01/events"
        trace = await queue.get()
        for kind in ["action.accepted", "hardware.alarm"]:
            await ws.send(json.dumps({"type": kind, "trace_id": trace}))
        await ws.wait_closed()

    async def publish(trace):
        await queue.put(trace)
        async with asyncio.timeout(2):
            while not runner.gateway.alarms:
                await asyncio.sleep(0.01)

    async with serve(handler, "127.0.0.1", unused_tcp_port):
        runner = rig(cfg, suite, proj, events=publish)
        r = await runner.run()
    assert r.overall_status == "FAIL" and r.summary["hardware_alarms"] == len(r.actions) == 1
    assert len(r.actions[0].events) == 2
