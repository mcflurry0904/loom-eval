import pytest
from typer.testing import CliRunner

from loom_eval import cli

from .test_runner_e2e import rig

runner = CliRunner()


@pytest.mark.parametrize("args", [[], ["--preset", "virtual"], ["--preset", "web_target"]])
def test_validate(monkeypatch, args):
    monkeypatch.chdir("src/loom_eval")
    r = runner.invoke(cli.app, ["validate-config", *args])
    assert r.exit_code == 0 and "OK" in r.output


def test_run_diff(monkeypatch, tmp_path, proj):
    files = []
    for fault in ("", "lag"):
        monkeypatch.setattr(cli, "BenchmarkRunner", lambda cfg, s, f=fault: rig(cfg, s, proj, f))
        args = (
            [
                "run",
                "--output-dir",
                str(tmp_path),
                "--seed",
                "123",
                "--phone",
                "phone_01",
                "--suite",
                "standard",
            ]
            if fault
            else ["run"]
        )
        with monkeypatch.context() as mp:
            mp.chdir(tmp_path)
            result = runner.invoke(cli.app, args)
        assert result.exit_code == int(bool(fault)), result.output
        files.append(next(p for p in tmp_path.rglob("report.json") if p not in files))
        assert files[-1].with_suffix(".html").exists()
    out = tmp_path / "diff.html"
    result = runner.invoke(cli.app, ["diff", *map(str, files), "--html", str(out)])
    assert "退化" in result.output and result.exit_code == 0 and out.is_file()


def test_invalid():
    for args in [
        ["validate-config", "--preset", "oops"],
        ["serve-target", "--port", "8760"],
        ["run", "--phone", "../bad"],
    ]:
        assert runner.invoke(cli.app, args).exit_code == 2


def test_serve(monkeypatch):
    calls = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, host, port: calls.append(port))
    assert runner.invoke(cli.app, ["serve-target"]).exit_code == 0
    assert calls == [8780]
