# 外部与内部协议规范 (PROTOCOL)

## 1. 对接 `loom-gateway`（:8760）

### 1.1 读取槽位与标定
- `GET /api/v1/racks/{rack_id}/status`：跑测前健康检查，确认机柜处于 `idle`（若为 `alarm` 直接给出明确提示并中止，不擅自复位真机）。
- `GET /api/v1/racks/{rack_id}/slots`：读取目标 `phone_id` 的 `screen_resolution`、`calibration_points`、`safe_margin_mm`、`model_name`。

### 1.2 下发动作（强开 `include_plan`）
- `POST /api/v1/racks/{rack_id}/actions`
- 请求头必须携带 `X-Loom-Trace-Id: tr_eval_<run_short>_<seq:03d>`。
- 请求体：
  ```json
  {
    "intent": {
      "type": "tap",
      "phone_id": "phone_01",
      "pixel_xy": [540.0, 1200.0],
      "dwell_ms": 85.0
    },
    "options": {
      "profile": "human_default",
      "seed": 42,
      "dry_run": false,
      "include_plan": true
    }
  }
  ```
- 每次动作的 `seed`（当配置 `seed` 非空时）按 `base_seed + action_index` 递增，既保证单次跑测完全可复现，又避免同一次跑测里每次点击拿到一模一样的随机偏移。
- 响应体解析：保留 `trace_id`、`status`、`timing`、`execution`、`plan_snapshot`、`gcode_lines`。若存在冗余字段使用宽容解析（忽略未知字段）。

### 1.3 订阅事件总线（可选增强校验）
- `WS /ws/v1/racks/{rack_id}/events`
- 后台协程持续收集与本次跑测 `trace_id` 匹配的事件（`action.accepted`、`action.planned`、`action.completed`、`action.rejected`、`hardware.alarm`），用于核对事件完整性与捕获中途硬件报警。

---

## 2. 统一 L4 触控事件模型（`TouchSource` Protocol）

所有 L4 采集源输出统一结构的 `RawTouchEvent`：

```python
class RawTouchEvent(BaseModel):
    slot_id: str
    action: Literal["down", "move", "up", "cancel"]
    x_px: float
    y_px: float
    t_client_ms: float           # 采集源原始时间戳 (ms)
    t_host_ms: float             # 经时钟同步折算后的宿主时间戳 (ms)
    pointer_id: int = 0
    touch_major: float | None = None
    touch_minor: float | None = None
    pressure: float | None = None
    source: Literal["virtual_stage", "web_target", "native_bridge", "replay"]
```

`TouchSource` 协议：

```python
class TouchSource(Protocol):
    source_kind: str
    supports_contact_area: bool

    async def connect(self) -> None: ...
    async def disconnect(self) -> None: ...
    async def sync_clock(self) -> ClockSyncResult: ...
    def drain_events(
        self,
        slot_id: str,
        start_host_ms: float,
        end_host_ms: float,
    ) -> list[RawTouchEvent]: ...
```

---

## 3. `VirtualStageTouchSource`（对接 `virtual-loom-3d` :8770）

用于直接评测 `loom-gateway` + `virtual-loom-3d` 的 `web_mock` 槽位，无需任何安卓模拟器。

- **主通道（`channel: "mock_phone"`）**：连接 `ws://<daemon_host>:8770/ws/mock-phone/{slot_id}`。
  - 实现前请先核查本地 `../virtual-loom-3d/backend/src/virtual_loom/routes/mock_phone.py`（若存在）中真实下发给假手机的 JSON 结构。
  - 兼容解析以下常见触控字段命名：
    - 事件动作：`action` / `kind` / `phase`（映射到 `down` / `move` / `up` / `cancel`）
    - 像素坐标：`(u, v)` 或 `(x_px, y_px)` 或 `(x, y)`
    - 时间戳：`ts_ms` / `timestamp_ms`（若缺失则取宿主接收时刻 `time.time() * 1000`）
