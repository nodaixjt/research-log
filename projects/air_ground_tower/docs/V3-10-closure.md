# V3-10 结项说明 · 实车与地图坐标叠加（只读）

**结论：V3-10 以“粗略地图 + 只读叠加”验收完成。** 不追求导航级地图质量，`room_v1` 作为默认底图保留；`room_v2` 作为第二轮对照保留。未发送任何运动控制指令。

## 已交付

1. **地图**
   - 默认底图：`docs/limo-20261230/maps/room_v1.yaml` / `room_v1.pgm`（人工低速第一圈，277×290，0.05 m/格，origin `[-3.8, -5.26]`）。
   - 对照地图：`room_v2.yaml` / `room_v2.pgm`（第二圈，308×367，origin `[-1.85, -6.54]`）；另有 occ45/occ55/scale 变体。第二圈未闭环、墙体轮廓未优于第一圈，因此不替换默认底图。
   - 采集记录：`mapping-timeline-v1.jsonl`、`mapping-timeline.jsonl`；分析报告 `V3-10-第一版地图.md`、`V3-10-第二版地图对比.md`。
2. **TF 与坐标**
   - 静态 TF（A 侧只读桥 `static_tf_bridge.py`，PID 174716，仅发 `/tf_static`）：
     - `base_link→laser_link (0.18,0,0)`
     - `base_link→camera_link (0.18,0,0.18)`
     - `base_link→imu_link (0,0,0)`
   - 运行时完整链：`map→odom→base_link→laser_link`（`map→odom` 由 Cartographer 发布）。
   - 已知缺口：`camera_link→camera_color_optical_frame/camera_depth_optical_frame` 未校准，不影响激光叠加，留待后续相机投影时补。
3. **只读叠加页面**
   - `http://127.0.0.1:8081/map-view`（`monitor.py` PID 195459）：底图 + LIMO 箭头 + odom 历史轨迹 + `/scan` 点（近距红/黄/青）+ 位姿/状态/TF 显示。
   - 接口：`GET /api/map`、`GET /map-image.png`；`/api/state`、`/api/scan`、`/api/camera` 等原有只读接口保留。
   - 叠加验证样本：`v3-10-map-overlay.png`、`v3-10-map-overlay.json`。
4. **质量与边界**
   - 地图为人工低速单圈粗略地图：墙体断续、有拖尾/毛刺，**只能做坐标叠加/范围示意，不能作为导航安全底图**。
   - 停止 Cartographer 后 `map→odom` 不再更新，叠加页会显示等待 TF，不会伪造位置。
   - 相机驱动建图期间已停止；V3-09 摄像头证据已单独归档。`/cmd_vel` 发布者为空，车体静止。
5. **测试**
   - `pytest test limo_monitor` 及全套测试 **44 passed**；新增 `limo_monitor/test_mapview.py`。

## 仓库归档

- V3-09 摄像头：`projects/air_ground_tower/docs/V3-09-camera-readonly.md`、`v3-09-camera-5fps-page.png`、`snapshots/air_ground_v3-09-camera_20261230_181209.zip`
- V3-10 叠加：`projects/air_ground_tower/docs/V3-10-map-overlay.md`、`v3-10-map-overlay.png`、`snapshots/air_ground_v3-10_20261230_184718.zip`

## V3 清单当前状态

| 编号 | 任务 | 状态 |
|---|---|---|
| V3-01 | 多个独立模拟设备节点 | 暂缓（A+B 实验已有独立进程实现） |
| V3-02 | 电脑 A 与 LIMO 跨主机通信 | ✅ |
| V3-03 | 实车位置与速度接入 | ✅ |
| V3-04 | 实车独立监控页面 | ✅ |
| V3-05 | 实车接入综合塔台 | ✅ |
| V3-06 | 电池电压与底盘状态 | ✅ |
| V3-07 | IMU 实时姿态监控 | ✅ |
| V3-08 | 激光雷达二维可视化 | ✅ |
| V3-09 | 摄像头实时画面 | ✅ |
| V3-10 | 实车与仿真地图坐标统一 | ✅（粗略地图只读叠加，已验收） |
| V3-11 | 塔台安全下发实车任务 | 暂缓（用户目标，需另行设计安全联锁） |

## 后续可选

- 相机光学帧标定与相机画面投影到地图；
- 需要导航级地图时，重做小范围严格闭环 `room_v3`；
- 若进入 V3-11，先设计低速限幅、急停、唯一 `/cmd_vel` 控制源和人工接管。
