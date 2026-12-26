"""Directional RF reachability on reviewed geometry. No model or source edits."""

from collections import defaultdict, deque, Counter
from shapely import Point, STRtree
from rf_symbols import antenna_hit, port_role

# Kept available here for existing teaching scripts.
from rf_symbols import decode_symbol as decode_symbol, encode_ports as encode_ports


def terminals(symbols, ends, tree):
    pins = defaultdict(list)
    conflicts = set()
    for i, sym in enumerate(symbols):
        if sym.kind in ('tx', 'dxtx'):
            matched = [
                int(j)
                for j in tree.query(sym.loop, predicate='dwithin', distance=25)
                if antenna_hit(sym, ends[j])
            ]
            if len(matched) > 1:
                conflicts.add(i)
            for j in matched:
                pins[j].append((i, '天线'))
        for p, axis, role in sym.ports:
            role = port_role(sym, axis, role)
            hits = tree.query(Point(p), predicate='dwithin', distance=2)
            if len(hits) > 1:
                conflicts.add(i)
            for j in hits:
                pins[int(j)].append((i, role))
    for devices in pins.values():
        if len(devices) > 1:
            conflicts.update(i for i, _ in devices)
    return pins, conflicts


class FeederNetwork:
    """One immutable set of wires. Terminals are shared by drop and reachability checks."""

    def __init__(self, symbols, wires):
        self.symbols = tuple(symbols)
        self.ends = [Point(line.coords[j]) for line in wires for j in (0, -1)]
        self.tree = STRtree(self.ends)
        self.pins, self.conflicts = terminals(self.symbols, self.ends, self.tree)

    def drops(self, indices, warnings):
        """Map device sequence number to one actual KX endpoint. No mid-span taps."""
        symbols, ends = self.symbols, self.ends
        pins, conflicts = self.pins, self.conflicts
        result = {}
        for j, devices in pins.items():
            for i, role in devices:
                if role == '天线' and i not in conflicts:
                    result[indices[i]] = ends[j].coords[0]
        for i, s in enumerate(symbols):
            if s.kind not in ('tx', 'dxtx') or indices[i] in result:
                continue
            reason = '多端或共用端点' if i in conflicts else '未接入线端'
            p = s.loop.centroid
            warnings.append(f'未下弯  {s.kind}  X={p.x:.1f}  Y={p.y:.1f}  {reason}')
        return result

    def audit(self, sources):
        """Follow one input to both outputs. Endpoints connect, through crossings do not."""
        ends, tree = self.ends, self.tree
        pins, conflicts = self.pins, self.conflicts
        net = defaultdict(set)
        for i, p in enumerate(ends):
            net[i].add(i ^ 1)
            for j in tree.query(p, predicate='dwithin', distance=1):
                net[i].add(int(j))
        for j in pins:
            net[j] = {j ^ 1}
        queue = deque()
        for p in sources:
            queue.extend(int(j) for j in tree.query(Point(p), predicate='dwithin', distance=5))
        visited = set()
        reached = set()
        outlets = defaultdict(set)
        for end, devices in pins.items():
            for i, role in devices:
                if role in ('贯通口', '分配出', '支路口'):
                    outlets[i].add(end)
        while queue:
            j = queue.popleft()
            if j in visited:
                continue
            visited.add(j)
            if j not in pins:
                queue.extend(net[j] - visited)
                continue
            for i, role in pins[j]:
                if i in conflicts or role not in ('天线', '贯通口', '分配入'):
                    continue
                reached.add(i)
                for out in outlets[i] - {j}:
                    visited.add(out)
                    queue.append(out ^ 1)
        return reached, conflicts


def audit(symbols, wires, sources):
    return FeederNetwork(symbols, wires).audit(sources)


def drops_for(symbols, indices, wires, warnings):
    return FeederNetwork(symbols, wires).drops(indices, warnings)


def report(symbols, wires, sources, *, assessment=None):
    counts = Counter(s.kind for s in symbols)
    if not counts:
        return []
    if not sources:
        return ['信源待标注。可在 RF_SOURCE 层将 POINT 放在信源侧 KX 起点后复核全图。']
    reached, conflicts = assessment if assessment is not None else audit(symbols, wires, sources)
    linked = Counter(symbols[i].kind for i in reached)
    lines = ['从信源可达  ' + '  '.join(f'{k} {linked[k]}/{n}' for k, n in sorted(counts.items()))]
    for i, s in enumerate(symbols):
        if i in reached:
            continue
        p = s.loop.centroid
        issue = '端口冲突' if i in conflicts else '未确认连通'
        lines.append(f'{issue}  {s.kind}  X={p.x:.1f}  Y={p.y:.1f}')
    return lines
