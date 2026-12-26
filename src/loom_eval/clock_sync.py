from statistics import median

from .schemas import ClockSyncResult


def estimate_clock(rounds: list[tuple[float, float, float, float]]) -> ClockSyncResult:
    if not rounds:
        raise ValueError("clock sync requires at least one round")
    samples = sorted(((d - a) - (c - b), ((b - a) + (c - d)) / 2) for a, b, c, d in rounds)
    return ClockSyncResult(
        offset_ms=median(offset for _, offset in samples[:3]),
        rtt_median_ms=median(rtt for rtt, _ in samples),
        rounds=len(samples),
    )
