"""共享世界模型与 A* 路径规划。

坐标单位：米。世界范围 0~100 m（x 向东，y 向北，z 向上为高度）。
fleet_sim（设备端）和 tower_server（塔台端）都 import 这个文件，
保证两边对"地图长什么样"的理解完全一致。
"""
import heapq
import math

WORLD_W = 100.0
WORLD_H = 100.0
CELL = 2.0          # 栅格边长（m）
INFLATE = 2.0       # 障碍物外扩一圈（m），让航线不贴边
COLS = int(WORLD_W / CELL)
ROWS = int(WORLD_H / CELL)

# 模拟油田巡检场景里的障碍物（储罐区 / 厂房 / 仓库）
OBSTACLES = [
    {"name": "北侧储罐区", "rect": (16.0, 62.0, 30.0, 80.0)},
    {"name": "中心厂房", "rect": (40.0, 38.0, 56.0, 58.0)},
    {"name": "南侧仓库", "rect": (68.0, 20.0, 82.0, 38.0)},
    {"name": "东侧储罐区", "rect": (72.0, 62.0, 86.0, 78.0)},
]

# 5 台模拟设备：3 架无人机 + 2 台无人车
DEVICES = [
    {"id": "uav_01", "type": "uav", "x": 10.0, "y": 14.0, "alt": 25.0, "cruise": 4.0, "battery": 98.0},
    {"id": "uav_02", "type": "uav", "x": 50.0, "y": 10.0, "alt": 30.0, "cruise": 4.0, "battery": 92.0},
    {"id": "uav_03", "type": "uav", "x": 90.0, "y": 88.0, "alt": 22.0, "cruise": 4.0, "battery": 87.0},
    {"id": "ugv_01", "type": "ugv", "x": 8.0, "y": 50.0, "alt": 0.0, "cruise": 1.6, "battery": 95.0},
    {"id": "ugv_02", "type": "ugv", "x": 92.0, "y": 46.0, "alt": 0.0, "cruise": 1.6, "battery": 90.0},
]

# 打开 GUI 后自动生成的 5 个初始巡检任务（让画面立刻动起来）
INITIAL_TASKS = [
    {"name": "北侧管廊巡检", "x": 12.0, "y": 90.0, "type": "uav"},
    {"name": "北区储罐巡检", "x": 48.0, "y": 88.0, "type": "uav"},
    {"name": "东南门岗巡查", "x": 90.0, "y": 10.0, "type": "uav"},
    {"name": "中心厂区外围巡检", "x": 34.0, "y": 50.0, "type": "ugv"},
    {"name": "东侧储罐巡检", "x": 92.0, "y": 68.0, "type": "ugv"},
]


def _build_blocked():
    """把障碍物外扩后栅格化，得到一张"能不能走"的布尔表。"""
    grid = [[False] * ROWS for _ in range(COLS)]
    for i in range(COLS):
        cx = (i + 0.5) * CELL
        for j in range(ROWS):
            cy = (j + 0.5) * CELL
            for ob in OBSTACLES:
                x0, y0, x1, y1 = ob["rect"]
                if x0 - INFLATE <= cx <= x1 + INFLATE and y0 - INFLATE <= cy <= y1 + INFLATE:
                    grid[i][j] = True
                    break
    return grid


BLOCKED = _build_blocked()


def cell_of(x, y):
    i = int(math.floor(x / CELL))
    j = int(math.floor(y / CELL))
    return max(0, min(COLS - 1, i)), max(0, min(ROWS - 1, j))


def in_obstacle(x, y):
    """原始障碍物（未外扩）内判断，用于校验用户输入的任务坐标。"""
    for ob in OBSTACLES:
        x0, y0, x1, y1 = ob["rect"]
        if x0 <= x <= x1 and y0 <= y <= y1:
            return ob["name"]
    return None


def _nearest_free(i, j, radius=6):
    """如果起点/终点落在外扩后的禁区里，BFS 找最近的可通行格。"""
    if not BLOCKED[i][j]:
        return i, j
    frontier = [(i, j)]
    seen = {(i, j)}
    steps = 0
    while frontier and steps <= radius * 4:
        nxt = []
        for ci, cj in frontier:
            if not BLOCKED[ci][cj]:
                return ci, cj
            for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ni, nj = ci + di, cj + dj
                if 0 <= ni < COLS and 0 <= nj < ROWS and (ni, nj) not in seen:
                    seen.add((ni, nj))
                    nxt.append((ni, nj))
        frontier = nxt
        steps += 1
    return i, j


def _sight(a, b):
    """两点之间是否全程可通行（用于把 A* 的锯齿路径拉直）。"""
    ax, ay = a
    bx, by = b
    dist = math.hypot(bx - ax, by - ay)
    n = max(1, int(dist / 0.5))
    for k in range(1, n):
        x = ax + (bx - ax) * k / n
        y = ay + (by - ay) * k / n
        i, j = cell_of(x, y)
        if BLOCKED[i][j]:
            return False
    return True


def _simplify(points):
    """视线简化：能直达就跳过中间航点。"""
    if len(points) <= 2:
        return points
    out = [points[0]]
    i = 0
    while i < len(points) - 1:
        j = len(points) - 1
        while j > i + 1 and not _sight(points[i], points[j]):
            j -= 1
        out.append(points[j])
        i = j
    return out


def plan_path(start, goal):
    """A* 规划：返回 [[x, y], ...] 折线，起点为当前位置，终点为目标点。"""
    sx, sy = float(start[0]), float(start[1])
    gx, gy = float(goal[0]), float(goal[1])
    si, sj = cell_of(sx, sy)
    gi, gj = cell_of(gx, gy)
    si, sj = _nearest_free(si, sj)
    gi, gj = _nearest_free(gi, gj)

    if (si, sj) == (gi, gj):
        return [[sx, sy], [gx, gy]]

    dirs = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
            (-1, -1, 1.4142), (-1, 1, 1.4142), (1, -1, 1.4142), (1, 1, 1.4142))
    open_list = [(math.hypot(si - gi, sj - gj), 0.0, si, sj)]
    came = {}
    cost = {(si, sj): 0.0}
    closed = set()

    while open_list:
        _, g, i, j = heapq.heappop(open_list)
        if (i, j) in closed:
            continue
        closed.add((i, j))
        if (i, j) == (gi, gj):
            break
        for di, dj, c in dirs:
            ni, nj = i + di, j + dj
            if not (0 <= ni < COLS and 0 <= nj < ROWS):
                continue
            if BLOCKED[ni][nj]:
                continue
            # 斜穿时禁止"擦着障碍物角"通过
            if di and dj and (BLOCKED[i + di][j] or BLOCKED[i][j + dj]):
                continue
            ng = g + c
            if ng < cost.get((ni, nj), 1e18):
                cost[(ni, nj)] = ng
                came[(ni, nj)] = (i, j)
                h = math.hypot(ni - gi, nj - gj)
                heapq.heappush(open_list, (ng + h, ng, ni, nj))

    if (gi, gj) not in came:
        # 实在没路：退化成一条直线，至少让界面能显示出来
        return [[sx, sy], [gx, gy]]

    cells = []
    cur = (gi, gj)
    while cur != (si, sj):
        cells.append(cur)
        cur = came[cur]
    cells.reverse()

    pts = [[sx, sy]]
    for i, j in cells:
        pts.append([(i + 0.5) * CELL, (j + 0.5) * CELL])
    pts.append([gx, gy])
    return _simplify(pts)
