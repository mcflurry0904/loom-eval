# 分阶段开发计划 (DEV_PLAN)

严格按 Milestone 0 → Milestone 5 顺序推进。每完成一个 Milestone，立刻补齐对应测试并在终端执行 `ruff check src tests`、`mypy src` 和 `pytest -v`，全部通过后再进下一步。

---

## Milestone 0：配置自动寻路、数据契约与坐标投影

- 实现 `config.py`（`EvalConfig`、`SuiteConfig`、`resolve_eval_config_path`、`resolve_suite_path`）、`schemas.py`、`projection.py`。
- `projection.py` 复用已安装的 `loom_motion.calibration.CoordinateMapper`（开工前先检查真实类与方法名），封装 `pixel_to_mm`、`mm_to_pixel` 以及从 `plan_snapshot.segments` 提取 L2 理论点击点/滑动折线与速度剖面的逻辑。
- 验收：`tests/test_config_and_projection.py`、`ruff`、`mypy` 全绿。

## Milestone 1：时钟同步、归因切分与数学指标引擎

- 实现 `clock_sync.py`、`attribution.py`、`metrics.py`。
- `metrics.py` 必须完整实现 `docs/METRICS.md` 的全部公式：
  - 九宫格 RMS/Max（px & mm）、系统偏置、2D 残余旋转角估计、L2 vs L1 观测值。
  - 滑动离散 Fréchet 距离、平均/最大法向距离、采样率、20 桶重采样速度皮尔逊相关系数 $r$、L2 vs L1 弧度观测值。
  - 时序梯度线性回归（斜率、截距）、RMSE、电磁铁校正建议与高频连点统计。
  - 触控健康率（漏点、断触、粘手、可选 `contact_area_cv`）及门禁判定引擎。
- 验收：`tests/test_clock_sync_and_attribution.py` 与 `tests/test_metrics.py` 全绿（含合成漂移/旋转/断触/延迟偏差的精确数值验证）。

## Milestone 2：双模 `TouchSource` 与零构建电子靶纸前端

- 实现 `sources/base.py`、`sources/replay.py`、`sources/virtual_stage.py`、`sources/web_target.py`。
- 实现 `target_web/index.html` 与 `target_web/target.js`：
  - 白底工程风全屏 Canvas、`touch-action: none`、`PointerEvent` + `getCoalescedEvents()`、可选 `TouchEvent` 椭圆补充、5 轮 `sync_ping`/`sync_pong` 时钟同步、分辨率映射、`window.__LOOM_NATIVE_TOUCH__` 原生桥接挂钩。
- `VirtualStageTouchSource` 支持连接 `:8770/ws/mock-phone/{slot_id}` 及 `:8770/ws/stage` 回退模式（动手前先核查本地 `../virtual-loom-3d` 实际报文格式）。
- 验收：`tests/test_sources.py` 全绿（用本地 FastAPI TestClient / 随机端口 WebSocket 实测 `WebTargetTouchSource` 握手、时钟同步、触控上报，及模拟 `virtual-loom-3d` 服务端验证 `VirtualStageTouchSource`）。

## Milestone 3：网关客户端、套件生成器与评测编排器

- 实现 `gateway_client.py`、`suites/builder.py`、`runner.py`。
- `GatewayClient` 负责：状态预检、槽位标定获取、携带 `X-Loom-Trace-Id` 与 `include_plan=true` 发动作、后台订阅 `/ws/v1/racks/{rack_id}/events` 捕获 `hardware.alarm`。
- `BenchmarkRunner` 串行驱动 `grid_accuracy`、`swipe_fidelity`、`timing_solenoid`，严格执行静默间隔、时钟同步、窗口归因，并将全部结果交给 `metrics.py` 生成完整 `EvalReport`。
- 验收：`tests/test_runner_e2e.py` 全绿（搭建本地 mock gateway + `ReplayTouchSource` / 本地 WS 靶纸，跑通完整四合一标准套件并验证 `PASS` 与故意注入漂移/断触后的 `FAIL`）。

## Milestone 4：离线报告生成（JSON + 单文件白底 SVG HTML）与 Diff 引擎

- 实现 `report/json_writer.py`、`report/svg_charts.py`、`report/html_writer.py`、`diff.py`。
- 生成符合 `docs/REPORT_DESIGN.md` 的单文件 `report.html`，内嵌九宫格误差矢量图、滑动叠图、速度剖面图和时序回归图，无任何外部资源引用。
- 实现 `diff.py` 对比两份 `report.json`，输出各项指标变化量（delta）与回归告警。
- 验收：`tests/test_report_and_diff.py` 全绿（校验生成 HTML 含 `<svg`、无 `http://`/`https://` 外部资源依赖、包含关键结论与图表，且 `diff` 能准确识别指标回归）。

## Milestone 5：CLI 命令、端到端冒烟与全量验收

- 实现 `cli.py`：
  - `loom-eval run`（支持零参数默认配置、`--preset`、`--config`、`--suite`、`--phone`、`--output-dir`、`--seed`）
  - `loom-eval serve-target`（独立托管 `:8780` 电子靶纸便于手动调试或连跑多轮）
  - `loom-eval diff <old_json> <new_json>`（终端高亮表格 + 可选 `--html` 输出）
  - `loom-eval validate-config`（支持零参数、`--preset`、`--config`）
- 编写 CLI 测试并全量运行质量门禁与验收脚本。
- 验收：`ruff check src tests`、`mypy src`、`pytest -v --cov=loom_eval --cov-report=term-missing`、`loom-eval validate-config` 及两个 preset 校验全部通过。
