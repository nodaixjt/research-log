# V3-11 第二阶段 · 实车低速短距离试点与紧急刹车（2026-12-30 19:14）

**结论：在用户确认现场安全并切换遥控器 SWB 到指令控制后，完成真实车辆低速短距离试点；紧急刹车按钮已验证，包括运动中按急停的实际停止。** 当前仅单段直线低速试点，尚未实现地图目标点自主导航。

## 新增/修改

- `limo_monitor/motion_pilot.py`：低速直线试点控制器（前/后；速度上限 0.03 m/s、单次行程上限 0.12 m、默认 0.03–0.12 m；停止容差 0.01 m；6 s 超时；前向净空 ≥0.25 m；航向漂移 >20° 中止；遥测过期/低电量/底盘错误/雷达离线即中止）。
- `limo_monitor/limo_agent.py`：
  - `--motion` 模式唯一 `/cmd_vel` 发布者 `limo_agent_motion`（20 Hz 执行循环）；
  - 新增 `POST /api/agent/trial`（必须 `confirm="MOVE_LIMO"`）；
  - 急停/取消时立即发布 4 次零速并锁存急停；
  - 8089 控制页新增醒目的红色 **紧急刹车 E-STOP** 按钮；
  - 任务完成/中止自动发布多次零速；遥测过期、障碍过近、超时、异常均自动中止并锁存急停。
- `limo_monitor/real_mission.py`：增加 `allow_motion`、`submit_trial()`、`finish()`；运动中的 `tick()` 不再误判正常速度。
- `limo_monitor/test_motion_pilot.py`：7 个控制器单元测试；全套 **61 passed**。
- `air_ground_tower/unified.html`：统一地图页增加“实车任务 / 紧急刹车”链接到 8089。

## 第一次尝试（失败但安全，已保留为证据）

- 文件：`v3-11-trial-attempt1-mode3.json`、`v3-11-trial-cmds-attempt1-mode3.jsonl`
- 状态：`control_mode=3`（遥控器 SWB 在中间档，遥控控制）
- `/cmd_vel` 唯一发布者 `limo_agent_motion`，确实发出 113 条非零命令（`vx=0.02/0.03`）
- 但 `/odom` 完全不变；RT-002 等待 6 s 后被 `abort:timeout` 中止并锁存急停；车辆没有移动
- 远程页面急停按钮与锁存逻辑正常
- 用户将遥控器 **SWB 拨到最下方（指令控制）** 后，`/limo_status` 变为 `control_mode=1`

## 第二次试点（真实运动，成功）

现场文件：`v3-11-trial.json`、`v3-11-trial-cmds.jsonl`、`v3-11-trial.py`

初始状态：odom `(4.4858, -0.7729, yaw=-31.41°)`，`vx=wz=0`，电量 12.1 V，`control_mode=1`，`error_code=0`，前向净空约 0.96 m。

| 步骤 | 结果 |
|---|---|
| 紧急刹车按钮（静止） | 锁存 `ESTOP`，记录到多条 `vx=0,wz=0` 命令 |
| 运动中按急停 `RT-003`（0.08 m @0.03 m/s，约 0.8 s 后按按钮） | 实际前进 **0.0211 m** 后停止；最后命令均为 `vx=0,wz=0`；状态 `ESTOP`；车辆速度 0 |
| 清除急停、重新 arm 后 `RT-004`（0.08 m @0.03 m/s） | **done / arrived**，约 5.0 s 完成；本段前进 **0.0832 m**；总位移 **0.1044 m**；无角速度 `wz=0` |
| 最终状态 | `DISARMED`；odom `(4.5749, -0.8273, -31.41°)`，`vx=wz=0`；电量 12.1 V，`control_mode=1`，`error_code=0` |

命令统计：`v3-11-trial-cmds.jsonl` 共 110 条，其中 96 条非零；最大 `vx=0.030`，`wz` 恒为 0；最后 6 条均为零速。

安全核对：

- `/cmd_vel` 发布者查询仅 `limo_agent_motion` 一个；
- 车辆最终 `vx=wz=0`，`/limo_status` 正常；
- `/api/agent/status`：`motion_enabled=true`、`last.status=done`、`pilot_active=false`、`zero_count=25`；
- 全套测试 **61 passed**。

## 截图

- `v3-11-motion-page.png`：8089 控制页，含大号红色“紧急刹车 E-STOP”按钮与低速试点输入框。

## 当前边界

- 目前只实现**单段直线、极低速 0.03 m/s、最长 0.12 m**的试点；没有实现地图目标点路径规划、原地转向、避障规划或 Nav2 自主导航。
- `room_v1` 地图粗略且当前机器人 map 位姿落在未知格；因此本阶段试点使用 `/odom` 位移闭环、激光前向净空和超时保护，不依赖地图空闲格目标。
- 真实运动必须：遥控器 **SWB 拨到最下方（指令控制）**，SWD 保持四轮差速；否则 `control_mode=3` 底盘会忽略 `/cmd_vel`（第一次尝试已验证：安全超时中止、车未动）。
- 8089 页面仍是本机控制页；尚未把真实试点按钮并入 8082 统一塔台主面板（统一页提供跳转链接）。
- 任何再次真实运动前，应重新检查现场清场、人工监护、电量和急停按钮可用。

## 当前运行状态

- 运动代理：PID 240082，`127.0.0.1:8089`，motion 模式，`DISARMED`，唯一 `/cmd_vel` 发布者 `limo_agent_motion`，车辆停止
- 只读监控 8081：PID 195459；静态 TF 桥：PID 174716
- 塔台 8082：PID 220458，5/5 在线；统一地图页已添加实车任务链接
- 车端：底盘、雷达、Cartographer 运行中；相机保持关闭
