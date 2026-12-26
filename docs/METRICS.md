# 量化指标与门禁算法规范 (METRICS)

所有核心指标采用纯 NumPy 实现，严禁引入 SciPy 或重型科学计算库。

---

## 1. 基础前置：笔画切分与异常判定（`attribution.py`）

对于每条归因到 `trace_id` 的有序 L4 事件列表 $E = [e_1, e_2, \dots, e_k]$（按 `t_host_ms` 升序）：

- 将连续的 `down -> move* -> up` 切分为独立笔画（`TouchStroke`）。
- 异常分类：
  - **漏点（`missed`）**：动作在网关执行成功（`status == "completed"`），但窗口内无任何 `down` 事件（$|\text{strokes}| == 0$）。
  - **断触（`split`）**：单条点击或滑动动作窗口内出现 $\ge 2$ 条独立笔画（$|\text{strokes}| \ge 2$）。
  - **粘手（`stuck`）**：出现未闭合的 `down`（无对应 `up` 或以 `cancel` 异常结束），或出现无前置 `down` 的孤立 `move`/`up`。
- 当存在多条笔画时，选取点数最多（若相同则选持续时间最长）的笔画作为主笔画用于几何误差估算，同时在异常统计中如实记为 `split`。

---

## 2. 九宫格标定精度（`grid_accuracy`）

对每个已捕获主笔画的点击动作 $i = 1, \dots, N$：

- **L1 意图坐标**：$(u_{L1,i}, v_{L1,i})$（来自 `intent.pixel_xy`）。
- **L2 理论落点**：从 `plan_snapshot.segments` 中提取 `z_down` 前最后一个 `rapid` 段的 `target_xy_mm = (X_{L2,i}, Y_{L2,i})`，通过 $H^{-1}$ 逆投影得到 $(u_{L2,i}, v_{L2,i})$。
- **L4 实际落点**：主笔画的 `down` 点坐标 $(u_{L4,i}, v_{L4,i})$，通过 $H$ 正投影得到物理坐标 $(X_{L4,i}, Y_{L4,i})$。

### 2.1 执行误差（`L4 vs L2`，参与门禁）
- 像素偏差向量：$\Delta u_i = u_{L4,i} - u_{L2,i}$，$\Delta v_i = v_{L4,i} - v_{L2,i}$，$e_{\text{px},i} = \sqrt{\Delta u_i^2 + \Delta v_i^2}$。
- 物理偏差向量：$\Delta x_i = X_{L4,i} - X_{L2,i}$，$\Delta y_i = Y_{L4,i} - Y_{L2,i}$，$e_{\text{mm},i} = \sqrt{\Delta x_i^2 + \Delta y_i^2}$。
- 聚合指标：
  - $\text{RMS}_{\text{px}} = \sqrt{\frac{1}{N}\sum_{i=1}^N e_{\text{px},i}^2}$，$\text{RMS}_{\text{mm}} = \sqrt{\frac{1}{N}\sum_{i=1}^N e_{\text{mm},i}^2}$
  - $\text{Max}_{\text{px}} = \max_i e_{\text{px},i}$，$\text{Max}_{\text{mm}} = \max_i e_{\text{mm},i}$
  - 系统性平移偏置向量：$\text{bias}_{\text{px}} = (\overline{\Delta u}, \overline{\Delta v})$，$\text{bias}_{\text{mm}} = (\overline{\Delta x}, \overline{\Delta y})$
  - 残余旋转角估计（可选诊断项）：用 2D Procrustes / Kabsch 最小二乘估计点集 L2 → L4 的刚体偏角 `estimated_rotation_deg`，方便一眼判断是不是手机放歪了。

### 2.2 规划偏移（`L2 vs L1`，仅作观测）
- 统计 $e_{\text{plan,mm},i} = \|(X_{L2,i}, Y_{L2,i}) - H(u_{L1,i}, v_{L1,i})\|_2$ 的均值与最大值，仅展示不触发 FAIL。

---

## 3. 轨迹保真度（`swipe_fidelity`）

对每条已捕获主笔画的滑动动作：

- **L2 理论折线 $P = [p_1, \dots, p_m]$**：提取 `z_down` 起点及后续到 `z_up` 前所有 `linear` 段的 `target_xy_mm`，逆投影为像素点列；同时按各段 `duration_ms` 计算累计时间轴与每段理论速度。
- **L4 实际折线 $Q = [q_1, \dots, q_n]$**：主笔画的全部 `(u, v, t_host_ms)` 采样点列（同时保留正投影毫米点列）。

### 3.1 执行保真度指标（`L4 vs L2`，参与门禁）
1. **离散 Fréchet 距离**（px 与 mm）：
   计算前在 L2 与 L4 折线副本上逐段等距细分，保留原始顶点，步长不超过 0.5 mm 或 8 px。这样可减少两侧采样间距不同引入的误差。插值点仅用于 Fréchet 距离，不计入采样率、速度或触控时序。
   标准动态规划递推（$O(mn)$）：
   $$ca(i, j) = \max\Big(\|p_i - q_j\|_2,\; \min(ca(i-1,j),\; ca(i-1,j-1),\; ca(i,j-1))\Big)$$
