# V3-09 · 摄像头实时画面（只读，2026-12-30）

**结论：通过。** LIMO 车端启动 `orbbec_camera dabai.launch.py` 后，电脑 A 收到 `/camera/ob_camera_node` 发布的彩色与深度图像，8081 只读监控页面新增“实车摄像头”区域，显示彩色画面与深度伪彩；未发送任何运动控制指令，也未保存图片。

## 接入方式

- 车端第三个终端（Foxy 2，保持运行）：
  `env -u FASTRTPS_DEFAULT_PROFILES_FILE -u ROS_IPV6 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ros2 launch orbbec_camera dabai.launch.py`
- 实际节点：`/camera/ob_camera_node`，节点名 `ob_camera_node`，命名空间 `/camera`。
- 实际话题：
  - `/camera/color/image_raw` — `sensor_msgs/Image`，640×480，`rgb8`，frame `camera_color_optical_frame`
  - `/camera/depth/image_raw` — `sensor_msgs/Image`，640×400，`16UC1`（毫米），frame `camera_depth_optical_frame`
  - 另有 `/camera/color/camera_info`、`/camera/depth/camera_info` 等，本阶段未用于界面计算。
- 电脑 A 监控：PID 159051，域 2，Fast DDS，`127.0.0.1:8081`；只创建订阅，不发布相机或速度指令。

## 实现内容

- `monitor.py` 新增两个相机订阅及校验：只接受唯一发布者 `ob_camera_node`（命名空间 `/camera`）的指定 topic；校验 frame_id、encoding、宽高上限、step 与 data 长度；不合规帧丢弃并清空对应画面。
- 彩色 `rgb8/bgr8` 转 JPEG（质量 80）；深度 `16UC1` 毫米按 0–5 m 伪彩显示，0/超量程为黑色，同时计算有效像素比例和最小/中位/最大毫米值；超时 3 秒清空画面与元数据。
- 新增只读接口：`GET /api/camera`（JSON 状态/元数据）、`GET /camera/color.jpg`、`GET /camera/depth.jpg`；查询串缓存参数可忽略，不改变数据。
- 8081 页面新增“实车摄像头”区域：彩色画面、深度伪彩、数据源、尺寸、接收频率、帧龄、有效比例和中位深度；注明“只读预览，不保存图片，不控制相机/底盘”。

## 实车验收

- 页面截图：`v3-09-camera-page.png`（可见彩色室内画面、深度伪彩、状态：只读 · ob_camera_node）。
- 采样导出：`v3-09-camera-color.jpg`（约 40 KB，640×480）、`v3-09-camera-depth.jpg`（约 36 KB，640×400 伪彩）、`v3-09-camera.json`。
- 实测接收频率约 1.9–5.0 Hz（会随相机/USB/Wi-Fi 波动），帧龄约 0.01–0.9 s；深度有效比例约 55.8%–57.4%，中位距离约 1.1–1.9 m，最远有效值约 9 m（伪彩只显示到 5 m）。
- 同步核对：`/odom`、`/limo_status`、`/imu` 仍在线；`/cmd_vel` 发布者为空（仅 `limo_base` 订阅），车体静止。
- 自动化测试：`pytest test limo_monitor` 共 42 项通过；新增 `limo_monitor/test_camera.py` 覆盖彩色/深度解码与非法帧拒绝、来源校验、TTL 清空、无 `/cmd_vel` 发布者。

## 边界

- 仅只读预览；不做二维码/目标识别，不保存整段视频或图片（仅内存中保留最新一帧 JPEG），不控制相机或底盘。
- 深度为 16UC1 毫米值的伪彩缩放（0–5 m），黑色表示无效/超量程，不是安全测距；RGB 与深度图分辨率和坐标系不同，未做像素对齐/标定。
- 接收频率受 USB、Wi-Fi、CPU 影响，页面显示的是电脑 A 实际收到并解码后的频率，不是相机硬件标称帧率。
- 摄像头未接入 A+B 仿真塔台（8082）；当前仅在 8081 实车只读监控页面验收。

## 降带宽复测（2026-12-30 18:23–18:24）

- 首次尝试 `320×240@5` 被驱动拒绝：日志显示本车 USB2.0 DaBai DC1 的彩色可用档位为 `640×480` / `1280×720`（5/10/15/20/30 fps），没有 320×240；且旧相机进程（18:07 启动）与新进程同时存在导致节点重名，已用 `kill -INT 4127 4129` 清理后单独重启。
- 最终参数：`enable_color=true enable_depth=true enable_ir=false enable_point_cloud=false color_width=640 color_height=480 color_fps=5 color_format=MJPG depth_width=640 depth_height=400 depth_fps=5`。
- 实测 10 秒：深度接收约 3.1–5.3 Hz（稳定接近 5 fps），彩色约 0.5–2.5 Hz（受 640×480 rgb8 0.92 MB/帧带宽限制，偶有 1.5 s 间隙）；`/odom` 最大帧龄 0.148 s，`/imu` 最大 0.149 s，`/limo_status` 最大 1.411 s；三者保持在线。`/cmd_vel` 发布者仍为空。
- 结论：低带宽参数生效（IR/点云关闭、深度稳定 5 Hz、底盘/IMU 抖动明显低于此前），但彩色 640×480 仍是带宽瓶颈；页面保留彩色 + 深度预览，状态栏如实显示接收频率。证据：`v3-09-camera-5fps.json`、`v3-09-camera-5fps-page.png`。
