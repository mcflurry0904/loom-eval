import asyncio
import time
from contextlib import suppress
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from ..attribution import EventBuffer
from ..clock_sync import estimate_clock
from ..config import Web
from ..schemas import ClockSyncResult, Data, RawTouchEvent

ASSETS = Path(__file__).resolve().parents[1] / "target_web"
ASSET_HEADERS = {"Cache-Control": "no-store"}


def now() -> float:
    return time.time() * 1000


async def _reject(ws: WebSocket) -> None:
    with suppress(WebSocketDisconnect, RuntimeError, OSError):
        await ws.close(code=1008)


class WebTargetTouchSource(EventBuffer):
    source_kind = "web_target"

    def __init__(
        self,
        config: Web,
        slot_id: str,
        resolution: tuple[int, int] | None = None,
        *,
        standalone: bool = False,
    ):
        super().__init__()
        self.config = config
        self.slot_id = slot_id
        self.resolution = resolution
        self.standalone = standalone
        self.received = 0
        self.supports_contact_area = False
        self.ready = asyncio.Event()
        self.client: WebSocket | None = None
        self.meta: Data = {}
        self.clock = ClockSyncResult()
        self.lost = False
        self.app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        self.app.add_api_route("/target", self.index)
        self.app.add_api_route("/target/assets/target.js", self.script)
        self.app.add_api_route("/api/target/status", self.status)
        self.app.add_api_websocket_route("/ws/target/{slot_id}", self.socket)

    def index(self) -> FileResponse:
        return FileResponse(ASSETS / "index.html", media_type="text/html", headers=ASSET_HEADERS)

    def script(self) -> FileResponse:
        return FileResponse(
            ASSETS / "target.js", media_type="text/javascript", headers=ASSET_HEADERS
        )

    def status(self) -> Data:
        return {
            "slots": [self.slot_id] if self.client else [],
            "synced": self.ready.is_set(),
            "clock_sync": self.clock.model_dump(),
            "client": self.meta,
            "received_events": self.received,
            "supports_contact_area": self.supports_contact_area,
        }

    async def socket(self, ws: WebSocket, slot_id: str) -> None:
        if self.client or slot_id != self.slot_id:
            await _reject(ws)
            return
        self.client = ws
        try:
            await ws.accept()
            async with asyncio.timeout(10):
                hello = await ws.receive_json()
                if hello.get("type") != "hello" or hello.get("slot_id") != slot_id:
                    raise ValueError("invalid hello")
                self.meta = hello
                self.received = 0
                self.supports_contact_area = False
                await ws.send_json(
                    {"type": "hello_ack", "screen_px": self.resolution or hello["screen_px"]}
                )
                rounds = []
                for seq in range(1, self.config.clock_sync_rounds + 1):
                    t1 = now()
                    await ws.send_json({"type": "sync_ping", "seq": seq, "t1_host_ms": t1})
                    pong = await ws.receive_json()
                    t4 = now()
                    if (
                        pong.get("type") != "sync_pong"
                        or pong.get("seq") != seq
                        or pong.get("t1_host_ms") != t1
                    ):
                        raise ValueError("invalid pong")
                    rounds.append(
                        (t1, float(pong["t2_client_ms"]), float(pong["t3_client_ms"]), t4)
                    )
                self.clock = estimate_clock(rounds)
                self.ready.set()
                await ws.send_json({"type": "sync_ready"})
            while True:
                batch = await ws.receive_json()
                if batch.get("slot_id", slot_id) != slot_id:
                    continue
                if batch.get("type") in ("touch_batch", "touch"):
                    for item in batch.get("events", [batch]):
                        self._touch(item, hello.get("native_bridge") or batch.get("native_bridge"))
        except (ValueError, KeyError, TypeError, AttributeError, TimeoutError):
            await _reject(ws)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            if self.ready.is_set():
                self.lost = True
            self.ready.clear()
            self.client = None
            self.meta = {}

    def _touch(self, item: Data, native: bool) -> None:
        event = RawTouchEvent.model_validate(
            {
                **item,
                "slot_id": self.slot_id,
                "source": "native_bridge" if native else self.source_kind,
                "t_host_ms": float(item["t_client_ms"]) - self.clock.offset_ms,
            }
        )
        if any(x and x > 0 for x in (event.touch_major, event.touch_minor)):
            self.supports_contact_area = True
        self.received += 1
        if not self.standalone:
            self.push(event)

    async def connect(self) -> None:
        self.server = uvicorn.Server(
            uvicorn.Config(
                self.app, host=self.config.host, port=self.config.port, log_level="warning"
            )
        )

        async def serve() -> None:
            try:
                await self.server.serve()
            except SystemExit as exc:
                raise OSError(f"cannot bind port {self.config.port}") from exc

        self.task = asyncio.create_task(serve())
        while not self.server.started:
            if self.task.done():
                await self.task
                raise RuntimeError("target failed to start")
            await asyncio.sleep(0.01)

    async def sync_clock(self) -> ClockSyncResult:
        try:
            await asyncio.wait_for(self.ready.wait(), self.config.wait_for_client_timeout_sec)
        except TimeoutError as exc:
            raise TimeoutError(f"等待 {self.slot_id} 电子靶纸连接超时") from exc
        return self.clock

    async def disconnect(self) -> None:
        self.server.should_exit = True
        await self.task
