"""模拟空地设备节点（设备侧）。

- 每台设备 10 Hz 发布 /fleet/<id>/odom：位置 x,y、高度 z、航向、速度
- 1 Hz 发布 /fleet/<id>/battery：电量百分比 0~1
- 订阅 /fleet/task_cmd 执行塔台下发的任务路径，收到后回 /fleet/task_ack
- 订阅 /fleet/sim_cmd：
    kill / revive          模拟失联 / 恢复
    low_battery            把电量压到 12%（触发低电量返航）
    degrade / recover      遥测降频到 1 Hz（模拟弱网）/ 恢复 10 Hz
    speed / pause          仿真倍率 / 暂停
    reset                  全部复位

电量闭环：电量低于 LOW_BATTERY 时中止任务并沿 A* 路径返航 → 到基地充电 →
电量回满后发 status=ready，塔台恢复派活。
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

DT = 0.1                # 仿真步长（s），10 Hz
LOW_BATTERY = 20.0      # 低电量阈值（%）
RECHARGE_RATE = 6.0     # 基地充电速度（%/s）
WEAK_INTERVAL = 1.0     # 弱网时遥测发布间隔（s）


class FleetSim(Node):

    def __init__(self):
        super().__init__('fleet_sim')
        self.speed = 1.0
        self.paused = False
        self.devices = {}
        for spec in world.DEVICES:
            did = spec['id']
            self.devices[did] = {
                'id': did,
                'type': spec['type'],
                'x': spec['x'], 'y': spec['y'], 'alt': spec['alt'],
                'home': (spec['x'], spec['y']),
                'cruise': spec['cruise'],
                'battery': spec['battery'],
                'yaw': 0.0, 'speed': 0.0,
                'path': None, 'idx': 1, 'task_id': None,
                'online': True,
                'returning': False, 'charging': False, 'weak': False,
                '_last_pub': 0.0,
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

    def _publish_status(self, payload):
        self.status_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))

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
        elif dev['returning'] or dev['charging']:
            reason = '设备正在返航/充电'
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
        dev = self.devices.get(data.get('device'))
        if action in ('kill', 'revive'):
            if dev is None:
                return
            dev['online'] = (action == 'revive')
            if action == 'kill':
                dev['path'] = None
                dev['task_id'] = None
                dev['speed'] = 0.0
                dev['returning'] = False
            else:
                dev['weak'] = False
            self.get_logger().info(f'模拟指令 {action}: {dev["id"]}')
        elif action == 'low_battery':
            if dev is None:
                return
            dev['battery'] = min(dev['battery'], 12.0)
            self.get_logger().warn(f'模拟指令 low_battery: {dev["id"]} 电量 {dev["battery"]:.0f}%')
        elif action == 'degrade':
            if dev is not None:
                dev['weak'] = True
                dev['_last_pub'] = 0.0
                self.get_logger().info(f'模拟指令 degrade: {dev["id"]} 遥测降频到 1 Hz')
        elif action == 'recover':
            if dev is not None:
                dev['weak'] = False
                self.get_logger().info(f'模拟指令 recover: {dev["id"]} 遥测恢复正常')
        elif action == 'speed':
            try:
                self.speed = max(0.25, min(8.0, float(data.get('value', 1.0))))
            except (TypeError, ValueError):
                pass
            self.get_logger().info(f'仿真倍率 = {self.speed:g}×')
        elif action == 'pause':
            self.paused = bool(data.get('value'))
            self.get_logger().info('仿真暂停' if self.paused else '仿真继续')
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
                dev['returning'] = False
                dev['charging'] = False
                dev['weak'] = False
                dev['_last_pub'] = 0.0
            self.speed = 1.0
            self.paused = False
            self.get_logger().info('模拟指令 reset: 全部设备已复位')

    # ---------------- 运动、电量与环境 ----------------
    def _tick(self):
        now = time.time()
        eff_dt = DT * self.speed
        for dev in self.devices.values():
            if not dev['online']:
                continue
            if not self.paused:
                self._charge(dev, eff_dt)
                self._check_low_battery(dev)
                self._advance(dev, eff_dt)
            interval = WEAK_INTERVAL if dev['weak'] else DT
            if now - dev['_last_pub'] >= interval - 0.02:
                self._publish_odom(dev)
                dev['_last_pub'] = now

    def _charge(self, dev, dt):
        if not dev['charging']:
            return
        dev['battery'] = min(100.0, dev['battery'] + RECHARGE_RATE * dt)
        if dev['battery'] >= 100.0:
            dev['charging'] = False
            self._publish_status({'device': dev['id'], 'status': 'ready'})
            self.get_logger().info(f'{dev["id"]} 充电完成，恢复待命')

    def _check_low_battery(self, dev):
        if dev['returning'] or dev['charging']:
            return
        if dev['battery'] > LOW_BATTERY:
            return
        tid = dev['task_id']
        if tid:
            self._publish_status({'task_id': tid, 'device': dev['id'],
                                  'status': 'aborted', 'reason': 'low_battery'})
            dev['task_id'] = None
        dev['path'] = world.plan_path((dev['x'], dev['y']), dev['home'])
        dev['idx'] = 1
        dev['returning'] = True
        dev['speed'] = 0.0
        self._publish_status({'device': dev['id'], 'status': 'returning'})
        self.get_logger().warn(
            f'{dev["id"]} 电量 {dev["battery"]:.0f}% ≤ {LOW_BATTERY:.0f}%，'
            f'{"中止任务 " + tid + " " if tid else ""}沿规划路径返航')

    def _advance(self, dev, dt):
        path = dev['path']
        if not path or dev['idx'] >= len(path):
            dev['speed'] = 0.0
            return
        tx, ty = path[dev['idx']]
        dx, dy = tx - dev['x'], ty - dev['y']
        dist = math.hypot(dx, dy)
        if dist < 1e-6:
            dev['idx'] += 1
            if dev['idx'] >= len(path):
                self._on_arrive(dev)
            return
        step = dev['cruise'] * dt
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
        dev['speed'] = moved / dt
        rate = 0.08 if dev['type'] == 'uav' else 0.05  # 每米电量消耗 %
        dev['battery'] = max(0.0, dev['battery'] - moved * rate)
        if dist <= step:
            dev['idx'] += 1
            if dev['idx'] >= len(path):
                self._on_arrive(dev)

    def _on_arrive(self, dev):
        dev['speed'] = 0.0
        if dev['returning']:
            dev['returning'] = False
            dev['charging'] = True
            dev['path'] = None
            self._publish_status({'device': dev['id'], 'status': 'charging'})
            self.get_logger().info(f'{dev["id"]} 已回到基地，开始充电')
            return
        tid = dev['task_id']
        dev['path'] = None
        dev['task_id'] = None
        if tid:
            self._publish_status({'task_id': tid, 'device': dev['id'], 'status': 'done'})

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
