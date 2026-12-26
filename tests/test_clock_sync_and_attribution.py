import random

import pytest

from loom_eval.attribution import EventBuffer, attribute
from loom_eval.clock_sync import estimate_clock
from loom_eval.schemas import ActionRecord, RawTouchEvent


def test_empty_clock_rounds():
    with pytest.raises(ValueError, match="round"):
        estimate_clock([])


def test_ntp():
    rng = random.Random(3)
    rounds = []
    for delay in [1, 2, 80, 3, 50]:
        t = 300 + delay + rng.random()
        rounds.append((0, t, t + 1, delay * 2 + 1 + rng.random()))
    assert abs(estimate_clock(rounds).offset_ms - 300) < 3


def test_windows():
    buf = EventBuffer()

    def event(t, kind):
        return RawTouchEvent(
            slot_id="p", action=kind, x_px=0, y_px=1, t_client_ms=t, t_host_ms=t, source="replay"
        )

    def record():
        return ActionRecord(trace_id="x", status="completed", label="", module="", l1_intent={})

    for t, k in enumerate(["up", "down", "up", "down", "move", "up", "down", "cancel"]):
        buf.push(event(t, k))
    a = record()
    attribute(a, buf.drain_events("p", 1, 5))
    assert a.anomalies == ["split"] and a.main.duration == 2
    buf.push(event(4, "up"))
    b = record()
    attribute(b, buf.drain_events("p", 4, 8))
    assert b.anomalies == ["stuck"] and not b.orphans
    c = record()
    attribute(c, [event(1, "move")])
    assert c.anomalies == ["missed", "stuck"]
    d = record()
    attribute(d, [event(1, "down")])
    assert d.anomalies == ["stuck"]
