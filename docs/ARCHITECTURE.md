# 系统架构设计 (ARCHITECTURE)

## 1. 接入拓扑

`loom-eval` 作为完全独立的外部测试客户端接入现有 Loom 体系，不入侵任何现有进程内部：

```text
                       ┌─────────────────────────────────────────────┐
                       │                 loom-eval                   │
                       │  • CLI & Config Resolver                    │
                       │  • GatewayClient (REST + WS events)         │
                       │  • TouchSource (VirtualStage / WebTarget)   │
                       │  • ClockSync + Quiet-Window Attribution     │
                       │  • Reconciler & Metrics Engine              │
                       │  • Report Generator (report.json / .html)   │
                       └───────────┬──────────────────────▲──────────┘
                                   │                      │
      POST /api/v1/racks/.../actions (include_plan=true)  │ L4 标准触控事件流
      GET  /api/v1/racks/.../slots                        │
      WS   /ws/v1/racks/.../events                        │
                                   ▼                      │
                       ┌─────────────────────┐   ┌────────┴──────────────────────┐
                       │  loom-gateway :8760 │   │     TouchSource（二选一）      │
                       └───────────┬─────────┘   │ 1) VirtualStageTouchSource    │
                                   │             │    直连 virtual-loom-3d :8770 │
                       ┌───────────┴─────────┐   │ 2) WebTargetTouchSource       │
                       ▼                     ▼   │    内置 :8780/target 电子靶纸 │
                 [物理真机龙门]      [virtual-loom-3d]└──────────────────────────────┘
```

## 2. 核心工程难题：L4 触控归因与跨设备时钟同步

手机屏幕收到的是物理硅胶头或虚拟压头的触控信号，L4 端天生不知道 `trace_id`。为了确保 100% 准确归因且不误判时序，系统采用两步硬机制：

### 2.1 跑测前时钟同步握手（Clock Sync）

- 对于 `WebTargetTouchSource`（电脑 ↔ 手机/模拟器浏览器）：测试开始前发起 $K=5$ 轮精简 NTP 往返握手：
  - 电脑发送 `{type: "sync_ping", seq, t1_host_ms}`
  - 手机收到后立刻回复 `{type: "sync_pong", seq, t1_host_ms, t2_client_ms, t3_client_ms}`
  - 电脑收到记录 `t4_host_ms`，计算单轮往返延迟 $\text{rtt} = (t_4 - t_1) - (t_3 - t_2)$ 与时钟偏移 $\theta = \frac{(t_2 - t_1) + (t_3 - t_4)}{2}$。
  - 取 RTT 最小的 3 轮（或全部 5 轮去掉极值）的中位数作为最终 $\theta_{\text{offset}}$，所有 L4 事件时间戳统一转换到宿主时钟基线：`t_host_ms = t_client_ms - offset_ms`。
- 对于 `VirtualStageTouchSource`（本机回环），时钟偏移为 `0.0 ms`。`t_client_ms` 与 `t_host_ms` 均优先取触控消息的 `ts_ms`，兼容 `timestamp_ms`，缺失时回退到宿主接收时刻。

### 2.2 串行静默窗口归因（Serial Quiet-Window Attribution）

- 所有测试用例按单条动作**严格串行**下发，相邻动作之间强制等待 `inter_action_quiet_ms`（默认 300 ms）。
- 网关对每条动作返回精确执行窗口 `[accepted_at_ms, finished_at_ms]`（宿主时间基准，或由 `loom-eval` 本地在请求发出前/返回后以 `time.time() * 1000` 同步记录作双保险校验）。
- 动作返回后再等待 `post_action_settle_ms`（让 L4 尾包通过 WebSocket 到达），然后从 `TouchSource` 缓冲区抽取所有满足：
  `window_start = accepted_at_ms - pad_before_ms` 到 `window_end = finished_at_ms + pad_after_ms`
  且属于目标 `phone_id` 的事件，归因给当前 `trace_id`。
- 抽取完毕后，该时间边界之前的旧事件从队列丢弃，彻底杜绝跨指令串扰。
- 若网关因 `SAFETY_VIOLATION` 返回 422 或通信失败，该条记录标记为 `rejected` / `error`，不进入成功动作的误差均摊，单独计入异常明细。

## 3. L2 理论坐标逆投影

评测器在启动时调用 `GET /api/v1/racks/{rack_id}/slots` 获取目标槽位的 `screen_resolution` 和 `calibration_points`（4 组 `pixel` ↔ `physical_mm`）。本地 `loom_eval.projection.CoordinateMapper` 校验两组点均按严格凸四边形的顶点顺序排列，分别做 Hartley 归一化，再用 NumPy 求解 8×8 DLT 方程组。若归一化后的系数矩阵条件数非有限或大于 `1e8`，则拒绝该标定。

- 将 L2 `plan_snapshot.segments` 中的毫米坐标 `(X_mm, Y_mm)` 逆映射为理论像素 `(u_l2, v_l2)`。
- 同时将 L4 实际像素 `(u_l4, v_l4)` 正映射为物理毫米 `(X_l4, Y_l4)`。
- 这样每一项空间指标都能同时精确给出 **像素值 (px)** 和 **物理毫米值 (mm)**。

## 4. 源码目录蓝图

```text
src/loom_eval/
├── __init__.py
├── config.py                 # 配置模型、默认值、resolve_eval_config_path 寻路、suite 加载
├── schemas.py                # L1/L2/L3/L4、ActionRecord、Metrics、Report、Diff Pydantic 模型
├── gateway_client.py         # 对接 loom-gateway REST + WS /events（含 trace_id 与重试保护）
├── clock_sync.py             # NTP 风格时钟偏移与 RTT 估算纯逻辑
├── attribution.py            # 静默窗口归因、笔画切分（strokes）、断触/粘手/漏点判定
├── projection.py             # 本地四点单应性映射与 L2 轨迹提取
├── metrics.py                # 九宫格、离散 Fréchet、法向误差、速度相关性、时序回归、电磁铁建议
├── runner.py                 # BenchmarkRunner（编排 4 大模式、串行执行、L1-L4 打包）
├── diff.py                   # 两次 report.json 对比回归分析引擎
├── cli.py                    # Typer CLI: run / serve-target / diff / validate-config
├── sources/
│   ├── __init__.py
│   ├── base.py               # TouchSource Protocol 与标准 TouchEvent 模型
│   ├── virtual_stage.py      # 对接 virtual-loom-3d :8770 (/ws/mock-phone 与 /ws/stage)
│   ├── web_target.py         # 内置 FastAPI :8780 电子靶纸服务端 + WebTargetTouchSource
│   └── replay.py             # 内存合成/回放源（用于离线单测与尺子自检）
├── suites/
│   ├── __init__.py
│   └── builder.py            # 根据 suite.yaml + screen_resolution 生成标准化测试指令序列
├── report/
│   ├── __init__.py
│   ├── json_writer.py        # 输出 report.json（带 schema_version）
│   ├── svg_charts.py         # 纯 Python 矢量 SVG 生成器（九宫格误差图、滑动叠图、速度曲线、时序图）
│   └── html_writer.py        # 生成离线单文件白底工程风 report.html（及 diff.html）
└── target_web/
    ├── index.html            # 零构建全屏电子靶纸页面
    └── target.js             # PointerEvent + getCoalescedEvents + ClockSync + Capacitor 桥接
```
