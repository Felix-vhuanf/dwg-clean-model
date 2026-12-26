"""Build the same model geometry for preflight, export and numerical checks."""

from dataclasses import dataclass
import shapely as g
from shapely.affinity import translate
from geometry import mesh, parts
from steps import components, turn_pads


@dataclass(frozen=True)
class ModelGeometry:
    shapes: dict
    pads: list
    openings: object
    slab: object
    origin: tuple


def prepare(shapes, flights, pads, reviewed):
    shapes = {k: g.set_precision(g.make_valid(p), 0.1) for k, p in shapes.items()}
    wall = shapes['WALL']
    if not reviewed:
        pads = turn_pads(flights, wall)
    if reviewed:
        ox, oy = 0, 0
    else:
        x, y, X, Y = wall.bounds
        ox, oy = round((x + X) / 2, 1), round((y + Y) / 2, 1)
    holes = g.union_all([shapes['STAIR'], shapes['ESCALATOR'], *[p for p, _ in pads]], grid_size=0.1)
    floor = shapes['dm']
    # A quarter mm clearance avoids slivers when rotated CAD edges are re-read
    # after a change of origin and snapped onto the 0.1 mm model grid.
    cutters = holes if reviewed else holes.buffer(0.25, join_style='mitre')
    net = g.difference(floor, cutters, grid_size=0.1)
    if not floor.is_empty and net.is_empty:
        raise ValueError('梯段覆盖整个地面，请检查图层')
    if net.intersection(holes).area > 100:
        raise ValueError('地面扣洞不完整，请检查梯段轮廓')
    shapes['dm'] = net
    slab = g.difference(net, shapes['ELEVATOR'], grid_size=0.1) if reviewed else net
    if reviewed and slab.is_empty:
        raise ValueError('楼电梯覆盖整个地面，请检查输入轮廓。')
    return ModelGeometry(shapes, pads, holes, slab, (ox, oy))


def meshes(model, flights, cfg):
    """JZ-DM is the net slab. Elevators have a separate placeholder mesh."""
    ox, oy = model.origin
    shapes = model.shapes
    wall = shapes['WALL']
    if not shapes['COLUMN'].is_empty:
        wall = g.difference(wall, shapes['COLUMN'], grid_size=0.1)
    wall = translate(wall, -ox, -oy)
    for name, side in [('JZ-QT', 'side'), ('JZ-QT-1', 'top'), ('JZ-QT-2', 'bottom')]:
        yield name, mesh(wall, cfg['墙高'], side)
    for name, poly, height in [
        ('JZ-Z', shapes['COLUMN'], cfg['墙高']),
        ('JZ-DM', model.slab, cfg['板厚']),
        ('JZ-DT', shapes['ELEVATOR'], cfg['板厚']),
    ]:
        if not poly.is_empty:
            yield name, mesh(translate(poly, -ox, -oy), height)
    yield from components(flights, model.pads, cfg, ox, oy).items()


def assess(shapes, flights, pads):
    """Only reject invalid geometry. Uncertain design intent stays editable."""
    flags = []
    floor = shapes['dm']
    if floor.is_empty:
        return ['地面缺失，请先在 dm 绘制闭合外轮廓和预留洞，再使用 02。']
    if not floor.is_valid:
        raise ValueError('dm 无效 ' + g.is_valid_reason(floor))
    islands = parts(floor)
    if len(islands) > 1:
        flags.append(f'地面分为 {len(islands)} 块，请核对通道是否连续。')
    voids = g.union_all(
        [shapes['STAIR'], shapes['ESCALATOR'], shapes['ELEVATOR'], *[p for p, _ in pads]], grid_size=0.1
    )
    support = g.union(floor, voids, grid_size=0.1).buffer(100)
    g.prepare(support)
    columns = parts(shapes['COLUMN'])
    outside = [p.centroid for p in columns if not support.covers(p.centroid)]
    if outside:
        q = outside[0]
        flags.append(
            f'地面外有 {len(outside)}/{len(columns)} 个柱心，首处 X={q.x:.1f} Y={q.y:.1f}，检查漏面或室外柱。'
        )
    # A hole can be a shaft or courtyard. Report it instead of silently filling it.
    for island in islands:
        for ring in island.interiors:
            hole = g.Polygon(ring)
            if hole.area > 250000 and hole.intersection(voids).area < hole.area * 0.5:
                pt = hole.representative_point()
                flags.append(
                    f'独立洞口 {hole.area / 1e6:.2f} ㎡  X={pt.x:.1f} Y={pt.y:.1f}，核对预留洞或旧梯口。'
                )
    wall = shapes['WALL']
    ratio = wall.difference(support).area / max(1, wall.area)
    if ratio > 0.05:
        flags.append(f'地面未覆盖约 {ratio:.0%} 的墙体投影，请检查。')
    if floor.area / max(floor.length, 1) < 800 and wall.envelope.length > 80000:
        flags.append('地面轮廓狭长或碎片过多，请检查开敞区域。')
    # Only use individual rings to test the outer boundary, never fill courtyards in the model.
    shell = g.union_all([g.Polygon(p.exterior) for p in islands]).buffer(2)
    polys = [f.area() for f in flights]
    tree = g.STRtree(polys)
    for i, (f, poly) in enumerate(zip(flights, polys)):
        if shell.intersection(poly).area < 0.2 * poly.area:
            flags.append(f'{f.code} 大部分位于地面外，复核外延通道和梯口。')
        for j in tree.query(poly):
            if j >= i:
                continue
            ratio = poly.intersection(polys[j]).area / min(poly.area, polys[j].area)
            if ratio > 0.95:
                raise ValueError(f'{f.code} 与 {flights[j].code} 梯段几乎完全重叠，请检查重复图元。')
            if ratio > 0.01:
                flags.append(f'{f.code} 与 {flights[j].code} 梯段重叠 {ratio:.1%}，请核对。')
    return flags
