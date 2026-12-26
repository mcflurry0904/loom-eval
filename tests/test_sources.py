import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from loom_eval.config import Virtual, Web
from loom_eval.sources.virtual_stage import VirtualStageTouchSource
from loom_eval.sources.web_target import WebTargetTouchSource


@pytest.mark.parametrize("channel", ["mock_phone", "stage"])
async def test_virtual(channel, unused_tcp_port):
    slot = "p/1 ?#"

    async def handler(ws):
        stage = channel == "stage"
        assert ws.request.path == ("/ws/stage" if stage else "/ws/mock-phone/p%2F1%20%3F%23")
        await ws.send(bytes(20))
        await ws.send(
            json.dumps(
                {"type": "mock_phone_touch", "slot_id": "other", "action": "down", "u": 1, "v": 2}
            )
        )
        base = {"type": "mock_phone_touch", "slot_id": slot} if stage else {"type": "touch"}
        await ws.send(
            json.dumps({**base, "action": "down", "u": 1, "v": 2, "pointer_id": 3, "ts_ms": 0})
        )
        await ws.send(json.dumps({**base, "phase": "up", "x": 3, "y": 4, "ts_ms": 10}))
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", unused_tcp_port):
        src = VirtualStageTouchSource(
            Virtual(daemon_base_url=f"http://127.0.0.1:{unused_tcp_port}", channel=channel), slot
        )
        await src.connect()
        try:
            async with asyncio.timeout(2):
                while len(src.pending) < 2:
                    await asyncio.sleep(0.01)
            a, b = src.drain_events(slot, 0, 1e15)
            assert a.point == (1, 2) and a.pointer_id == 3
            assert a.t_client_ms == a.t_host_ms == 0
            assert b.t_client_ms == b.t_host_ms == 10
            assert (await src.sync_clock()).offset_ms == 0
        finally:
            await src.disconnect()


async def test_virtual_disconnect_before_connect():
    src = VirtualStageTouchSource(Virtual(), "p")
    await src.disconnect()
    await src.disconnect()


async def test_virtual_connection_lost():
    src = VirtualStageTouchSource(Virtual(), "p")
    src.ws = MagicMock()
    src.ws.__aiter__.side_effect = OSError
    src.ws.close = AsyncMock(side_effect=OSError)
    await src._read()
    assert src.lost
    await src.disconnect()


def test_virtual_capture_time_controls_attribution(monkeypatch):
    monkeypatch.setattr("loom_eval.sources.virtual_stage.time.time", lambda: 5.0)
    src = VirtualStageTouchSource(Virtual(), "p")
    touch = {"type": "touch", "action": "down", "u": 10, "v": 20}
    src._parse({**touch, "ts_ms": 1234.5, "timestamp_ms": 4000})
    src._parse({**touch, "action": "up"})
    [down] = src.drain_events("p", 1200, 1250)
    [up] = src.drain_events("p", 4900, 5100)
    assert down.t_host_ms == down.t_client_ms == 1234.5
    assert up.t_host_ms == up.t_client_ms == 5000