2. **平均 / 最大法向误差（Point-to-Polyline Distance）**（px 与 mm）：
   对每个 L4 点 $q_j$，计算其到 L2 所有线段 $\overline{p_k p_{k+1}}$ 的最短欧氏距离 $d_j$，取均值 `mean_normal` 与最大值 `max_normal`。
3. **采样率与密度**：
   - `sample_rate_hz` = $(n - 1) / \max((t_n - t_1) / 1000, 10^{-3})$（当 $n \ge 2$）。
   - `point_count` = $n$。
4. **瞬时速度剖面皮尔逊相关系数 $r$**：
   - 分别从 L2（基于段长与 `duration_ms`）和 L4（基于相邻采样点位移与时间差，过滤 $\Delta t < 1\text{ ms}$ 的重复时间戳）构建归一化时间 $\tau \in [0, 1]$ 上的速度曲线。
   - 在 $B = 20$ 个等距归一化时间桶上进行线性插值重采样，得到向量 $v_{L2}, v_{L4} \in \mathbb{R}^{20}$。
   - 计算皮尔逊相关系数 $r = \text{corr}(v_{L2}, v_{L4})$（若任一向量方差接近 0，返回 `0.0` 并附注原因）。

### 3.2 规划拟人化观测（`L2 vs L1`，仅作观测）
- 计算 L2 理论折线相对 L1 起终点直线的最大法向弯曲量 `planned_max_arc_mm`，确认拟人化贝塞尔弧度生效。

---

## 4. 时序与电磁铁标定（`timing_solenoid`）

对梯度按压测试中的每条成功点击 $j = 1, \dots, M$：

- **规划停留时长 $D_{\text{req},j}$**：从 L2 `plan_snapshot.segments` 中累计 `z_down` 之后、`z_up` 之前所有 `dwell` 段的 `duration_ms`（注意：不要只看 L1 请求值，确保真实反映编译器下发给 GRBL 的停留时长）。
- **实际接触时长 $D_{\text{obs},j}$**：主笔画 $t_{\text{up},j} - t_{\text{down},j}$。
- **单点误差**：$\Delta D_j = D_{\text{obs},j} - D_{\text{req},j}$。

### 4.1 聚合与回归指标
- **平均偏置（`mean_dwell_bias_ms`）**：$\overline{\Delta D} = \frac{1}{M}\sum \Delta D_j$。
- **均方根误差（`dwell_rmse_ms`）**：$\sqrt{\frac{1}{M}\sum \Delta D_j^2}$。
- **线性回归（$D_{\text{obs}} = a \cdot D_{\text{req}} + b$）**：普通最小二乘求斜率 $a$ 与截距 $b$。
  - $a$ 显著偏离 1.0 说明时钟缩放或固件定时异常；
  - $b$ 直接反映机械吸合/回弹延迟的净配置偏差：
    $$b \approx (t_{\text{engage,cfg}} - t_{\text{engage,real}}) + t_{\text{release,real}}$$
- **电磁铁校准建议（输出到报告）**：
  - 给出实测净偏置 `net_contact_bias_ms = b`。
  - 若 $|b| > 5\text{ ms}$，给出明确的自然语言配置调整建议（例如：实测接触偏长 `+18.4 ms`，建议检查并调低 `engage_delay_ms` 或结合高速录像拆分 `release_delay_ms`；实测接触偏短 `-14.2 ms`，说明硅胶头下压滞后于配置值，建议调高 `engage_delay_ms` 约 `14 ms`）。
- **高频连点（`burst`）**：统计连点成功率、是否触发 `SAFETY_VIOLATION` 冷却拦截，以及实测相邻点击间隔（`t_down[k+1] - t_up[k]` 最小值与均值）。

---

## 5. 触控完整性与异常体检（`touch_health`）

汇总整次评测中所有网关执行成功（`status == "completed"`）的动作总数 $T$：

- `miss_rate` = 漏点数 / $T$
- `split_touch_rate` = 断触数 / $T$
- `stuck_touch_rate` = 粘手数 / $T$
- `contact_area_cv`：采集源支持接触面积时，逐点取正值的 `touch_major` 与 `touch_minor` 的乘积作为椭圆面积比例量。仅一轴为正时取该轴值，两轴均无效时跳过该点。对有效样本计算变异系数 $\text{CV} = \sigma / \mu$。不支持或无有效样本时输出 `null`，报告显示 `N/A` 且不计入 FAIL。

---

## 6. 门禁判定逻辑（`PASS` / `FAIL`）

- 每个启用的评测模块（`grid_accuracy`、`swipe_fidelity`、`timing_solenoid`、`touch_health`）对照 `config.thresholds` 逐条校验，全通过为 `PASS`，任一越限或该模块有效样本数为 0 则为 `FAIL`。
- 任一动作未完成时，总判定为 `FAIL`。拒单和执行错误分别在 `checks` 中记录为 `touch_health.rejected_actions` 和 `touch_health.error_actions`，即使关闭触控健康统计也生效。未完成动作不参与成功样本的误差和异常率计算。
- 连点触发安全拦截时，`timing_solenoid.burst_safety_violation` 独立判为 `FAIL`。
- 只有全部动作完成、所有启用模块通过，且未发生硬件报警、触控源中断或连点安全拦截时，总状态才为 `PASS`。
