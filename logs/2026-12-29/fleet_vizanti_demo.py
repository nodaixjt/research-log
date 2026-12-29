#!/usr/bin/env python3
"""ROS 2 Humble 空地同屏小样，只发布模拟显示数据和 demo TF，无控制输出。

在已安装 ROS 2 Humble、tf2_ros、visualization_msgs 的 Ubuntu 环境运行。
可选用独立的 ROS_DOMAIN_ID，所有演示终端要一致。

终端 A（已构建并 source Vizanti ros2 工作空间）
    ros2 launch vizanti_server vizanti_server.launch.py
终端 B（已 source /opt/ros/humble/setup.bash）
    python3 fleet_vizanti_demo.py
浏览器打开 http://localhost:5000 ，固定坐标系选 map，添加 MarkerArray
并选择 /demo/fleet_markers。视图中心放在原点，显示约 80 米宽。
也可用 RViz2 的 TopDownOrtho 和 MarkerArray 查看。
不装 ROS 也可执行 python3 fleet_vizanti_demo.py --check 检查轨迹数学。
"""
import math
import sys
from collections import deque

# 编号、椭圆中心 y、两轴半径、角速度、初相、离地高度、RGB。
FLEET = (
    ("UAV-01", 12., 24., 6., .19, .0, 22., (.08, .43, .98)),
    ("UAV-02", -3., 21., 5., -.16, 2., 30., (.04, .68, .96)),
    ("UGV-01", -16., 17., 3., .075, 4., 0., (1., .69, .04)),
)


def state(spec, seconds):
    _, cy, a, b, omega, phase, height, _ = spec
    angle = omega * seconds + phase
    c, s = math.cos(angle), math.sin(angle)
    vx, vy = -a * omega * s, b * omega * c
    return a * c, cy + b * s, height, math.atan2(vy, vx), math.hypot(vx, vy)


def check():
    assert len(set(s[0] for s in FLEET)) == 3
    for spec in FLEET:
        for i in range(600):
            t = i / 10
            x, y, h, yaw, v = state(spec, t)
            assert (h == 0) == spec[0].startswith("UGV")
            assert abs(x) <= 24 and abs(y) <= 19 and 0 < v < 5
            before, after = (state(spec, t + dt) for dt in (-.001, .001))
            assert abs((after[0]-before[0])/.002 - v*math.cos(yaw)) < 1e-6
            assert abs((after[1]-before[1])/.002 - v*math.sin(yaw)) < 1e-6
    print("1800 trajectory samples passed. No ROS or GUI test performed.")


def main():
    import rclpy
    from geometry_msgs.msg import Point, TransformStamped
    from tf2_ros import TransformBroadcaster
    from visualization_msgs.msg import Marker, MarkerArray

    rclpy.init()
    node = rclpy.create_node("fleet_vizanti_demo")
    pub = node.create_publisher(MarkerArray, "/demo/fleet_markers", 10)
    tf = TransformBroadcaster(node)
    trails = {spec[0]: deque(maxlen=120) for spec in FLEET}
    start = node.get_clock().now()

    def tick():
        now = node.get_clock().now()
        stamp = now.to_msg()
        seconds = (now - start).nanoseconds / 1e9
        batch = MarkerArray()
        for spec in FLEET:
            uid, color = spec[0], spec[-1]
            x, y, h, yaw, speed = state(spec, seconds)
            tr = TransformStamped()
            tr.header.frame_id, tr.header.stamp = "map", stamp
            tr.child_frame_id = "demo_" + uid.lower().replace("-", "_")
            tr.transform.translation.x = x
            tr.transform.translation.y = y
            tr.transform.translation.z = h
            tr.transform.rotation.z = math.sin(yaw/2)
            tr.transform.rotation.w = math.cos(yaw/2)
            tf.sendTransform(tr)

            def add(index, kind, scale, px, py):
                m = Marker()
                m.header.frame_id, m.header.stamp = "map", stamp
                m.ns, m.id, m.type, m.action = uid, index, kind, Marker.ADD
                m.pose.position.x, m.pose.position.y = px, py
                m.pose.orientation.w = 1.
                m.scale.x, m.scale.y, m.scale.z = scale
                m.color.r, m.color.g, m.color.b = color
                m.color.a = 1.
                m.lifetime.sec = 2
                batch.markers.append(m)
                return m

            # 二维图投影到 z=0，高度保留在标签和 TF 中。尾迹只保留最近 12 秒。
            trail = trails[uid]
            trail.append(Point(x=x, y=y, z=0.))
            if len(trail) > 1:
                line = add(0, Marker.LINE_STRIP, (.22, .22, .22), 0., 0.)
                line.points = list(trail)
                line.color.a = .65
            arrow = add(1, Marker.ARROW, (3., 1.45, 1.), x, y)
            arrow.pose.orientation = tr.transform.rotation
            label = add(2, Marker.TEXT_VIEW_FACING, (1., 1., 1.05), x, y + 2.4)
            label.text = f"{uid}  {speed:.1f} m/s  H={h:.0f} m"
        pub.publish(batch)

    node.create_timer(.1, tick)
    node.get_logger().info("SIM ONLY | /demo/fleet_markers | map | 10 Hz")
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    check() if "--check" in sys.argv else main()
