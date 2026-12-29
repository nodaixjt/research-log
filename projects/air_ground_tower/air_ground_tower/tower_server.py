"""塔台节点（地面站侧）。

职责：
1. 动态订阅 /fleet/<id>/odom、/fleet/<id>/battery，聚合成一份集群状态；
2. 管理任务队列：创建任务 → 选最近空闲设备 → A* 规划路径 → 下发 → 等设备确认；
3. 设备失联（超过 3 s 没有遥测）或确认超时，自动把任务收回并重新分配给其它设备；
4. 在本机起一个 HTTP 服务（默认 http://127.0.0.1:8080），提供二维 GUI 页面和 JSON 接口。

HTTP 接口：
  GET  /                             二维 GUI 页面
  GET  /api/state                    集群状态快照（设备 / 任务 / 事件）
  POST /api/task                     {name?, x, y, type, device} 创建并下发任务
  POST /api/task/<id>/assign         重新分配待分配任务
  POST /api/task/<id>/cancel         取消任务
  POST /api/device/<id>/kill         模拟设备失联
  POST /api/device/<id>/revive       恢复设备在线
  POST /api/reset                    复位演示
"""
import functools
import json
import math
import re
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import rclpy
from ament_index_python.packages import get_package_share_directory
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.node import Node
from sensor_msgs.msg import BatteryState
from std_msgs.msg import String

from . import world

ODOM_RE = re.compile(r'^/fleet/(uav|ugv)_([A-Za-z0-9]+)/odom$')
TASK_RE = re.compile(r'^/api/task/([A-Za-z0-9_-]+)/(cancel|assign)$')
DEV_RE = re.compile(r'^/api/device/([A-Za-z0-9_]+)/(kill|revive)$')

ONLINE_TIMEOUT = 3.0     # 超过 3 秒没有 odom 就认为失联
ACK_TIMEOUT = 3.0        # 下发后 3 秒没收到确认就改派
ACK_COOLDOWN = 30.0      # 不确认的设备 30 秒内不再派活（避免死循环）
OFFLINE_GRACE = 0.75     # 刚启动时给设备上线留一点缓冲


