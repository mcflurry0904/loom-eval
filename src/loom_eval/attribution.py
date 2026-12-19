from .schemas import ActionRecord, RawTouchEvent, TouchStroke


class EventBuffer:
    def __init__(self) -> None:
        self.pending: list[RawTouchEvent] = []
        self.until: dict[str, float] = {}

    def push(self, event: RawTouchEvent) -> None:
        if event.t_host_ms > self.until.get(event.slot_id, float("-inf")):
            self.pending.append(event)

    def drain_events(
        self, slot_id: str, start_host_ms: float, end_host_ms: float
    ) -> list[RawTouchEvent]:
        result = []
        future = []
        for e in self.pending:
            if e.slot_id != slot_id or e.t_host_ms > end_host_ms:
                future.append(e)
            elif e.t_host_ms >= start_host_ms:
                result.append(e)
        self.pending = future
        self.until[slot_id] = max(end_host_ms, self.until.get(slot_id, end_host_ms))
        return sorted(result, key=lambda e: e.t_host_ms)


def attribute(record: ActionRecord, events: list[RawTouchEvent]) -> None:
    active: dict[int, TouchStroke] = {}
    for event in sorted(events, key=lambda e: e.t_host_ms):
        key = event.pointer_id
        if event.action == "down":
            active[key] = TouchStroke(events=[event])
            record.l4_strokes.append(active[key])
        elif key in active:
            active[key].events.append(event)
            if event.action in ("up", "cancel"):
                del active[key]
        else:
            record.orphans.append(event)
    if record.status != "completed":
        return
    if not record.l4_strokes:
        record.anomalies.append("missed")
    if len(record.l4_strokes) > 1:
        record.anomalies.append("split")
    if record.orphans or any(s.events[-1].action != "up" for s in record.l4_strokes):
        record.anomalies.append("stuck")
