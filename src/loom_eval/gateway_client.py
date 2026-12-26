import asyncio
import json
from collections import defaultdict
from contextlib import suppress
from types import TracebackType
from typing import Self

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from .config import Gateway
from .schemas import Data, GatewayReceipt, Slot
from .sources.base import ws_url


class GatewayClient:
    """One run, one subscription. Physical actions must never be retried."""

    def __init__(
        self,
        config: Gateway,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        subscribe: bool = True,
    ):
        self.config = config
        self.http = httpx.AsyncClient(
            base_url=f"{config.base_url.rstrip('/')}/api/v1/racks/{config.rack_id}/",
            timeout=config.request_timeout_sec,
            trust_env=False,
            transport=transport,
        )
        self.events: dict[str, list[Data]] = defaultdict(list)
        self.alarms: list[Data] = []
        self.ws: ClientConnection | None = None
        self.reader: asyncio.Task[None] | None = None
        self.subscribe = subscribe
        self.warning = ""
        self.sent: set[str] = set()

    async def __aenter__(self) -> Self:
        if self.subscribe:
            url = f"{ws_url(self.config.base_url)}/ws/v1/racks/{self.config.rack_id}/events"
            try:
                self.ws = await connect(url, open_timeout=self.config.request_timeout_sec)
                self.reader = asyncio.create_task(self._read(self.ws))
            except (WebSocketException, OSError) as exc:
                self.warning = f"网关事件订阅不可用，{exc}"
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.http.aclose()
        if self.ws is not None:
            with suppress(WebSocketException, RuntimeError, OSError):
                await self.ws.close()
        if self.reader is not None:
            if not self.reader.done():
                self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)

    async def _read(self, ws: ClientConnection) -> None:
        try:
            async for raw in ws:
                event = json.loads(raw)
                if event.get("type") == "hardware.alarm":
                    self.alarms.append(event)
                if event.get("trace_id") in self.sent:
                    self.events[event["trace_id"]].append(event)
        except (WebSocketException, OSError, ValueError, AttributeError):
            self.warning = "网关事件流中断"
        else:
            self.warning = "网关事件流已关闭"

    async def preflight(self, phone: str) -> tuple[Data, Slot]:
        status = (await self.http.get("status")).raise_for_status().json()
        if status.get("state") != "idle":
            raise RuntimeError(f"机柜状态 {status.get('state')}，已中止，请检查机柜。未执行复位。")
        slots = (await self.http.get("slots")).raise_for_status().json()["slots"]
        for slot in slots:
            if slot["slot_id"] == phone:
                return status, Slot.model_validate(slot)
        raise ValueError(f"找不到槽位 {phone}")

    def options(self, index: int) -> Data:
        seed = self.config.seed
        options: Data = {"profile": self.config.profile, "include_plan": True, "dry_run": False}
        if seed is not None:
            options["seed"] = seed + index
        return options

    async def action(self, trace: str, intent: Data, options: Data) -> Data:
        if trace in self.sent:
            raise ValueError("duplicate trace")
        self.sent.add(trace)
        response = await self.http.post(
            "actions",
            headers={"X-Loom-Trace-Id": trace},
            json={"intent": intent, "options": options},
        )
        if response.is_error:
            try:
                error = response.json()
            except ValueError:
                error = {"message": response.text[:500]}
            return {
                "status": "rejected" if response.status_code in (400, 422) else "error",
                "error": {"http_status": response.status_code, "body": error},
            }
        receipt = GatewayReceipt.model_validate(response.raise_for_status().json())
        if receipt.trace_id != trace:
            raise ValueError("unexpected gateway trace")
        return receipt.model_dump()
