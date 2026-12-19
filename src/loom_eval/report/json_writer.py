from pathlib import Path

from ..schemas import EvalReport


def write_json(report: EvalReport, path: Path) -> None:
    path.write_text(report.model_dump_json(indent=2), encoding="utf8")


def read_report(path: Path) -> EvalReport:
    return EvalReport.model_validate_json(path.read_bytes())
