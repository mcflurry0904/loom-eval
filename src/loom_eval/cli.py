import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import httpx
import typer
import uvicorn
from websockets.exceptions import WebSocketException
from yaml import YAMLError

from .config import (
    EvalConfig,
    SuiteConfig,
    Target,
    Web,
    load_config,
    load_suite,
    resolve_eval_config_path,
    resolve_suite_path,
)
from .diff import compare
from .report.html_writer import write_diff, write_html
from .report.json_writer import read_report, write_json
from .runner import BenchmarkRunner
from .sources.web_target import WebTargetTouchSource

app = typer.Typer(no_args_is_help=True, help="Loom 硬件与驱动保真度评测")
Preset = Annotated[str | None, typer.Option("--preset", "-p", help="virtual 或 web_target")]
Config = Annotated[Path | None, typer.Option("--config", "-c", help="配置文件路径")]


@contextmanager
def errors() -> Iterator[None]:
    try:
        yield
    except typer.Exit:
        raise
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        YAMLError,
        httpx.HTTPError,
        WebSocketException,
    ) as exc:
        typer.secho(f"无法完成操作　{exc}", fg="red", err=True)
        raise typer.Exit(2) from exc


def settings(
    config: Path | None, preset: str | None, suite: str | None
) -> tuple[EvalConfig, SuiteConfig]:
    path = resolve_eval_config_path(config, preset)
    cfg = load_config(path)
    return cfg, load_suite(resolve_suite_path(suite or cfg.runner.default_suite, path))


@app.command()
def validate_config(config: Config = None, preset: Preset = None, suite: str | None = None) -> None:
    """校验配置与套件，无需连接机柜。"""
    with errors():
        cfg, s = settings(config, preset, suite)
        typer.echo(
            f"OK  {cfg.target.mode}  {cfg.target.phone_id}  {s.suite.name}  {resolve_eval_config_path(config, preset)}"
        )


def target_url(cfg: EvalConfig) -> None:
    web = cfg.target.web_target
    host = "127.0.0.1" if web.host == "0.0.0.0" else web.host
    typer.echo(f"电子靶纸 http://{host}:{web.port}/target?slot={cfg.target.phone_id}")
    if web.host == "0.0.0.0":
        typer.echo("手机端请将 127.0.0.1 换为电脑的局域网 IP，并全屏打开。")


@app.command()
def run(
    config: Config = None,
    preset: Preset = None,
    suite: str | None = None,
    phone: str | None = None,
    output_dir: Path | None = None,
    seed: Annotated[int | None, typer.Option(min=0)] = None,
) -> None:
    """串行执行动作，生成离线报告。门禁失败返回 1。"""
    with errors():
        cfg, s = settings(config, preset, suite)
        if phone is not None:
            cfg.target = Target.model_validate({**cfg.target.model_dump(), "phone_id": phone})
        if seed is not None:
            cfg.gateway.seed = seed
        if cfg.target.mode == "web_target":
            target_url(cfg)
        root = output_dir or cfg.output.artifacts_dir
        root.mkdir(exist_ok=True, parents=True)
        report = asyncio.run(BenchmarkRunner(cfg, s).run())
        folder = (
            root / f"{report.run_id.removeprefix('eval_')}_{s.suite.name}_{cfg.target.phone_id}"
        )
        folder.mkdir()
        write_json(report, folder / "report.json")
        write_html(report, folder / "report.html")
        passed = report.overall_status == "PASS"
        typer.secho(
            f"{report.overall_status}  {report.summary['completed_actions']}/{report.summary['planned_actions']}  {report.run_id}",
            fg="green" if passed else "red",
            bold=True,
        )
        for c in report.checks:
            if c.status == "FAIL":
                value = "N/A" if c.value is None else f"{c.value:.4g}"
                typer.echo(f"  {c.module}.{c.metric}  {value} {c.unit}  ({c.threshold})")
        for a in report.actions:
            if a.error:
                typer.echo(f"  {a.trace_id}  {a.status}  {a.error}")
        for tip in report.recommendations:
            typer.echo(tip)
        typer.echo(str(folder.resolve() / "report.html"))
        typer.echo(str(folder.resolve() / "report.json"))
        if not passed:
            raise typer.Exit(1)


@app.command()
def serve_target(
    config: Config = None,
    preset: Preset = None,
    phone: str | None = None,
    host: str | None = None,
    port: int | None = None,
) -> None:
    """独立托管电子靶纸，用于手动调试。"""
    with errors():
        cfg = load_config(resolve_eval_config_path(config, preset))
        target = cfg.target
        if phone is not None:
            target.phone_id = Target(mode="web_target", phone_id=phone).phone_id
        web = target.web_target
        target.web_target = Web.model_validate(
            {
                **web.model_dump(),
                "host": host or web.host,
                "port": web.port if port is None else port,
            }
        )
        web = target.web_target
        target_url(cfg)
        src = WebTargetTouchSource(web, target.phone_id, standalone=True)
        uvicorn.run(src.app, host=web.host, port=web.port)


@app.command()
def diff(old_json: Path, new_json: Path, html: Path | None = None) -> None:
    """比较离线报告，标记退化和改善。"""
    with errors():
        old, new = read_report(old_json), read_report(new_json)
        changes = compare(old, new)
        typer.echo(f"{old.run_id} ({old.overall_status}) → {new.run_id} ({new.overall_status})")
        typer.echo(f"{'Metric':45} {'Old':>10} {'New':>10} {'Delta':>10}  Trend")
        for c in changes:
            values = " ".join(
                f"{x:10.4f}" if x is not None else f"{'N/A':>10}" for x in (c.old, c.new, c.delta)
            )
            typer.secho(
                f"{c.module + '.' + c.metric:45} {values}  {c.trend}",
                fg={"退化": "red", "改善": "green"}.get(c.trend),
            )
        if html:
            html.parent.mkdir(exist_ok=True, parents=True)
            write_diff(old, new, changes, html)
            typer.echo(html)
