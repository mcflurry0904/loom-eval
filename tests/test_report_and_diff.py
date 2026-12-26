import pytest

from loom_eval.diff import compare
from loom_eval.report.html_writer import write_diff, write_html
from loom_eval.report.json_writer import read_report, write_json

from .test_runner_e2e import rig


@pytest.mark.parametrize("fault", ["", "split", "server", "reject"])
async def test_report(tmp_path, cfg, suite, proj, fault):
    report = await rig(cfg, suite, proj, fault).run()
    json = tmp_path / "report.json"
    write_json(report, json)
    assert read_report(json) == report
    report.actions[0].label = "<script>bad</script>"
    file = tmp_path / "report.html"
    write_html(report, file)
    html = file.read_text(encoding="utf8")
    assert "#FFFFFF" in html and report.overall_status in html
    for term in ["http://", "https://", "<script", "dark", "black", "#000"]:
        assert term not in html
    if fault != "server":
        assert html.count("<svg") == 9 and "velocity" in html and "Fréchet" in html
    assert ("<details open" in html) == bool(fault)
    if fault == "reject":
        assert "触控健康 · 网关拒单" in html
        assert "时序与电磁铁 · 连点安全拦截" in html


async def test_diff(tmp_path, cfg, suite, proj):
    a = await rig(cfg, suite, proj).run()
    b = await rig(cfg, suite, proj, "shift").run()
    changes = compare(a, b)
    assert changes[0].delta == pytest.approx(35) and changes[0].trend == "退化"
    assert compare(b, a)[0].trend == "改善"
    file = tmp_path / "diff.html"
    write_diff(a, b, changes, file)
    assert "退化" in file.read_text(encoding="utf8")