async def test_web(unused_tcp_port):
    src = WebTargetTouchSource(Web(host="127.0.0.1", port=unused_tcp_port), "p", (120, 300))
    await src.connect()
    url = f"127.0.0.1:{unused_tcp_port}"
    try:
        async with httpx.AsyncClient(base_url="http://" + url, trust_env=False) as http:
            page = await http.get("/target?slot=p")
            asset = await http.get("/target/assets/target.js")
            assert page.headers["cache-control"] == asset.headers["cache-control"] == "no-store"
            assert "canvas" in page.text
            script = asset.text
            assert "getCoalescedEvents" in script and "__LOOM_NATIVE_TOUCH__" in script
            assert "canvas.getBoundingClientRect()" in script
            assert "p.clientX - rect.left" in script and "p.clientY - rect.top" in script
            assert "ws.readyState === WebSocket.OPEN" in script
            assert "active.set(e.pointerId, {anchor: now(), downStamp: e.timeStamp}" in script
            assert "anchor + (p.timeStamp - downStamp)" in script
            async with connect("ws://" + url + "/ws/target/p") as ws:
                await ws.send(json.dumps({"type": "hello", "slot_id": "p", "screen_px": [1, 2]}))
                assert json.loads(await ws.recv())["screen_px"] == [120, 300]
                for i in range(5):
                    msg = json.loads(await ws.recv())
                    assert msg["seq"] == i + 1
                    t = msg["t1_host_ms"] + 300
                    await ws.send(
                        json.dumps(
                            {**msg, "type": "sync_pong", "t2_client_ms": t, "t3_client_ms": t}
                        )
                    )
                assert json.loads(await ws.recv())["type"] == "sync_ready"
                clock = await src.sync_clock()
                assert clock.rounds == 5 and abs(clock.offset_ms - 300) < 10
                assert (await http.get("/api/target/status")).json()["synced"]
                await ws.send(
                    json.dumps(
                        {
                            "type": "touch_batch",
                            "slot_id": "p",
                            "events": [
                                {
                                    "action": "down",
                                    "x_px": 80,
                                    "y_px": 90,
                                    "t_client_ms": t,
                                    "touch_major": 3,
                                }
                            ],
                        }
                    )
                )
                async with asyncio.timeout(2):
                    while not src.pending:
                        await asyncio.sleep(0.01)
                assert src.supports_contact_area and src.pending[0].t_host_ms == t - clock.offset_ms
    finally:
        await src.disconnect()


@pytest.mark.parametrize("error", [WebSocketDisconnect, RuntimeError, OSError])
async def test_web_disconnect_during_handshake_or_close(error):
    src = WebTargetTouchSource(Web(), "p")
    ws = AsyncMock()
    ws.receive_json.side_effect = error
    await src.socket(ws, "p")
    assert src.client is None and not src.ready.is_set()

    ws.receive_json.side_effect = None
    ws.receive_json.return_value = {"type": "invalid"}
    ws.close.side_effect = error
    await src.socket(ws, "p")
    ws.close.assert_awaited_once_with(code=1008)
    assert src.client is None
    await src.socket(ws, "wrong")
    assert ws.close.await_count == 2


async def test_fallback(unused_tcp_port):
    def process(ws, request):
        if request.path.startswith("/ws/mock-phone/"):
            return ws.respond(404, "unavailable")
        return None

    async def handler(ws):
        assert ws.request.path == "/ws/stage"
        await ws.send("{")
        await ws.send(json.dumps({"type": "state_tick", "slot_id": "p"}))
        await ws.send(
            json.dumps(
                {"type": "mock_phone_touch", "slot_id": "p", "action": "down", "u": 12, "v": 24}
            )
        )
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", unused_tcp_port, process_request=process):
        src = VirtualStageTouchSource(
            Virtual(daemon_base_url=f"http://127.0.0.1:{unused_tcp_port}"), "p"
        )
        await src.connect()
        try:
            async with asyncio.timeout(2):
                while not src.pending:
                    await asyncio.sleep(0.01)
            assert src.stage and src.pending[0].point == (12, 24)
        finally:
            await src.disconnect()


async def test_wait_timeout():
    src = WebTargetTouchSource(Web(wait_for_client_timeout_sec=0.01), "p")
    with pytest.raises(TimeoutError, match="超时"):
        await src.sync_clock()


def test_native():
    src = WebTargetTouchSource(Web(), "p")
    e = {"action": "down", "x_px": 20, "y_px": 10, "t_client_ms": 100, "touch_major": 0}
    src._touch(e, True)
    assert src.pending[0].source == "native_bridge" and not src.supports_contact_area
    src._touch({**e, "touch_minor": 2}, True)
    assert src.supports_contact_area and src.status()["received_events"] == 2
