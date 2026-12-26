# AGENT.md — loom-eval 开发铁律

开始写任何代码之前，必须先按顺序完整通读以下规范文档：

1. `AGENT.md`（本文件，最高优先级）
2. `docs/SPEC.md`（边界、四层透视与误差拆算原则）
3. `docs/ARCHITECTURE.md`（模块结构、时钟同步、静默窗口归因）
4. `docs/PROTOCOL.md`（对接 `loom-gateway`、`virtual-loom-3d` 与电子靶纸 WebSocket 协议）
5. `docs/METRICS.md`（全部量化公式、电磁铁延迟反算与 PASS/FAIL 门禁阈值）
6. `docs/REPORT_DESIGN.md`（`report.json` 契约与离线单文件 `report.html` 白底工程风规范）
7. `docs/DEV_PLAN.md` 与 `docs/TESTING_AND_ACCEPTANCE.md`（开发顺序与验收标准）
8. 配置文件：`pyproject.toml`、`config/eval.yaml`、`config/presets/*.yaml`、`config/suites/standard.yaml`

---

## 8 条不可违背的工程红线

1. **零侵入上游仓库**：绝对不要修改 `loom-gateway`、`virtual-loom-3d` 等同级仓库的代码或配置，也不要假设网关存在 `eval_deterministic` 等特殊 profile。测评默认使用网关生产 profile（`human_default`），用 **L4 vs L2** 评判硬件/执行保真度，用 **L2 vs L1** 独立汇报拟人化偏移。
2. **动手前先实查真实依赖接口**：写代码前必须先检查本仓库 `loom_eval.projection.CoordinateMapper` 的构造与正逆变换方法，保持对同级仓库零 Python 包依赖。如果本地同级目录存在 `../loom-gateway` 和 `../virtual-loom-3d`，优先查阅其真实代码确认 `calibration_points`、`plan_snapshot` 和 `/ws/mock-phone/{slot_id}` / `/ws/stage` 的实际 JSON 字段名，禁止凭空猜字段。
3. **结论优先，严禁膨胀成监控后台**：`loom-eval` 核心交互是 CLI 批跑 + 离线 `report.html` / `report.json` + `diff` 回归对比。`:8780` Web 服务只负责托管手机端电子靶纸页与接收 L4 触控流，不要做实时波形监控大盘或 React 前端构建链路。
4. **电子靶纸零构建依赖**：`src/loom_eval/target_web/` 必须采用纯原生 HTML + CSS + Vanilla JS（无需 Node/npm/Vite），由 FastAPI 直接托管，单文件或极简静态资源开箱即用。
5. **报告与靶纸必须遵守极简白底工程风**：`report.html` 和 `/target` 页面均为浅色白底黑字风格（与 `virtual-loom-3d` 同源：白底 `#FFFFFF`、浅灰卡片 `#F7F8FA`、边框 `#E5E7EB`、主字 `#111827`、等宽数字 `tabular-nums`）。禁止深色模式、黑底、荧光霓虹色、发光特效和任何外部 CDN 链接（确保彻底离线打开）。
6. **端口严格错开**：`loom-eval` 默认监听 `8780`，禁止占用 `8760`（gateway）、`8761`（virtual GRBL）或 `8770`（virtual-loom-3d）。
7. **CLI 零参数可用 + 预设寻路**：必须实现类似 `virtual-loom-3d` / `loom-gateway` 的 `resolve_eval_config_path()` 自动寻路逻辑，确保在仓库根目录或子目录直接敲 `loom-eval run`、`loom-eval validate-config`、`loom-eval run --preset virtual` 均可直接找到配置文件，无需手动敲冗长 `--config`。
8. **尺子必须自证准确**：测试集必须包含“合成漂移与故障注入自检”（平移偏移、旋转偏角、断触拆分、粘手未抬起、时长滞后），用数学断言证明评测器能精准算出注入的误差并触发对应 `FAIL` 门禁。

---

## 质量门禁（每个 Milestone 完成后必跑）

```bash
ruff check src tests
mypy src
pytest -v
```
