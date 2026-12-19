# 报告数据模型与离线 HTML 视觉规范 (REPORT_DESIGN)

## 1. `report.json` 顶层结构（`schema_version: "1.0"`）

```json
{
  "schema_version": "1.0",
  "run_id": "eval_20261219_013000_a1b2",
  "created_at_iso": "2026-12-19T01:30:00Z",
  "overall_status": "PASS",
  "environment": {
    "gateway_url": "http://127.0.0.1:8760",
    "rack_id": "rack_01",
    "rack_driver": "virtual",
    "profile": "human_default",
    "phone_id": "phone_01",
    "screen_resolution": [1080, 2400],
    "touch_source": "virtual_stage",
    "supports_contact_area": false,
    "clock_sync": {
      "offset_ms": 0.0,
      "rtt_median_ms": 0.8,
      "rounds": 5
    }
  },
  "suite_name": "standard",
  "summary": {
    "total_actions": 28,
    "completed_actions": 28,
    "rejected_actions": 0,
    "hardware_alarms": 0,
    "duration_sec": 34.2
  },
  "checks": [
    {
      "module": "grid_accuracy",
      "metric": "rms_mm",
      "value": 0.42,
      "threshold": "<= 1.5",
      "unit": "mm",
      "status": "PASS"
    }
  ],
  "modules": {
    "grid_accuracy": {},
    "swipe_fidelity": {},
    "timing_solenoid": {},
    "touch_health": {}
  },
  "recommendations": [],
  "actions": []
}
```

- `actions` 数组保留每条指令的完整四层压缩快照（`trace_id`, `module`, `label`, `l1_intent`, `l2_projected_px`, `l2_mm`, `l3_execution`, `l4_strokes`, `anomalies`, `metrics`），确保仅凭单个 `report.json` 即可做 `loom-eval diff` 或二次离线分析。

---

## 2. 离线单文件 `report.html` 视觉规范

延续 `virtual-loom-3d` 的**极简白底工程报告风**（类似测试仪器自动导出的检验单），打开 3 秒内就能看清过没过、哪里偏了、怎么调。

### 2.1 硬性视觉规则
1. **彻底离线单文件**：全部 CSS 和 SVG 图表直接内联在 HTML 中，**严禁引用任何外部 CDN**（无 Google Fonts、无 Chart.js/ECharts CDN）。
2. **只做浅色白底风格**：
   - 页面背景：`#FFFFFF`，区块底色：`#F7F8FA`，边框：`1px solid #E5E7EB`
   - 主文字：`#111827`，次级说明：`#6B7280`
   - 状态色：`PASS` `#16A34A`（柔底 `#F0FDF4`）、`FAIL` `#DC2626`（柔底 `#FEF2F2`）、`WARN` `#D97706`（柔底 `#FFFBEB`）、`N/A` `#6B7280`（柔底 `#F3F4F6`）
   - 图表色：L1 意图虚线 `#9CA3AF`、L2 理论轨迹 `#2563EB`、L4 实测采样低速到高速渐变 `#0D9488 → #2563EB → #DC2626`、异常/断触标记 `#DC2626`
3. **禁止元素**：严禁深色模式、黑底、霓虹荧光色、发光阴影、渐变大按钮和多余动画。
4. **等宽对齐数字**：所有数值、坐标、误差、耗时必须使用等宽字体与 `font-variant-numeric: tabular-nums`。

### 2.2 页面信息架构（自上而下）
1. **顶部结论横幅**：大号 `PASS` / `FAIL` 徽章 + `run_id`、时间、机柜/驱动类型、目标手机、profile、时钟同步精度（offset/RTT）与总耗时。
2. **门禁指标汇总表**：按 4 个模块分组展示每个关键指标的实测值、门禁阈值、单位和 `PASS / FAIL / N/A` 徽章；紧接一行「调校建议卡片」（如电磁铁延迟校正值、系统平移偏置或偏角诊断）。
3. **九宫格标定误差图（内嵌 SVG）**：按手机真实长宽比绘制屏幕外框与安全区虚线，标注 L1 十字（浅灰）、L2 理论点（蓝圈）、L4 实测点（红/绿实点），并用放大误差箭头标出每个点的偏差向量；右侧附分点误差明细表与 L2 vs L1 拟人偏移摘要。
4. **滑动轨迹叠图与速度剖面（内嵌 SVG）**：
   - 左侧：整屏多条滑动叠图（L1 灰虚线、L2 蓝实线、L4 按速度着色的实测点，若有断触直接用红色叉号标出断点）。
   - 右侧：每条滑动的归一化速度剖面折线对比图（L2 蓝线 vs L4 橙/红线），附 Fréchet、法向误差、采样率与相关系数 $r$ 表格。
5. **时序与电磁铁标定图（内嵌 SVG）**：横轴 `L2 规划停留 (ms)`、纵轴 `L4 实测接触 (ms)` 的散点与拟合直线对比理想 $y=x$ 虚线，下方附梯度误差与高频连点结果表。
6. **触控健康与异常动作明细（可折叠 `<details>`）**：默认折叠原始 `actions` 明细，若有漏点/断触/粘手/拒单异常则自动展开高亮显示，方便直接拿 `trace_id` 回溯排查。
