"""模拟空地设备节点（设备侧）。

- 每台设备 10 Hz 发布 /fleet/<id>/odom：位置 x,y、高度 z、航向、速度
- 1 Hz 发布 /fleet/<id>/battery：电量百分比 0~1
- 订阅 /fleet/task_cmd 执行塔台下发的任务路径，收到后回 /fleet/task_ack
- 订阅 /fleet/sim_cmd：kill（模拟失联）/ revive（恢复）/ reset（全部复位）
"""
import json
import math
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import BatteryState
from std_msgs.msg import String

from . import world

DT = 0.1  # 10 Hz


class FleetSim(Node):

    def __init__(self):
        super().__init__('fleet_sim')
        self.devices = {}
        for spec in world.DEVICES:
            did = spec['id']
            self.devices[did] = {
                'id': did,
                'type': spec['type'],
                'x': spec['x'], 'y': spec['y'], 'alt': spec['alt'],
                'cruise': spec['cruise'],
                'battery': spec['battery'],
                'yaw': 0.0, 'speed': 0.0,
                'path': None, 'idx': 1, 'task_id': None,
                'online': True,
                'odom_pub': self.create_publisher(Odometry, f'/fleet/{did}/odom', 10),
                'bat_pub': self.create_publisher(BatteryState, f'/fleet/{did}/battery', 10),
            }
        self.ack_pub = self.create_publisher(String, '/fleet/task_ack', 20)
        self.status_pub = self.create_publisher(String, '/fleet/task_status', 20)
        self.create_subscription(String, '/fleet/task_cmd', self._on_task_cmd, 20)
        self.create_subscription(String, '/fleet/sim_cmd', self._on_sim_cmd, 20)
        self.create_timer(DT, self._tick)
        self.create_timer(1.0, self._publish_battery)
        self.get_logger().info(
            f'fleet_sim 已启动：{len(self.devices)} 台模拟设备，10 Hz 发布遥测')

    # ---------------- 指令 ----------------
    def _on_task_cmd(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        action = data.get('action', 'go')
        did = data.get('device')
        tid = data.get('task_id')
        dev = self.devices.get(did)
        reason = ''
        accepted = False
        if dev is None:
            reason = '设备不存在'
        elif not dev['online']:
            reason = '设备离线'
        elif action == 'go':
            path = data.get('path') or []
            if len(path) < 2:
                reason = '路径无效'
            else:
                dev['path'] = [[float(p[0]), float(p[1])] for p in path]
                dev['idx'] = 1
                dev['task_id'] = tid
                accepted = True
        elif action == 'cancel':
            dev['path'] = None
            dev['task_id'] = None
            dev['speed'] = 0.0
            accepted = True
        payload = {'task_id': tid, 'device': did, 'accepted': accepted,
                   'action': action, 'reason': reason, 'ts': time.time()}
        self.ack_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def _on_sim_cmd(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        action = data.get('action')
        if action in ('kill', 'revive'):
            dev = self.devices.get(data.get('device'))
            if dev is None:
                return
            dev['online'] = (action == 'revive')
            if action == 'kill':
                dev['path'] = None
                dev['task_id'] = None
                dev['speed'] = 0.0
            self.get_logger().info(f'模拟指令 {action}: {dev["id"]}')
        elif action == 'reset':
            for dev, spec in zip(self.devices.values(), world.DEVICES):
                dev['x'], dev['y'] = spec['x'], spec['y']
                dev['alt'] = spec['alt']
                dev['battery'] = spec['battery']
                dev['yaw'] = 0.0
                dev['speed'] = 0.0
                dev['path'] = None
                dev['task_id'] = None
                dev['online'] = True
            self.get_logger().info('模拟指令 reset: 全部设备已复位')

    # ---------------- 运动与发布 ----------------
    def _tick(self):
        for dev in self.devices.values():
            if not dev['online']:
                continue
            self._advance(dev)
            self._publish_odom(dev)

    def _advance(self, dev):
        path = dev['path']
        if not path or dev['idx'] >= len(path):
            dev['speed'] = 0.0
            return
        tx, ty = path[dev['idx']]
        dx, dy = tx - dev['x'], ty - dev['y']
        dist = math.hypot(dx, dy)
        if dist < 1e-6:
            dev['idx'] += 1
            return
        step = dev['cruise'] * DT
        if dist <= step:
            nx, ny = tx, ty
        else:
            nx, ny = dev['x'] + dx / dist * step, dev['y'] + dy / dist * step
        moved = math.hypot(nx - dev['x'], ny - dev['y'])
        target_yaw = math.atan2(dy, dx)
        dyaw = math.atan2(math.sin(target_yaw - dev['yaw']), math.cos(target_yaw - dev['yaw']))
        dev['yaw'] += dyaw * min(1.0, 8.0 * DT)
        dev['yaw'] = math.atan2(math.sin(dev['yaw']), math.cos(dev['yaw']))
        dev['x'], dev['y'] = nx, ny
        dev['speed'] = moved / DT
        rate = 0.08 if dev['type'] == 'uav' else 0.05  # 每米电量消耗 %
        dev['battery'] = max(0.0, dev['battery'] - moved * rate)
        if dist <= step:
            dev['idx'] += 1
            if dev['idx'] >= len(path):
                tid = dev['task_id']
                dev['path'] = None
                dev['task_id'] = None
                dev['speed'] = 0.0
                if tid:
                    payload = {'task_id': tid, 'device': dev['id'], 'status': 'done'}
                    self.status_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def _publish_odom(self, dev):
        msg = Odometry()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'map'
        msg.child_frame_id = dev['id']
        msg.pose.pose.position.x = float(dev['x'])
        msg.pose.pose.position.y = float(dev['y'])
        msg.pose.pose.position.z = float(dev['alt'])
        half = dev['yaw'] / 2.0
        msg.pose.pose.orientation.z = math.sin(half)
        msg.pose.pose.orientation.w = math.cos(half)
        msg.twist.twist.linear.x = float(dev['speed'] * math.cos(dev['yaw']))
        msg.twist.twist.linear.y = float(dev['speed'] * math.sin(dev['yaw']))
        dev['odom_pub'].publish(msg)

    def _publish_battery(self):
        for dev in self.devices.values():
            if not dev['online']:
                continue
            msg = BatteryState()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = dev['id']
            msg.percentage = float(dev['battery'] / 100.0)
            msg.present = True
            dev['bat_pub'].publish(msg)


def main(args=None):
    rclpy.init(args=args)
    node = FleetSim()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
