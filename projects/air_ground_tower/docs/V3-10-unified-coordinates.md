# V3-10 剩余部分 · 真实地图与仿真坐标统一（只读）

**结论：补齐完成。** 在仿真塔台 8082 中新增只读统一坐标视图 `/unified-view`：把真实实验室地图 `room_v1` 以 1:1 米制锚定到仿真 100m×100m 地图，并在同一坐标系中同时显示 5 台仿真设备、真实 LIMO 位置、历史轨迹和真实雷达点。未发送任何真实或仿真控制指令。

## 坐标统一方案

- 真实地图：`room_v1`，277×290 像素，0.05 m/格，origin `[-3.8, -5.26]`，尺寸 13.85×14.5 m。
- 锚定变换（真实 `room_v1` 地图 → 仿真 100m 地图）：
  - `x_sim = x_room + 63.8`
  - `y_sim = y_room + 9.26`
  - `yaw_sim = yaw_room`
  - 比例 1:1（1 m = 1 m），旋转 0°。
- 真实地图在仿真地图中的范围：`[60.0, 4.0]` 起，宽 13.85 m、高 14.5 m，落在仿真地图无仿真障碍、无初始设备的空白区域。

## 实现

- `tower_server.py`：
  - 常量 `UNIFIED_TX=63.8`、`UNIFIED_TY=9.26`、`UNIFIED_THETA_DEG=0`；
  - 只读代理读取 8081 `/api/map` 与 `/map-image.png`，转换机器人和扫描点坐标；
  - 新增 `GET /unified-view`、`GET /api/unified`、`GET /api/unified/map.png`；原有 split 端点 `/api/limo`、`/api/scan` 保持 simulation_only 不变；
  - `api_unified()` 返回仿真设备/摘要、真实地图矩形、真实 LIMO 的 room/sim 位姿、真实雷达点和轨迹、坐标变换说明。
- `unified.html`：100m×100m 仿真地图画布，绘制仿真障碍、仿真 UAV/UGV、真实地图 PNG 叠加块、真实 LIMO 箭头、轨迹与雷达点；侧栏列出仿真设备；显示坐标变换公式与只读说明。
- `dashboard.html` 顶栏增加「统一地图视图」链接；`setup.py` 打包 `unified.html`。

## 实测（2026-12-30 19:00:23）

- 仿真塔台：PID 220458，8082，5/5 在线；`/api/unified` 返回 `ok=true`。
- 真实 LIMO：room `(4.062, 3.397, yaw=14.23°)` → sim `(67.862, 12.657, yaw=14.23°)`；真实雷达 217 点；`room_v1` 叠加范围 `[60.0, 4.0, 13.85, 14.5]`。
- 页面截图：`v3-10-unified.png`；API 样本：`v3-10-unified.json`。
- 全套测试 **44 passed**。

## 边界

- 这个变换是**文档化的显示锚定**（把真实地图放进仿真空白区），不是经过测绘的物理实验室与仿真园区之间的地理配准；两张地图因此统一到同一米制坐标系可叠加显示，但不代表仿真园区与真实实验室物理重合。
- `room_v1` 仍是人工单圈粗略地图，不能作为导航底图。
- 仍需 Cartographer 运行提供实时 `map→odom`；否则真实侧显示离线/等待 TF，但地图仍显示。
- 仅只读：`/unified-view` 不调用任何 POST，不发送 `/cmd_vel`，不改变真实或仿真任务；`/api/limo`、`/api/scan` 在 split 模式仍为只读隔离。
- 相机光学帧 `camera_link→camera_*_optical_frame` 未校准，本视图只用激光与位姿。