- **备选通道（`channel: "stage"`）**：连接 `ws://<daemon_host>:8770/ws/stage`，仅消费 JSON 文本帧（忽略 20B 相机二进制帧），解析触控状态跳变或 `touch` 事件并过滤目标 `slot_id`。
- `supports_contact_area = False`（虚拟假手机无物理接触椭圆）。

---

## 4. `WebTargetTouchSource`（内置 `:8780` 电子靶纸协议）

用于真实物理手机或安卓模拟器（Chrome 全屏打开，或未来 Capacitor 原生壳）。

### 4.1 HTTP 路由
- `GET /target?slot=phone_01&w=1080&h=2400`：返回全屏电子靶纸 `index.html`（`w` / `h` 为目标设备物理逻辑分辨率，若省略则按 `window.innerWidth * dpr` 估算并允许页面从服务端配置读取）。
- `GET /target/assets/target.js`：返回纯原生 JS 采集脚本。
- `GET /api/target/status`：返回当前已连接的槽位、时钟同步状态与客户端屏幕元数据。

### 4.2 WebSocket 协议：`WS /ws/target/{slot_id}`

1. **客户端注册（Client → Server，连接建立后立即发送）**：
   ```json
   {
     "type": "hello",
     "slot_id": "phone_01",
     "viewport_css": [360, 800],
     "device_pixel_ratio": 3.0,
     "screen_px": [1080, 2400],
     "native_bridge": false,
     "user_agent": "..."
   }
   ```
   服务端可根据配置的槽位 `screen_resolution` 校验并下发 `hello_ack`，包含权威目标分辨率 `[W, H]`，前端将 CSS 坐标 `(clientX, clientY)` 线性映射到 `[0, W] × [0, H]`，消除不同浏览器缩放或 DPR 取整带来的系统比例误差。

2. **时钟同步握手（Server ↔ Client，5 轮）**：
   - Server → Client: `{"type": "sync_ping", "seq": 1, "t1_host_ms": 1765012345000.0}`
   - Client → Server: `{"type": "sync_pong", "seq": 1, "t1_host_ms": 1765012345000.0, "t2_client_ms": 1765012345312.4, "t3_client_ms": 1765012345312.6}`

3. **高频触控事件流（Client → Server）**：
   - 前端监听 `pointerdown`、`pointermove`、`pointerup`、`pointercancel`，在 `pointermove` 中优先展开 `event.getCoalescedEvents()`（拿全 120Hz/240Hz 原始点），并尽可能结合 `TouchEvent` 的 `radiusX`/`radiusY` 填充 `touch_major`/`touch_minor`。
   - 预留原生桥接入口 `window.__LOOM_NATIVE_TOUCH__`：若未来包进 Capacitor 原生壳，原生 Android `MotionEvent` 可直接注入真实 `touchMajor` / `touchMinor` 并标 `native_bridge: true`。
   - 单条或批量上报格式：
     ```json
     {
       "type": "touch_batch",
       "slot_id": "phone_01",
       "events": [
         {
           "action": "down",
           "x_px": 541.2,
           "y_px": 1198.6,
           "t_client_ms": 1765012346100.5,
           "pointer_id": 1,
           "touch_major": 18.4,
           "touch_minor": 16.2,
           "pressure": 0.5
         }
       ]
     }
     ```
   - `supports_contact_area`：仅当本次跑测收到的事件中存在有效非空 `touch_major` / `touch_minor`（且不全为常量 0）时为 `True`，否则为 `False` 并在报告中标 `N/A`。

4. **靶纸视觉提示（Server → Client，可选轻量指令）**：
   - `{"type": "clear_canvas"}`：每组测试开始前清空靶纸残留迹线。
   - `{"type": "show_targets", "points_px": [[162, 360], ...]}`：在电子靶纸白底上画出淡灰十字靶心，方便肉眼直观看硅胶头打偏了多少。
