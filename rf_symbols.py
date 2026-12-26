"""RF marker geometry and port conventions shared by detection, teaching and review."""

from dataclasses import dataclass, field
from typing import NamedTuple
import math
import re
from shapely import Point, Polygon


class Port(NamedTuple):
    point: tuple
    axis: tuple
    role: str


def port_role(symbol, axis, role):
    # Raw splitter stubs point outwards. Persist the electrical direction.
    if role == '分配口':
        return '分配出' if dot(axis, normal(symbol.axis)) > 0 else '分配入'
    return role


TRAY = re.compile(r'桥架|线槽|cable[ _-]?tray|tx-gx|预埋|钢管', re.I)
RF = re.compile(
    r'无线|天线|耦合|功分|公分|分配器|馈线|室分|射频|通信|通讯|antenna|lte|(?:^|[-_ ])(?:tx|dxtx|gf|oh|ant|rf|kx)(?:$|[-_ ])',
    re.I,
)


def vector(a, b):
    return (b[0] - a[0], b[1] - a[1])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def normal(a):
    return (-a[1], a[0])


def angle(u):
    return math.degrees(math.atan2(u[1], u[0]))


def unit(v):
    d = math.hypot(*v)
    return (v[0] / d, v[1] / d)


def mid(p):
    return tuple(p.centroid.coords[0])


@dataclass
class Symbol:
    kind: str
    loop: object
    axis: tuple
    border: set
    detail: set
    label: str = ''
    label_id: int = -1
    ports: list = field(default_factory=list)

    def marker(self):
        # Store orientation in vertex order. Moving or rotating the closed outline in CAD
        # also moves or rotates its orientation in stage 02.
        pts = list(self.loop.exterior.coords)[:-1]
        if len(pts) == 4:
            j = max(range(4), key=lambda i: dot(vector(pts[i], pts[(i + 1) % 4]), self.axis))
            pts = pts[j:] + pts[:j]
        return pts


def antenna_hit(s, pt):
    # Free attachment anywhere in the footprint. Only a route endpoint counts.
    if s.kind not in ('tx', 'dxtx'):
        return False
    return s.loop.distance(Point(pt)) <= min(25, 0.09 * math.sqrt(s.loop.area / math.pi))


def encode_ports(symbol):
    """Position relative to two adjacent sides, also valid after rotation or mirroring."""
    if not symbol.ports:
        return None
    a, b, _, d = symbol.marker()
    u, v = vector(a, b), vector(a, d)
    det = u[0] * v[1] - u[1] * v[0]
    pins = []
    for p, axis, role in symbol.ports:
        x, y = vector(a, p)
        role = port_role(symbol, axis, role)
        pins.append([(x * v[1] - y * v[0]) / det, (u[0] * y - u[1] * x) / det, role])
    return {'rf': symbol.kind, 'pins': pins}


def decode_symbol(kind, pts, meta):
    shape = Symbol(kind, Polygon(pts), (1, 0), set(), set())
    if kind in ('gf', 'oh') and meta and meta.get('rf') == kind and meta.get('pins'):
        if len(pts) != 5:
            raise ValueError(kind + ' 带端口的设备需要四顶点外框，请核对标记')
        a, b, _, d = pts[:4]
        u, v = vector(a, b), vector(a, d)
        if abs(u[0] * v[1] - u[1] * v[0]) < 1e-9:
            raise ValueError(kind + ' 端口坐标系退化，请核对外框')
        for x, y, role in meta['pins']:
            p = tuple(o + x * i + y * j for o, i, j in zip(a, u, v))
            shape.ports.append(Port(p, (0, 0), role))
    return shape
