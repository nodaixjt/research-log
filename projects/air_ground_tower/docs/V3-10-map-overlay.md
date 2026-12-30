# V3-10 · 实车与地图坐标叠加（只读，2026-12-30）

**结论：在 room_v1 地图上跑通了只读叠加验证。** 已形成完整 TF 链 `map → odom → base_link → laser_link`，8081 新增 `/map-view` 页面，实时把 LIMO 的位置、朝向、历史轨迹和 `/scan` 点叠加在已保存地图上；未发送任何运动指令。

## 实现

- `limo_monitor/monitor.py`：
  - 加载 `room_v1.yaml` + `room_v1.pgm`（默认，可由 `LIMO_MAP_YAML` 覆盖），只读文件，转成 PNG 提供 `/map-image.png`；
  - 使用 `tf2_ros.Buffer/TransformListener` 查询 `map→base_link`、`map→odom`、`map→laser_link`；
  - 新增 `GET /api/map`、`GET /map-view`、`GET /map-image.png`；
  - 维护 `/odom` 轨迹（5 cm 采样）并按 `map→odom` 投到 map 坐标系；将 `/scan` 每个有效回波按 `map→laser_link` 变换为 map 点。
- `limo_monitor/map_view.html`：深色只读页面，显示地图底图、LIMO 箭头、历史轨迹、雷达点（近距红/黄/青）、地图参数、实车位姿、odom 与雷达状态、TF 数值；不保存图像、不发送运动指令。
- 原 8081 遥测页页脚增加“打开实车地图叠加视图（V3-10 只读叠加）”链接。
- 新增 `limo_monitor/test_mapview.py`：验证地图 YAML/PGM 加载、PNG 元数据、无 TF 时返回 `tf` 原因、坐标变换公式、无 `/cmd_vel` 发布者。

## 实测结果

- 地图：`room_v1`，277×290，0.05 m/格，origin `[-3.8, -5.26]`。
- 当前 map 位姿：`x=1.265 m, y=1.834 m, yaw=9.05°`；odom 在线（age≈0.012 s）。
- TF：`map→odom [0.025, 0.212, 30.83°]`（Cartographer 更新后的值）。
- `/scan`：在线，约 10.1 Hz，212 个有效点，最近 0.258 m；点云已按 `map→laser_link` 投到地图，能看到青色点沿白色空闲区边界分布，车旁有红/黄近距点。
- 页面截图：`v3-10-map-overlay.png`；JSON：`v3-10-map-overlay.json`。
- 全套测试 **44 passed**。

## 边界

- `room_v1` 是人工低速单圈粗略地图：墙体不清晰、存在拖尾/毛刺，**只能做坐标叠加验证，不能作为导航安全底图**。
- 当前页面依赖 Cartographer 运行时的 `map→odom`；Cartographer 停止后 TF 超时会显示“等待 TF”，不会伪造位置。
- 摄像头光学帧 `camera_link→camera_*_optical_frame` 仍未补（不影响本页激光叠加）；未做 RGB/深度与地图投影。
- 仍为只读；`/cmd_vel` 发布者为空，未向实车下发任务或自动运动指令。

## 当前 V3-10 状态

| 子项 | 状态 |
|---|---|
| 实验室第一版地图 `room_v1` | ✅ 已保存（质量粗糙） |
| `base_link→laser/imu/camera_link` 静态 TF | ✅ |
| `map→odom→base_link→laser_link` | ✅ 运行时已齐 |
| 8081 地图只读叠加页面 | ✅ 已验收 |
| 精准/可导航地图 | 🟡 待第二轮更慢建图或地图清洗 |
| 相机光学帧 | 🟡 待校准 |
