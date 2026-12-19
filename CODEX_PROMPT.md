你是一名资深 Python 测试架构师与自动化仪器工程师。请严格阅读当前 `loom-eval` 仓库中的全部规范文档，从零实现完整的 `loom-eval` 项目。

### 第一步：先通读规范并检查真实环境接口
开始写代码前，按顺序通读：
1. `AGENT.md`（最高优先级规则与 8 条红线）
2. `README.md`、`pyproject.toml`
3. `config/eval.yaml`、`config/presets/virtual.yaml`、`config/presets/web_target.yaml`、`config/suites/standard.yaml`
4. `docs/SPEC.md`
5. `docs/ARCHITECTURE.md`
6. `docs/PROTOCOL.md`
7. `docs/METRICS.md`
8. `docs/REPORT_DESIGN.md`
9. `docs/DEV_PLAN.md`、`docs/TESTING_AND_ACCEPTANCE.md`

动手前请先在终端检查：
- 当前虚拟环境中已安装的 `loom_motion` 真实公开接口（尤其是 `CoordinateMapper` 的构造参数与正逆映射方法、`MotionPlan`/`MotionSegment` 字段）。
- 如果本地同级目录存在 `../loom-gateway` 和 `../virtual-loom-3d`，请顺手查看 `loom-gateway` 返回的 `plan_snapshot` 字段结构，以及 `virtual-loom-3d` 的 `/ws/mock-phone/{slot_id}` 和 `/ws/stage` 实际下发的触控消息格式，确保 100% 零偏差对接。

### 第二步：严格按里程碑顺序推进
1. **严格遵循 `docs/DEV_PLAN.md` 的 Milestone 0 → Milestone 5 顺序开发**，每完成一个 Milestone 立刻补齐对应测试并运行 `ruff check src tests`、`mypy src` 和 `pytest -v`，全部通过后再进入下一步。
2. **牢记以下关键约束**：
   - **零侵入上游**：绝不修改 `loom-motion`、`loom-gateway` 或 `virtual-loom-3d`，不假设存在特殊 `eval_deterministic` profile。严格拆算 **L4 vs L2（执行保真度，参与门禁）** 与 **L2 vs L1（拟人化偏移，仅作观测）**。
   - **双模 `TouchSource` 一次到位**：同时实现 `VirtualStageTouchSource`（直连 `virtual-loom-3d` `:8770`）与 `WebTargetTouchSource`（内置 `:8780` 零构建纯原生 HTML+Canvas+JS 电子靶纸，含 5 轮时钟同步、`getCoalescedEvents()`、`window.__LOOM_NATIVE_TOUCH__` 预留挂钩）。
   - **结论优先的 CLI + 离线报告**：支持零参数自动寻路（`loom-eval run`、`loom-eval validate-config`）与 `--preset virtual|web_target`；产出结构化 `report.json` 与纯离线单文件白底工程风 `report.html`（内嵌 4 类矢量 SVG，零外部 CDN，无深色/赛博朋克元素），以及 `loom-eval diff`。
   - **尺子自证准确**：在单测与 E2E 测试中必须注入合成平移、旋转、断触、粘手和时序滞后，验证评测器能精准算出注入值并触发对应 `FAIL`。

### 第三步：最终验收与汇报
全部完成后，在终端依次运行并确认全绿：
- `ruff check src tests`
- `mypy src`
- `pytest -v --cov=loom_eval --cov-report=term-missing`
- `loom-eval validate-config`
- `loom-eval validate-config --preset virtual`
- `loom-eval validate-config --preset web_target`

最后给我一份简明汇报：每个 Milestone 的完成情况、测试与覆盖率结果、实际核对到的 `loom-motion`/`loom-gateway`/`virtual-loom-3d` 接口细节，以及本地一键跑通联调的完整命令。现在先阅读规范并检查环境接口，然后开始 Milestone 0。
