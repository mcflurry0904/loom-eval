from typing import Protocol

from ..schemas import ClockSyncResult, RawTouchEvent


class TouchSource(Protocol):
    source_kind: str
    supports_contact_area: bool

    async def connect(self) -> None: ...
    async def disconnect(self) -> None: ...
    async def sync_clock(self) -> ClockSyncResult: ...
    def drain_events(
        self, slot_id: str, start_host_ms: float, end_host_ms: float
    ) -> list[RawTouchEvent]: ...


def ws_url(base: str) -> str:
    return "ws" + base.rstrip("/")[4:]
