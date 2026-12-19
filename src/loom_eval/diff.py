from math import isclose

from .schemas import Change, EvalReport


def compare(old: EvalReport, new: EvalReport) -> list[Change]:
    before = {(c.module, c.metric): c for c in old.checks}
    after = {(c.module, c.metric): c for c in new.checks}
    changes = []
    for key in dict.fromkeys([*before, *after]):
        module, name = key
        a, b = before.get(key), after.get(key)
        x = a.value if a else None
        y = b.value if b else None
        delta = None
        trend = "N/A"
        if x is not None and y is not None:
            delta = y - x
            if name in ("velocity_corr", "sample_rate_hz"):
                cost = -delta
            elif name == "slope":
                cost = abs(y - 1) - abs(x - 1)
            elif name == "mean_dwell_bias_ms":
                cost = abs(y) - abs(x)
            else:
                cost = delta
            trend = "不变" if isclose(cost, 0, abs_tol=1e-9) else "退化" if cost > 0 else "改善"
        if a and b and a.status != b.status:
            if b.status == "FAIL":
                trend = "退化"
            elif a.status == "FAIL" and b.status == "PASS":
                trend = "改善"
        changes.append(Change(module=module, metric=name, old=x, new=y, delta=delta, trend=trend))
    return changes
