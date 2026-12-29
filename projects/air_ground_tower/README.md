# air_ground_tower — 空地协同集群塔台（二维 GUI 演示）

面向石油巡检场景的空地协同无人集群塔台原型：**一个浏览器里的二维塔台界面 + ROS 2 节点 + A* 路径规划 + 任务下发确认 + 设备失联自动改派**。

老师 12 月 23 日提的第一版 GUI 要求逐条对应：

| 要求 | 本实现 |
|---|---|
| 二维地图展示 | 浏览器 Canvas 绘制 100 m × 100 m 网格地图（含 4 个障碍物区域） |
| 蓝色无人机 / 黄色无人车 | 蓝色四旋翼图标 / 黄色车体图标，带航向 |
| 多设备实时移动 | `fleet_sim` 以 10 Hz 发布 `/fleet/<id>/odom`，GUI 200 ms 刷新 |
| 编号、位置、速度、航向、高度 | 设备卡片 + 地图标签 + 轨迹线 |
| 箭头/方向展示 | 图标本体按航向旋转 |
| 展示任务分配和规划路径 | 任务菱形 + 青色虚线 A* 路径 + 最近空闲设备自动分配 |
| 发布任务指令并确认收到 | 塔台发 `/fleet/task_cmd`，设备回 `/fleet/task_ack`，日志打出 ✓ |
| ROS 2 接入设备状态 | rclpy 节点，话题动态发现（后续可换真实 PX4 / LIMO Pro） |
| 动态任务重分配（加分项） | 设备 3 s 无遥测判失联 → 任务收回 → A* 重算路径 → 改派其它设备 |

## 包结构

```
air_ground_tower/
├── air_ground_tower/
│   ├── world.py           # 世界定义（地图/障碍物/设备）+ A* 规划（栅格 2 m + 外扩 2 m + 视线简化）
│   ├── fleet_sim.py       # 模拟设备节点：5 台设备运动仿真 + 遥测发布 + 指令执行 + 回执
│   ├── tower_server.py    # 塔台节点：订阅遥测 + 任务管理/改派 + HTTP JSON 接口
│   └── dashboard.html     # 二维塔台前端（单文件，无外部依赖，离线可用）
├── launch/tower_demo.launch.py
├── package.xml / setup.py / setup.cfg
└── resource/air_ground_tower
```

## 运行

```bash
source /opt/ros/humble/setup.bash
cd ~/air_ground_ws
colcon build --symlink-install
source install/setup.bash
ros2 launch air_ground_tower tower_demo.launch.py
```

然后浏览器打开 <http://127.0.0.1:8080>。要局域网访问：`ros2 launch air_ground_tower tower_demo.launch.py host:=0.0.0.0 port:=8080`。

两个节点也可以分开跑（方便调试）：

```bash
ros2 run air_ground_tower fleet_sim
ros2 run air_ground_tower tower_server --ros-args -p port:=8080
```

## 话题（ROS 2）

| 话题 | 类型 | 方向 | 说明 |
|---|---|---|---|
| `/fleet/uav_01/odom` … `/fleet/ugv_02/odom` | `nav_msgs/Odometry` | 设备 → 塔台 | 位置 x,y、高度 z、航向(四元数)、速度 |
| `/fleet/<id>/battery` | `sensor_msgs/BatteryState` | 设备 → 塔台 | 电量 0~1 |
| `/fleet/task_cmd` | `std_msgs/String` (JSON) | 塔台 → 设备 | `{"action":"go","task_id","device","target":[x,y],"path":[[x,y]...]}`，取消为 `action:"cancel"` |
| `/fleet/task_ack` | `std_msgs/String` (JSON) | 设备 → 塔台 | `{"task_id","device","accepted":true/false,"reason"}` |
| `/fleet/task_status` | `std_msgs/String` (JSON) | 设备 → 塔台 | `{"task_id","device","status":"done"}` |
| `/fleet/sim_cmd` | `std_msgs/String` (JSON) | 塔台 → 模拟器 | `{"action":"kill"/"revive"/"reset","device"}`，仅演示用 |

接真实设备时：把真实驱动的里程计话题改名成 `/fleet/<uav_xx|ugv_xx>/odom`、并订阅 `/fleet/task_cmd` 即可，塔台和 GUI 不用改。

## HTTP 接口（塔台默认 127.0.0.1:8080）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 二维塔台页面 |
| GET | `/api/state` | 状态快照：devices / tasks / events / summary |
| POST | `/api/task` | `{"name","x","y","type":"any|uav|ugv","device":"auto|id"}` 创建任务并下发 |
| POST | `/api/task/<id>/assign` | 重新分配待分配任务 |
| POST | `/api/task/<id>/cancel` | 取消任务（给设备发 cancel 并等确认） |
| POST | `/api/device/<id>/kill` | 模拟设备失联（演示改派） |
| POST | `/api/device/<id>/revive` | 恢复设备在线 |
| POST | `/api/reset` | 复位演示（设备回初始点、任务重建） |

## 演示脚本（60 秒录屏建议）

1. 启动后自动生成 5 个巡检任务，5 台设备各自带 A* 路径出动，日志逐条打出「已确认收到任务 ✓」。
2. 在右侧新建任务（或地图上点一下拾取坐标）→ 选类型 → 下发 → 看最近空闲设备接单。
3. 点某台执行中设备的「模拟离线」→ 3 s 后日志出现「失联 → 收回 → 改派给另一台 ≤ 新 A* 路径」，这就是老师说的「五架变四架」。
4. 点「复位演示」回到初始状态。

## 设计取舍与已知限制

- 任务坐标在障碍物内会被拒绝；A* 栅格 2 m，障碍物外扩 2 m，路径做了视线简化所以通常只有 2~4 个航点。
- 设备只按“欧氏距离最近 + 类型匹配”贪心分配，没有考虑电量/任务优先级/通信约束——这些正是后续论文（动态任务重分配）要替换的算法。
- 电量只做示例扣除（每米 0.08% / 0.05%），暂未触发低电量返航逻辑。
- 内部消息用 JSON 字符串（`std_msgs/String`），只是为了零依赖快速出原型；正式版建议换自定义 msg。
- 设备失联判定是 3 s 超时（`ONLINE_TIMEOUT`），确认超时 3 s（`ACK_TIMEOUT`），逻辑在 `tower_server.py` 顶部常量里。