class TowerServer(Node):

    def __init__(self):
        super().__init__('tower_server')
        # dynamic_typing：launch 传 8080 会被解析成整数，命令行传 "8080" 则是字符串，两种都接受
        loose = ParameterDescriptor(dynamic_typing=True)
        self.declare_parameter('port', 8080, loose)
        self.declare_parameter('host', '127.0.0.1', loose)
        self.host = str(self.get_parameter('host').value)
        self.port = int(str(self.get_parameter('port').value))

        self.lock = threading.RLock()
        self.devices = {}          # id -> 状态字典
        self.tasks = []            # 任务列表（按创建顺序）
        self.events = deque(maxlen=150)
        self.trail_max = 120
        self.pending_ack = {}      # task_id -> 确认截止时间
        self.cooldown = {}         # device_id -> 解禁时间
        self.task_seq = 0
        self.started_at = time.time()

        self.cmd_pub = self.create_publisher(String, '/fleet/task_cmd', 20)
        self.sim_pub = self.create_publisher(String, '/fleet/sim_cmd', 20)
        self.create_subscription(String, '/fleet/task_ack', self._on_ack, 20)
        self.create_subscription(String, '/fleet/task_status', self._on_status, 20)

        self._subs = {}
        self.create_timer(1.0, self._discover)
        self.create_timer(0.5, self._tick)
        self.create_timer(1.2, self._seed_once)

        self._httpd = None
        self._http_thread = None
        self._html = None
        self._seed_done = False
        self._log('info', '塔台服务已启动，等待设备遥测…')

    # ---------------- 日志 ----------------
    def _log(self, kind, text):
        self.events.append({'t': datetime.now().strftime('%H:%M:%S'), 'kind': kind, 'text': text})

    # ---------------- 订阅发现 ----------------
    def _discover(self):
        try:
            topics = self.get_topic_names_and_types()
        except Exception:
            return
        with self.lock:
            for name, _types in topics:
                m = ODOM_RE.match(name)
                if not m or name in self._subs:
                    continue
                dev_id = f'{m.group(1)}_{m.group(2)}'
                try:
                    self._subs[name] = self.create_subscription(
                        Odometry, name, functools.partial(self._on_odom, dev_id), 10)
                    bat_name = f'/fleet/{dev_id}/battery'
                    if bat_name not in self._subs:
                        self._subs[bat_name] = self.create_subscription(
                            BatteryState, bat_name, functools.partial(self._on_battery, dev_id), 10)
                except Exception as exc:  # 订阅失败不应影响 GUI
                    self.get_logger().warn(f'订阅 {name} 失败: {exc}')

    def _ensure_device(self, dev_id):
        d = self.devices.get(dev_id)
        if d is None:
            d = {
                'id': dev_id,
                'type': 'uav' if dev_id.startswith('uav') else 'ugv',
                'x': 0.0, 'y': 0.0, 'alt': 0.0,
                'heading': 0.0, 'speed': 0.0,
                'battery': None,
                'online': False,
                'last_seen': 0.0,
                'task_id': None,
                'trail': deque(maxlen=self.trail_max),
                '_trail_t': 0.0,
            }
            self.devices[dev_id] = d
        return d

    def _on_odom(self, dev_id, msg):
        p = msg.pose.pose.position
        q = msg.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        speed = math.hypot(msg.twist.twist.linear.x, msg.twist.twist.linear.y)
        now = time.time()
        with self.lock:
            d = self._ensure_device(dev_id)
            if not d['online'] and now - self.started_at > OFFLINE_GRACE:
                self._log('ok', f'{dev_id} 遥测恢复，重新上线')
            d['online'] = True
            d['x'] = float(p.x)
            d['y'] = float(p.y)
            d['alt'] = float(p.z)
            d['heading'] = math.degrees(yaw) % 360.0
            d['speed'] = float(speed)
            d['last_seen'] = now
            if now - d['_trail_t'] >= 0.2:
                d['trail'].append([round(d['x'], 2), round(d['y'], 2)])
                d['_trail_t'] = now

    def _on_battery(self, dev_id, msg):
        with self.lock:
            d = self._ensure_device(dev_id)
            pct = float(msg.percentage)
            d['battery'] = max(0.0, min(100.0, pct * 100.0 if pct <= 1.5 else pct))

    # ---------------- 任务管理 ----------------
    def _find_task(self, tid):
        for t in self.tasks:
            if t['id'] == tid:
                return t
        return None

    def _candidates(self, task, now=None):
        now = now or time.time()
        res = []
        for d in self.devices.values():
            if not d['online'] or d['task_id']:
                continue
            if task['type'] != 'any' and d['type'] != task['type']:
                continue
            if self.cooldown.get(d['id'], 0) > now:
                continue
            res.append(d)
        res.sort(key=lambda d: math.hypot(d['x'] - task['x'], d['y'] - task['y']))
        return res

    def _assign(self, task, device_id=None):
        """把 task 派给指定设备或最近空闲设备。返回 (ok, error)。"""
        if device_id in (None, '', 'auto'):
            cands = self._candidates(task)
            if not cands:
                task['status'] = 'pending'
                task['device'] = None
                task['path'] = None
                return False, '暂无空闲设备'
            dev = cands[0]
        else:
            dev = self.devices.get(device_id)
            if dev is None or not dev['online']:
                return False, f'设备 {device_id} 不在线'
            if dev['task_id']:
                return False, f'设备 {device_id} 正忙'
            if task['type'] != 'any' and dev['type'] != task['type']:
                return False, f'任务要求 {task["type"]} 类型设备'

        path = world.plan_path((dev['x'], dev['y']), (task['x'], task['y']))
        task['status'] = 'assigned'
        task['device'] = dev['id']
        task['path'] = path
        task['updated'] = time.time()
        dev['task_id'] = task['id']
        self.pending_ack[task['id']] = time.time() + ACK_TIMEOUT
        cmd = {
            'action': 'go',
            'task_id': task['id'],
            'device': dev['id'],
            'target': [task['x'], task['y']],
            'path': path,
        }
        self.cmd_pub.publish(String(data=json.dumps(cmd, ensure_ascii=False)))
        self._log('cmd', f'任务 {task["id"]}（{task["name"]}）下发给 {dev["id"]}，A* 规划 {len(path)} 个航点')
        return True, ''

    def _try_assign_pending(self):
        for t in self.tasks:
            if t['status'] == 'pending':
                self._assign(t)

    def _create_task(self, name, x, y, ttype='any', device='auto'):
        x = round(float(x), 1)
        y = round(float(y), 1)
        if not (0.0 <= x <= world.WORLD_W and 0.0 <= y <= world.WORLD_H):
            return False, '坐标超出 0~100 m 范围', None
        block = world.in_obstacle(x, y)
        if block:
            return False, f'目标点位于障碍物「{block}」内', None
        if ttype not in ('any', 'uav', 'ugv'):
            ttype = 'any'
        self.task_seq += 1
        task = {
            'id': f'T-{self.task_seq:03d}',
            'name': (name or '').strip()[:24] or f'巡检点 {x:.0f},{y:.0f}',
            'x': x, 'y': y, 'type': ttype,
            'status': 'pending', 'device': None, 'path': None,
            'created': time.time(), 'updated': time.time(),
        }
        self.tasks.append(task)
        self._log('info', f'新任务 {task["id"]}（{task["name"]}）→ 目标 ({x:.0f}, {y:.0f})')
        ok, err = self._assign(task, device)
        if not ok:
            if device != 'auto':
                self._log('warn', f'指定设备不可用：{err}，任务 {task["id"]} 进入待分配')
            else:
                self._log('warn', f'暂无可用设备，任务 {task["id"]} 进入待分配队列')
        return True, '', task

    def _seed_once(self):
        if self._seed_done:
            return
        self._seed_done = True
        with self.lock:
            if self.tasks:
                return
            self._log('info', '生成 5 个初始巡检任务（空地各型设备自动分配）')
            for spec in world.INITIAL_TASKS:
                self._create_task(spec['name'], spec['x'], spec['y'], spec['type'], 'auto')

    # ---------------- 回执 ----------------
    def _on_ack(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        tid = data.get('task_id')
        dev_id = data.get('device')
        accepted = bool(data.get('accepted'))
        action = data.get('action', 'go')
        with self.lock:
            t = self._find_task(tid)
            if t is None:
                return
            if accepted:
                self.pending_ack.pop(tid, None)
                self.cooldown.pop(dev_id, None)
                if action == 'go' and t['status'] == 'assigned' and t['device'] == dev_id:
                    t['status'] = 'executing'
                    t['updated'] = time.time()
                    self._log('ok', f'设备 {dev_id} 已确认收到任务 {tid}（{t["name"]}）✓')
                elif action == 'cancel' and t['status'] == 'cancelled':
                    self._log('ok', f'设备 {dev_id} 已确认取消任务 {tid}')
            else:
                self.pending_ack.pop(tid, None)
                self._log('warn', f'设备 {dev_id} 未能接受任务 {tid}：{data.get("reason", "")}')
                if t['status'] == 'assigned':
                    t['status'] = 'pending'
                    t['device'] = None
                    t['path'] = None
                    self.cooldown[dev_id] = time.time() + ACK_COOLDOWN
                    d = self.devices.get(dev_id)
                    if d:
                        d['task_id'] = None

    def _on_status(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        tid = data.get('task_id')
        dev_id = data.get('device')
        with self.lock:
            t = self._find_task(tid)
            if t is None:
                return
            if data.get('status') == 'done' and t['status'] in ('assigned', 'executing'):
                t['status'] = 'done'
                t['updated'] = time.time()
                d = self.devices.get(dev_id)
                if d:
                    d['task_id'] = None
                self._log('ok', f'任务 {t["id"]}（{t["name"]}）执行完成，{dev_id} 返回待命')

    # ---------------- 看门狗 ----------------
    def _tick(self):
        now = time.time()
        with self.lock:
            # 1) 遥测超时 → 失联 → 把它的任务收回
            for d in self.devices.values():
                if d['online'] and now - d['last_seen'] > ONLINE_TIMEOUT:
                    d['online'] = False
                    self._log('warn', f'{d["id"]} 失联（超过 {ONLINE_TIMEOUT:.0f} 秒未收到遥测）')
                    for t in self.tasks:
                        if t['device'] == d['id'] and t['status'] in ('assigned', 'executing'):
                            t['status'] = 'pending'
                            t['device'] = None
                            t['path'] = None
                            self._log('warn', f'任务 {t["id"]} 失去执行设备，收回并等待重新分配')
                    d['task_id'] = None
            # 2) 下发确认超时 → 改派
            for tid, deadline in list(self.pending_ack.items()):
                if now <= deadline:
                    continue
                self.pending_ack.pop(tid, None)
                t = self._find_task(tid)
                if t and t['status'] == 'assigned':
                    did = t['device']
                    self.cooldown[did] = now + ACK_COOLDOWN
                    d = self.devices.get(did)
                    if d:
                        d['task_id'] = None
                    t['status'] = 'pending'
                    t['device'] = None
                    t['path'] = None
                    self._log('warn', f'任务 {tid} 下发确认超时（{ACK_TIMEOUT:.0f} s），收回并改派')
            # 3) 有待分配任务就继续尝试
            self._try_assign_pending()

    # ---------------- 快照 ----------------
    def _task_view(self, t):
        active = t['status'] in ('assigned', 'executing')
        return {
            'id': t['id'], 'name': t['name'], 'x': t['x'], 'y': t['y'],
            'type': t['type'], 'status': t['status'], 'device': t['device'],
            'path': t['path'] if active else None,
        }

    def snapshot(self):
        with self.lock:
            devices = []
            for d in sorted(self.devices.values(), key=lambda x: x['id']):
                devices.append({
                    'id': d['id'], 'type': d['type'],
                    'x': round(d['x'], 2), 'y': round(d['y'], 2), 'alt': round(d['alt'], 1),
                    'heading': round(d['heading'], 1), 'speed': round(d['speed'], 2),
                    'battery': None if d['battery'] is None else round(d['battery'], 1),
                    'online': d['online'], 'task_id': d['task_id'],
                    'trail': [list(p) for p in d['trail']],
                })
            tasks = [self._task_view(t) for t in self.tasks[-60:]]
            counts = {'pending': 0, 'assigned': 0, 'executing': 0, 'done': 0, 'cancelled': 0}
            for t in self.tasks:
                counts[t['status']] = counts.get(t['status'], 0) + 1
            online = sum(1 for d in self.devices.values() if d['online'])
            return {
                'now': time.time(),
                'world': {
                    'w': world.WORLD_W, 'h': world.WORLD_H,
                    'obstacles': [{'name': o['name'], 'rect': list(o['rect'])} for o in world.OBSTACLES],
                },
                'devices': devices,
                'tasks': tasks,
                'events': list(self.events),
                'summary': {
                    'online': online, 'total': len(self.devices) or len(world.DEVICES),
                    'pending': counts['pending'], 'assigned': counts['assigned'],
                    'executing': counts['executing'], 'done': counts['done'],
                    'cancelled': counts['cancelled'],
                },
            }

    # ---------------- HTTP 接口实现 ----------------
    def api_create_task(self, body):
        with self.lock:
            try:
                x = float(body.get('x'))
                y = float(body.get('y'))
            except (TypeError, ValueError):
                return {'ok': False, 'error': '坐标必须是数字'}
            ok, err, task = self._create_task(
                body.get('name', ''), x, y,
                body.get('type', 'any'), body.get('device', 'auto'))
            if not ok:
                return {'ok': False, 'error': err}
            self._try_assign_pending()
            return {'ok': True, 'msg': f'任务 {task["id"]} 已创建并下发', 'task': self._task_view(task)}

    def api_assign_task(self, tid):
        with self.lock:
            t = self._find_task(tid)
            if t is None:
                return {'ok': False, 'error': '任务不存在'}
            if t['status'] != 'pending':
                return {'ok': False, 'error': '只有待分配任务可以重新分配'}
            ok, err = self._assign(t)
            if not ok:
                return {'ok': False, 'error': err}
            return {'ok': True, 'msg': f'任务 {tid} 已重新分配'}

    def api_cancel_task(self, tid):
        with self.lock:
            t = self._find_task(tid)
            if t is None:
                return {'ok': False, 'error': '任务不存在'}
            if t['status'] not in ('assigned', 'executing', 'pending'):
                return {'ok': False, 'error': '该任务无法取消'}
            did = t['device']
            if did:
                cmd = {'action': 'cancel', 'task_id': tid, 'device': did}
                self.cmd_pub.publish(String(data=json.dumps(cmd, ensure_ascii=False)))
                d = self.devices.get(did)
                if d:
                    d['task_id'] = None
            self.pending_ack.pop(tid, None)
            t['status'] = 'cancelled'
            t['device'] = None
            t['path'] = None
            self._log('info', f'任务 {tid} 已取消')
            return {'ok': True, 'msg': f'任务 {tid} 已取消'}

    def api_device(self, dev_id, action):
        with self.lock:
            if dev_id not in self.devices and not any(s['id'] == dev_id for s in world.DEVICES):
                return {'ok': False, 'error': '未知设备'}
            self.sim_pub.publish(String(data=json.dumps(
                {'action': action, 'device': dev_id}, ensure_ascii=False)))
            if action == 'kill':
                self._log('info', f'模拟器：{dev_id} 被设为离线（模拟设备失联）')
            else:
                self.cooldown.pop(dev_id, None)
                self._log('info', f'模拟器：{dev_id} 恢复在线指令已发送')
            return {'ok': True, 'msg': '已发送模拟指令'}

    def api_reset(self):
        with self.lock:
            self.sim_pub.publish(String(data=json.dumps({'action': 'reset'})))
            for d in self.devices.values():
                d['trail'].clear()
                d['task_id'] = None
                d['online'] = False
                d['last_seen'] = 0.0
            self.tasks = []
            self.pending_ack.clear()
            self.cooldown.clear()
            self.task_seq = 0
            self.events.clear()
            self._log('info', '演示已复位，重新生成初始任务')
            for spec in world.INITIAL_TASKS:
                self._create_task(spec['name'], spec['x'], spec['y'], spec['type'], 'auto')
            self._try_assign_pending()
            return {'ok': True, 'msg': '演示已复位'}

    # ---------------- HTTP 服务 ----------------
    def dashboard_bytes(self):
        if self._html is None:
            path = get_package_share_directory('air_ground_tower') + '/dashboard.html'
            with open(path, 'rb') as fh:
                self._html = fh.read()
        return self._html

    def start_http(self):
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self._httpd.daemon_threads = True
        self._httpd.app = self
        self._http_thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._http_thread.start()
        self.get_logger().info(f'二维塔台 GUI 已启动: http://{self.host}:{self.port}')


def _make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'TowerGUI/1.0'

        def log_message(self, fmt, *args):  # 屏蔽每条请求的默认日志，避免刷屏
            pass

        def _cors(self):
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

        def _json(self, obj, code=200):
            data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self._cors()
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ('/', '/index.html'):
                data = app.dashboard_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self._cors()
                self.end_headers()
                self.wfile.write(data)
            elif path == '/api/state':
                self._json(app.snapshot())
            elif path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
            else:
                self._json({'ok': False, 'error': 'not found'}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            length = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(body, dict):
                    body = {}
            except Exception:
                body = {}
            try:
                if path == '/api/task':
                    res = app.api_create_task(body)
                elif path == '/api/reset':
                    res = app.api_reset()
                else:
                    m = TASK_RE.match(path)
                    if m:
                        tids, act = m.group(1), m.group(2)
                        res = app.api_assign_task(tids) if act == 'assign' else app.api_cancel_task(tids)
                    else:
                        m = DEV_RE.match(path)
                        if m:
                            res = app.api_device(m.group(1), m.group(2))
                        else:
                            res = {'ok': False, 'error': 'not found'}
                self._json(res)
            except Exception as exc:  # 任何接口异常都返回 JSON，页面不会静默失败
                self._json({'ok': False, 'error': str(exc)}, 500)

    return Handler


def main(args=None):
    rclpy.init(args=args)
    node = TowerServer()
    try:
        node.start_http()
    except OSError as exc:
        node.get_logger().error(f'HTTP 端口 {node.port} 启动失败: {exc}')
        node.destroy_node()
        rclpy.shutdown()
        return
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
