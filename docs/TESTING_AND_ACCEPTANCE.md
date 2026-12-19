# 自动化测试策略与验收标准 (TESTING_AND_ACCEPTANCE)

## 1. 自动化测试分层

| 测试文件 | 验证目标 |
| :--- | :--- |
| `tests/test_config_and_projection.py` | 默认配置与 `--preset virtual/web_target` 自动寻路（根目录与子目录均可）、套件加载、利用 `loom_motion.CoordinateMapper` 的像素↔毫米往返误差 `< 1e-6`、从 `plan_snapshot` 准确提取 L2 点击点与滑动折线 |
| `tests/test_clock_sync_and_attribution.py` | 模拟 300ms 跨设备时钟偏差 + 随机网络抖动，验证 5 轮同步后偏移误差 `< 3ms`；静默窗口准确切分相邻动作不串扰；正确识别漏点、断触（多笔画）、粘手（无 `up`） |
| `tests/test_metrics.py` | 合成已知误差做「尺子自证」：注入固定平移 `(10px, -6px)` 验证偏置精确还原；注入旋转 `3°` 验证偏角诊断准确；注入直线拉直滑动验证 Fréchet 升高且速度相关性下降；注入 `+22ms` 固定滞后验证回归截距与校准建议准确；验证 L2 vs L1 拟人抖动不会污染 L4 vs L2 硬件门禁 |
| `tests/test_sources.py` | `WebTargetTouchSource` 的 `/target` 页面返回、WS `hello` + 5 轮 `sync_ping/pong` + `touch_batch` 完整链路；`VirtualStageTouchSource` 对接本地模拟 `:8770/ws/mock-phone/{slot_id}` 与 `/ws/stage` 两种通道解析 |
| `tests/test_runner_e2e.py` | 本地 mock gateway + mock L4 完整跑通 `standard` 套件：正常链路产出 `PASS`；人为注入标定漂移（+35px）或 20% 断触后精准产出 `FAIL` 并指出对应门禁项 |
| `tests/test_report_and_diff.py` | `report.json` 序列化与反序列化完整无损；`report.html` 非空、包含全部 4 类内嵌 `<svg>`、零外部 CDN 链接、不含黑底/深色主题；`loom-eval diff` 精准标出退化指标 |

## 2. 最终验收标准（Definition of Done）

1. **代码质量门禁 0 报错**：
   - `ruff check src tests` 退出码为 0。
   - `mypy src` 退出码为 0（strict 模式）。
2. **测试全绿且覆盖率达标**：
   - `pytest -v --cov=loom_eval --cov-report=term-missing` 全部通过。
   - 核心模块（`projection.py`、`clock_sync.py`、`attribution.py`、`metrics.py`、`runner.py`）行覆盖率 **>= 85%**。
3. **CLI 零参数与预设冒烟通过**：
   - `loom-eval validate-config`
   - `loom-eval validate-config --preset virtual`
   - `loom-eval validate-config --preset web_target`
   以上三条在仓库根目录执行均退出码 0。
4. **电子靶纸可用性**：
   - `loom-eval serve-target` 启动后访问 `http://127.0.0.1:8780/target?slot=phone_01` 返回 200 且静态 JS 正常加载，无构建步骤依赖。
5. **报告离线可读性**：
   - 端到端测试产出的示例 `report.html` 在无网环境下浏览器直接打开即可清晰展示结论徽章、4 类 SVG 图表与调校建议。
