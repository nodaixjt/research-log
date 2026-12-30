# V3-11 第一阶段 · 实车任务安全联锁与干跑（2026-12-30）

**状态：第一阶段完成；只实现安全联锁、只读遥测汇总和干跑受理，不发布 `/cmd_vel`，不驱动真实车辆。** 真实运动需要在第二阶段另行确认和验收。

## 实现

- `limo_monitor/real_mission.py`：纯逻辑 `MissionGate`
  - 默认 DISARMED；必须显式 arm；
  - 受理前检查：`map_tf_not_live`、`pose_stale`、`status_stale`、`battery_low`、`base_error`、`scan_unavailable`/`scan_stale`、`vehicle_moving`、`goal_not_free`、`goal_too_far`；
  - 锁存急停：`trigger_estop()` 清 arm 并取消任务；`clear_estop()` 必须 `CLEAR_ESTOP` 确认；
  - 干跑任务状态 `dry_run`，`motion_sent=false`；
  - `tick()` 在遥测丢失/低电量/移动时中止干跑任务；
  - `motion_enabled` 恒为 False；非干跑构造仍不发布运动，仅返回 `armed_waiting_implementation`。
- `limo_monitor/limo_agent.py`：127.0.0.1:8089 本机 HTTP 安全代理
  - 从 8081 `/api/map`、`/api/state` 只读轮询；
  - 不创建任何 ROS 发布者；不连接 `/cmd_vel`；
  - 读取 `room_v1.yaml/pgm`，目标点必须在地图空闲区且有约 0.10 m 净空；
  - 默认 `max_goal_distance=0.5 m`、`min_battery=12.0 V`、`max_data_age=0.5 s`、`max_speed=0.05 m/s`、`max_wz=0.05 rad/s`、`min_scan_hz=5.0`；
  - 接口：`GET /`（干跑控制页）、`GET /api/agent/status`、`POST /api/agent/arm`、`POST /api/agent/mission`、`POST /api/agent/cancel`、`POST /api/agent/estop`、`POST /api/agent/clear_estop`。
- `limo_monitor/test_real_mission.py`：9 个单元测试（未 arm 拒绝、arm+干跑、遥测过期/低电量/移动/扫描离线/目标占用/目标过远、急停锁存与确认清除、取消、重复任务拒绝、遥测丢失自动中止、运动模式确认门）。

## 现场取证（19:06，真实数据）

| 步骤 | 结果 |
|---|---|
| 初始状态 | `DISARMED`，遥测 live，`motion_enabled=false` |
| 未 arm 提交 | HTTP 409，`reasons=['not_armed']`，无任务创建 |
| arm | `ARMED` |
| 提交干跑目标 `(3.413, 3.362)`（距当前 map 位姿约 0.36 m，空闲区） | HTTP 200，`RM-001`，`status=dry_run`，`motion_sent=false` |
| 等待 2 秒观察 | 任务仍为 dry_run；真实遥测 `vx=0.0, wz=0.0`，车辆静止 |
| 取消 | `ok=true`，状态回到 `ARMED` |
| 锁存急停 | `ESTOP`，arm 被清零；再次提交被拒 `['estop_latched','not_armed']` |
| 错误口令清除 | `ok=false`，保持 ESTOP |
| `CLEAR_ESTOP` 清除 | `ok=true`，`armed=false` |
| 最终 disarm | `DISARMED` |

**运动安全核对：**

- 取证全过程后，域 2 `/cmd_vel` 发布者查询 **3 次均为 `[]`**，只有 `limo_base` 订阅；
- 车辆 `/api/state` 末态 `vx=0.0, wz=0.0`，电量约 `12.2 V`；
- 代理 `cmd_vel_publisher=false`，`motion_enabled=false`；
- 全套测试 **53 passed**（原 44 + 新增 9）。

## 证据文件

- `v3-11-01-before.json` … `v3-11-09-final.json`、`v3-11-summary.json`
- `v3-11-dryrun-check.py`（现场干跑脚本）
- `v3-11-dryrun-page.png`（8089 干跑控制页截图）

## 尚未实现 / 下一步（V3-11 第二阶段，需另行确认）

1. **定位与导航架构**：当前只有 Cartographer 建图/重定位链路；不能假设已有安全可用的 Nav2 自主导航。需要先确认车辆端定位方案（例如 Cartographer 纯定位或 AMCL + Nav2）以及地图质量是否足够。
2. **真实运动执行器**：单独实现唯一 `/cmd_vel` 发布者，带速度限幅、看门狗、超时停车、取消/急停立即发零速度，以及人工接管；在此之前不创建真实 `/cmd_vel` 发布者。
3. **实物安全**：首次运动建议清场、有人监护、低速限幅（例如 ≤0.05 m/s）、短距离单目标试点；必要时先架空轮子验证方向与停车。
4. **塔台 GUI 集成**：第二阶段再把干跑/运动任务按钮接入统一视图；目前 8089 仅本机干跑页。

## 当前运行状态

- 安全代理 PID 229040，`127.0.0.1:8089`（干跑，无 `/cmd_vel` 发布者）
- 只读监控 8081：PID 195459；静态 TF 桥：PID 174716
- 塔台 8082：PID 220458，5/5 在线
- 车端：底盘、雷达、Cartographer 运行中；相机保持关闭；车静止
