import asyncio
import secrets
import time
from datetime import UTC, datetime

import httpx

from .attribution import attribute
from .config import EvalConfig, SuiteConfig
from .gateway_client import GatewayClient
from .metrics import evaluate
from .projection import Projection
from .schemas import ActionRecord, EvalReport, Slot
from .sources.base import TouchSource
from .sources.virtual_stage import VirtualStageTouchSource
from .sources.web_target import WebTargetTouchSource
from .suites.builder import Case, build_cases


class BenchmarkRunner:
    def __init__(
        self,
        config: EvalConfig,
        suite: SuiteConfig,
        source: TouchSource | None = None,
        gateway: GatewayClient | None = None,
    ):
        self.cfg = config
        self.suite = suite
        self.source = source
        self.gateway = gateway or GatewayClient(config.gateway)

    def make_source(self, slot: Slot) -> TouchSource:
        target = self.cfg.target
        if target.mode == "web_target":
            return WebTargetTouchSource(target.web_target, slot.slot_id, slot.screen_resolution)
        return VirtualStageTouchSource(target.virtual_stage, slot.slot_id)

    async def execute(
        self, case: Case, index: int, trace: str, proj: Projection, source: TouchSource
    ) -> ActionRecord:
        opts = self.gateway.options(index)
        a = ActionRecord(
            trace_id=trace,
            module=case.module,
            label=case.label,
            burst=case.burst,
            l1_intent=case.intent,
            options=opts,
            status="error",
        )
        start = time.time() * 1000
        try:
            body = await self.gateway.action(trace, case.intent, opts)
            a.error = body.get("error", {})
            a.timing = body.get("timing") or {}
            if body["status"] == "completed":
                a.plan_snapshot = body["plan_snapshot"] or {}
                a.gcode_lines = body.get("gcode_lines") or []
                a.l3_execution = body.get("execution") or {}
                plan = proj.extract(a.plan_snapshot)
                if case.intent["type"] == "swipe" and len(plan.l2_mm) < 2:
                    raise ValueError("missing swipe path")
                a = a.model_copy(update=plan.model_dump())
            a.status = body["status"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            a.error = {"message": str(exc)}
        end = time.time() * 1000
        a.timing.update(local_start_ms=start, local_end_ms=end)
        r = self.cfg.runner
        await asyncio.sleep(r.post_action_settle_ms / 1000)
        left = a.timing.get("accepted_at_ms", start)
        right = a.timing.get("finished_at_ms", end)
        if not (
            isinstance(left, (float, int)) and isinstance(right, (float, int)) and left <= right
        ):
            left, right = start, end
        events = source.drain_events(
            proj.slot.slot_id,
            left - r.attribution_pad_before_ms,
            right + r.attribution_pad_after_ms,
        )
        attribute(a, events)
        return a

    async def run(self) -> EvalReport:
        phone = self.cfg.target.phone_id
        short = secrets.token_hex(5)
        actions: list[ActionRecord] = []
        async with self.gateway as gw:
            status, slot = await gw.preflight(phone)
            proj = Projection(slot)
            source = self.source or self.make_source(slot)
            cases = build_cases(self.suite, slot)
            await source.connect()
            try:
                clock = await source.sync_clock()
                created = datetime.now(UTC)
                started = time.monotonic()
                for i, case in enumerate(cases):
                    if i:
                        quiet = self.cfg.runner.inter_action_quiet_ms
                        if case.burst and cases[i - 1].burst:
                            quiet = self.suite.timing_solenoid.burst_inter_action_quiet_ms
                        await asyncio.sleep(quiet / 1000)
                    if gw.alarms or getattr(source, "lost", False):
                        break
                    record = await self.execute(
                        case, i, f"tr_eval_{short}_{i + 1:03d}", proj, source
                    )
                    actions.append(record)
                    if record.status == "error":
                        break
                lost = getattr(source, "lost", False)
                duration = time.monotonic() - started
                warning = gw.warning
            finally:
                await source.disconnect()
        for action in actions:
            action.events = gw.events[action.trace_id]
        result = evaluate(
            actions,
            proj,
            self.suite,
            self.cfg.thresholds,
            source.supports_contact_area,
            len(gw.alarms),
        )
        if lost:
            result.overall_status = "FAIL"
            result.recommendations.append("触控源连接中断，请检查连接后重测。")
        if gw.alarms:
            result.recommendations.append("网关报告硬件报警，已停止下发动作，请检查机柜。")
        if any(
            a.status == "rejected"
            and "swipe duration outside configured speed range" in str(a.error)
            for a in actions
        ):
            result.recommendations.append(
                "网关拒绝了超出速度范围的滑动。请核对机柜速度限制、屏幕尺寸和套件滑动时长。"
            )
        if warning:
            result.recommendations.append(warning)
        cfg = self.cfg.gateway
        return EvalReport(
            **result.model_dump(),
            run_id=f"eval_{created:%Y%m%d_%H%M%S}_{short}",
            created_at_iso=created.isoformat(),
            suite_name=self.suite.suite.name,
            actions=actions,
            environment={
                **slot.model_dump(mode="json"),
                "gateway_url": cfg.base_url,
                "rack_id": cfg.rack_id,
                "rack_driver": status.get("driver", "unknown"),
                "profile": cfg.profile,
                "phone_id": phone,
                "touch_source": source.source_kind,
                "supports_contact_area": source.supports_contact_area,
                "clock_sync": clock.model_dump(),
                "seed": cfg.seed,
            },
            summary={
                "total_actions": len(actions),
                "planned_actions": len(cases),
                "completed_actions": sum(a.status == "completed" for a in actions),
                "rejected_actions": sum(a.status == "rejected" for a in actions),
                "error_actions": sum(a.status == "error" for a in actions),
                "hardware_alarms": len(gw.alarms),
                "alarms": gw.alarms,
                "duration_sec": duration,
            },
        )
