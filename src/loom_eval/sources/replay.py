from collections.abc import Iterable

from ..attribution import EventBuffer
from ..schemas import ClockSyncResult, RawTouchEvent


class ReplayTouchSource(EventBuffer):
    source_kind = "replay"

    def __init__(self, events: Iterable[RawTouchEvent] = (), supports_contact_area: bool = False):
        super().__init__()
        self.supports_contact_area = supports_contact_area
        for event in events:
            self.push(event)

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass

    async def sync_clock(self) -> ClockSyncResult:
        return ClockSyncResult()
