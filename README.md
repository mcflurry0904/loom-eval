# loom-eval

Loom 项目的底层物理与驱动保真度评测台（示波器与体检仪）。

通过给每条动作指令注入唯一 `trace_id`，将 **L1 原始意图 → L2 理论规划 → L3 执行回执 → L4 屏幕真实触控** 四层数据对齐并拆解误差，一次性输出离线单文件 `report.html` 体检报告与结构化 `report.json`。

## 核心设计原则

1. **零侵入测生产链路**：不为评测向 `loom-gateway` 或 `virtual-loom-3d` 额外添加专用 profile 或后门接口。直接对网关当前运行的真实 profile（默认 `human_default`）施测，并在数学上把误差拆成两层独立报告：
   - **执行保真度（L4 vs L2）**：把 L2 理论毫米轨迹逆投影回屏幕像素，对比屏幕真实触控 L4。纯测标定、传输、物理机械与触控通道精度，不受拟人化随机偏移干扰。
   - **拟人化规划偏移（L2 vs L1）**：单独展示网关运动规划注入的落点抖动与贝塞尔弧度，仅作观测项，不污染硬件门禁。
2. **结论优先，跑完即走**：纯 CLI 批量跑测，自动产出离线自包含 `report.html`（内嵌矢量叠图与门禁结论）和 `report.json`（支持跨版本 `diff` 回归对比），不做常驻重型监控看板。
3. **双模 L4 触控采集开箱即用**：
   - `virtual_stage`：直连 `virtual-loom-3d`（`:8770`），无需安卓模拟器即可立刻评测 `loom-gateway + virtual-loom-3d` 闭环。
   - `web_target`：内置极简全屏电子靶纸（`:8780/target`），真机或安卓模拟器用 Chrome 打开局域网链接即可直接跑测，并预留原生 Capacitor 扩展挂钩。

## 快速开始

使用 Python 3.11 或更高版本。安装、配置校验和单元测试均无需检出或安装同级仓库。运行评测时，`loom-eval` 通过 HTTP 和 WebSocket 连接相应服务。

```bash
# 1. 创建虚拟环境并安装依赖
python3.11 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 2. 校验默认配置与预设
loom-eval validate-config
loom-eval validate-config --preset virtual
loom-eval validate-config --preset web_target

# 3. 对接正在运行的 loom-gateway (:8760) + virtual-loom-3d (:8770) 一键跑标准体检
loom-eval run

# 4. 对接真机或安卓模拟器浏览器靶纸（启动本地 :8780 靶纸服务并等待连接后开跑）
loom-eval run --preset web_target --phone phone_01

# 5. 对比两次评测结果做回归分析
loom-eval diff artifacts/run_a/report.json artifacts/run_b/report.json
```

## 默认端口分工

- `loom-gateway`: `8760`
- `virtual-loom-3d`: `8770` (HTTP/WS) / `8761` (Virtual GRBL TCP)
- `loom-eval` 电子靶纸服务: `8780` (`GET /target`, `WS /ws/target/{slot_id}`)

## 目录说明

- `AGENT.md`：给 CodingAgent 的最高优先级约束与红线。
- `config/`：默认配置、预设（`virtual` / `web_target`）及标准评测套件定义。
- `docs/`：规范、架构、协议、数学指标、报告设计与开发验收计划。
- `src/loom_eval/`：Python 源码与内嵌电子靶纸前端静态文件。
- `tests/`：单元测试、数学验证、合成漂移/断触自检与端到端回环测试。

## 本地虚拟联调

在仓库根目录使用已安装开发依赖的 Python 环境。确保同级目录有 `virtual-loom-3d` 和 `loom-gateway`，并且其 CLI 已在 PATH 中。脚本会检查端口，启动两个服务，确认 `rack_01` 处于 `virtual / idle`，结束时关闭本轮启动的进程。服务日志在 `artifacts/`。

```powershell
.\.venv\Scripts\python.exe .\run_virtual.py
.\.venv\Scripts\python.exe .\run_virtual.py --suite standard
```

两条命令均运行 `standard`。横向、纵向和斜向滑动分别用时 500、850、950 ms，已为默认机柜的加减速、拟人抖动和首尾停顿预留时间。`virtual_compatible` 仅保留用于复现旧报告。

若已有两个服务运行，直接使用以下命令。滑动门禁逐项取最差读数。虚拟触控优先使用服务端 `ts_ms`，兼容 `timestamp_ms`，缺失时使用本机接收时间。回归斜率超限时，先检查仿真时基和采样间隔。

```powershell
.\.venv\Scripts\loom-eval.exe run --preset virtual
.\.venv\Scripts\loom-eval.exe run
```

`run` 返回 0 表示通过，1 表示已生成报告但门禁失败，2 表示配置、预检或启动失败。按 `--output-dir` 指定报告根目录。可用 `loom-eval diff 旧报告.json 新报告.json --html diff.html` 导出离线对比表。

## 靶纸调试

运行 `loom-eval serve-target` 后，在同一局域网内用手机浏览器全屏打开 `http://电脑IP:8780/target?slot=phone_01&w=1080&h=2400`。在 `/api/target/status` 检查同步状态和收到的事件数。独立服务仅供调试，结束后按 Ctrl+C 释放端口。`loom-eval run --preset web_target` 自行启动服务并等待手机连接，此时分辨率由网关槽位指定。浏览器若不支持合并事件，页面会逐个处理 PointerEvent。

原生壳可在页面加载前设置 `window.LOOM_USE_NATIVE = true`，再调用 `window.__LOOM_NATIVE_TOUCH__(event)` 或传入事件数组。使用屏幕像素坐标、Unix 毫秒时间戳和 `touchMajor` / `touchMinor`。Android 的开机相对时间须先换算到 Unix 时钟。
