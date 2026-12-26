import asyncio
import json
import time
from contextlib import suppress
from urllib.parse import quote

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from ..attribution import EventBuffer
from ..config import Virtual
from ..schemas import ClockSyncResult, Data, RawTouchEvent
from .base import ws_url


class VirtualStageTouchSource(EventBuffer):
    source_kind = "virtual_stage"
    supports_contact_area = False

    def __init__(self, config: Virtual, slot_id: str):
        super().__init__()
        self.config = config
        self.slot_id = slot_id
        self.stage = config.channel == "stage"
        self.lost = False
        self.ws: ClientConnection | None = None
        self.task: asyncio.Task[None] | None = None

    async def connect(self) -> None:
        prefix = ws_url(self.config.daemon_base_url) + "/ws/"
        timeout = self.config.connect_timeout_sec
        if not self.stage:
            try:
                url = prefix + "mock-phone/" + quote(self.slot_id, safe="")
                self.ws = await connect(url, open_timeout=timeout)
            except (InvalidHandshake, OSError):
                self.stage = True
        if self.stage:
            self.ws = await connect(prefix + "stage", open_timeout=timeout)
        self.task = asyncio.create_task(self._read())

    async def _read(self) -> None:
        if self.ws is None:
            return
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    msg = json.loads(raw)
                    if isinstance(msg, dict):
                        self._parse(msg)
                except (ValueError, TypeError):
                    continue
        except (ConnectionClosed, OSError):
            pass
        finally:
            self.lost = True

    def _parse(self, msg: Data) -> None:
        if msg.get("slot_id", None if self.stage else self.slot_id) != self.slot_id:
            return
        if msg.get("type", "touch") not in ("touch", "mock_phone_touch"):
            return
        timestamp = msg.get("ts_ms")
        if timestamp is None:
            timestamp = msg.get("timestamp_ms")
        if timestamp is None:
            timestamp = time.time() * 1000
        self.push(
            RawTouchEvent.model_validate(
                {
                    "slot_id": self.slot_id,
                    "action": msg.get("action", msg.get("kind", msg.get("phase"))),
                    "x_px": msg.get("u", msg.get("x_px", msg.get("x"))),
                    "y_px": msg.get("v", msg.get("y_px", msg.get("y"))),
                    "pointer_id": msg.get("pointer_id", 0),
                    "t_client_ms": timestamp,
                    "t_host_ms": timestamp,
                    "source": self.source_kind,
                }
            )
        )

    async def disconnect(self) -> None:
        if self.ws is not None:
            with suppress(ConnectionClosed, OSError):
                await self.ws.close()
        if self.task is not None:
            if not self.task.done():
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.ws = None
        self.task = None

    async def sync_clock(self) -> ClockSyncResult:
        return ClockSyncResult()
