"""Extend a reviewed-layer proposal from reached outputs over the measured tray network."""
import math
from collections import defaultdict
from shapely import LineString, Point, STRtree
from rf_symbols import antenna_hit, dot, mid, port_role, vector, encode_ports, decode_symbol
from trunk import tray_segments, grid, route_graph, shortest
from network_check import audit

def as_devices(radio):
    result=[]
    for s in radio.symbols:
        pts=s.marker()
        result.append(decode_symbol(s.kind,pts+[pts[0]],encode_ports(s)))
    return result

def skeleton(edges):
    # Small gaps occur at tees, fittings and bends. Require at least one end at each junction.
    tree=STRtree(edges)
    joins={}
    for i,edge in enumerate(edges):
        for p in edge.coords:
            x=Point(p)
            for j in tree.query(x,predicate='dwithin',distance=1250):
                if j==i:
                    continue
                other=edges[j]
                q=grid(other.interpolate(other.project(x)).coords[0])
                if math.dist(p,q)<10:
                    continue
                # Keep parallel adjacent trays separate.
                if abs(dot(vector(*edge.coords),vector(*other.coords)))>.97*edge.length*other.length:
                    dx,dy=vector(*edge.coords)
                    if abs(dx*(q[1]-p[1])-dy*(q[0]-p[0]))>max(35,.18*math.dist(p,q))*edge.length:
                        continue
                joins[tuple(sorted((p,q)))]=LineString([p,q])
    return list(joins.values())

def extend(rows,radio,base,sources,cfg,area, *, trays=None):
    if not sources or not base:return []
    symbols=as_devices(radio)
    edges=trays if trays is not None else tray_segments(rows,cfg,area)
    if not edges:return []
    threshold=cfg.get('全图接入搜索半径',1500)
    if not 0<threshold<=2000:raise ValueError('全图接入搜索半径超出范围')
    tree=STRtree(edges)
    pins={}
    geometry=STRtree([s.loop for s in symbols])
    # Ports are represented by their actual line ends, including the two GF outputs.
    for i,s in enumerate(radio.symbols):
        for pt,axis,role in s.ports:
            pins[pt]=(i,port_role(s,axis,role),axis)
    for p in radio.gaps:
        if any(any(antenna_hit(s,end) for s in symbols) for l in radio.cables
               if p in (l.coords[0],l.coords[-1]) for end in (l.coords[0],l.coords[-1])):
            pins[p]=(-1,'天线尾线',None)
    for i,s in enumerate(symbols):
        if s.kind in ('tx','dxtx') and not any(antenna_hit(s,p) for l in base for p in (l.coords[0],l.coords[-1])):
            pins[grid(mid(s.loop))]=(i,'天线',None)
    # A tap can supply a nearby antenna through a splitter with an identified TX lead.
    antenna_splitters=set()
    jumpers=[]
    # An antenna lead may stop beside a perpendicular GF pin. Keep the elbow as a suggestion.
    for q,(_,role,_) in pins.items():
        if role!='天线尾线':continue
        options=[]
        for p,(i,kind,axis) in pins.items():
            if kind!='分配出' or math.dist(p,q)>350:continue
            if any(l.distance(Point(p))<10 for l in base+jumpers):continue
            normal=(-axis[1],axis[0])
            dx=dot(vector(p,q),normal)
            if abs(dx)<65 or dot(vector(p,q),axis)<-50:continue
            a=grid(tuple(x+100*v for x,v in zip(p,axis)))
            b=grid(tuple(x+dx*v for x,v in zip(a,normal)))
            l=LineString([p,a,b,q])
            if l.is_simple and area.covers(l) and not any(l.intersection(s.loop).length>1 for s in symbols):
                options.append((i,l))
        if len(options)==1:
            i,l=options[0]
            antenna_splitters.add(i)
            jumpers.append(l)
    for p,(i,role,axis) in pins.items():
        if role!='分配出':continue
        if any(math.dist(p,l.coords[end])<=2 and any(antenna_hit(s,l.coords[other]) for s in symbols)
               for l in base for end,other in ((0,-1),(-1,0))):
            antenna_splitters.add(i)
    attachments=defaultdict(list)
    for p,(_,role,axis) in pins.items():
        lead=grid(tuple(a+90*u for a,u in zip(p,axis))) if axis else p
        for j in tree.query(Point(lead),predicate='dwithin',distance=threshold):
            edge=edges[j]
            q=grid(edge.interpolate(edge.project(Point(lead))).coords[0])
            attachments[p].append((int(j),q))
        attachments[p].sort(key=lambda t:math.dist(p,t[1]))
        attachments[p]=attachments[p][:3]
    # Join only existing runs, not a direct line between remote devices.
    graph=route_graph(edges+skeleton(edges),attachments.values())
    max_length=cfg['桥架建议最大长度']
    cache={}
    def connector(p,q):
        axis=pins[p][2]
        if not axis:return [p,q]
        if dot(vector(p,q),axis)>15:return [p,q]
        tip=grid(tuple(a+100*u for a,u in zip(p,axis)))
        shift=dot(vector(q,tip),axis)
        corner=grid(tuple(a+shift*u for a,u in zip(q,axis)))
        return [p,tip,corner,q]
    def route(p,q):
        # Short jumpers can turn outside adjacent equipment before rejoining a tray.
        ax,bx=pins[p][2],pins[q][2]
        if ax and bx and math.dist(p,q)<2300 and abs(dot(ax,bx))<.03:
            for d in (135,260,450,750,1000):
                u=grid(tuple(x+d*v for x,v in zip(p,ax)))
                v=grid(tuple(x+d*z for x,z in zip(q,bx)))
                corner=grid(tuple(x+dot(vector(u,v),bx)*z for x,z in zip(u,bx)))
                test=LineString([p,u,corner,v,q]).simplify(1)
                if dot(vector(p,test.coords[1]),ax)<10 or dot(vector(q,test.coords[-2]),bx)<10:continue
                if not test.is_simple or not area.covers(test):continue
                if any(test.intersection(symbols[k].loop).length>1 for k in geometry.query(test)):continue
                if any(test.intersection(buffered[k]).length>100 for k in wire_index.query(test)):continue
                return test
        choices=[]
        for _,head in attachments[p]:
            if head not in cache:cache[head]=shortest(head,graph,max_length)
            distances,prev=cache[head]
            for _,tail in attachments[q]:
                if tail not in distances:continue
                cost=distances[tail]+math.dist(p,head)+math.dist(q,tail)
                if cost>max_length or cost>math.dist(p,q)*2.3:continue
                choices.append((cost,head,tail))
        for cost,head,tail in sorted(choices):
            prev=cache[head][1]
            path=[tail]
            while path[-1]!=head:path.append(prev[path[-1]])
            nodes=connector(p,head)[:-1]+path[::-1]+connector(q,tail)[-2::-1]
            pts=[]
            for v in nodes:
                if not pts or v!=pts[-1]:pts.append(v)
            line=LineString(pts).simplify(1)
            if line.length<25 or line.length>max_length:continue
            # Preserve pin directions and keep any parallel feeders individually selectable.
            for offset in (0,90,-90,180,-180,280,-280):
                test=line
                if offset:
                    shifted=line.offset_curve(offset,join_style='mitre')
                    if shifted.is_empty or shifted.geom_type!='LineString':continue
                    if shifted.length<line.length*.8:continue
                    adjusted=[p,*shifted.coords,q]
                    test=LineString(adjusted).simplify(1)
                if not test.is_simple or not area.covers(test) or test.length>max_length:continue
                if any(test.intersection(symbols[k].loop).length>3 for k in geometry.query(test)
                       if not (k==pins[q][0] and pins[q][1]=='天线')):continue
                if any(test.intersection(buffered[k]).length>100 for k in wire_index.query(test)):continue
                return test
    extra=jumpers
    failed=set()
    def competing(p,q,a,b):
        # Two outputs on the same splitter are equivalent. Use the shorter exit.
        if q==b and pins[p][0]==pins[a][0] and pins[p][1]==pins[a][1]=='分配出':
            return False
        return (p==a or q==b) and (p,q)!=(a,b)
    selected = audit(symbols, base+extra, sources)
    while True:
        reached, existing_conflicts = selected
        ends=STRtree([Point(x) for l in base+extra for x in (l.coords[0],l.coords[-1])])
        free={p for p in pins if attachments[p] and
              len(ends.query(Point(p),predicate='dwithin',distance=2))==(1 if pins[p][1]=='天线尾线' else 0)}
        buffered=[l.buffer(15) for l in base+extra]
        wire_index=STRtree(buffered)
        proposals=[]
        free = sorted(free)
        for p in free:
            owner,role,_=pins[p]
            if owner not in reached or role not in ('贯通口','分配出','支路口'):continue
            for q in free:
                other,target,_=pins[q]
                if other in reached or target not in ('分配入','贯通口','天线','天线尾线'):continue
                if role=='支路口' and not (target.startswith('天线') or (target=='分配入' and other in antenna_splitters)):continue
                if role=='贯通口' and target.startswith('天线'):continue
                if role=='支路口' and math.dist(p,q)>20000:continue
                if (p,q) in failed or math.dist(p,q)>max_length:continue
                candidate=route(p,q)
                if candidate is None:
                    failed.add((p,q))
                    continue
                proposals.append((candidate.length,p,q,candidate))
        winner = first_valid_route(proposals, competing, symbols, base+extra, sources,
                                   reached, existing_conflicts)
        if winner is None:
            break
        line, selected = winner
        extra.append(line)
    return extra


def first_valid_route(proposals, competing, symbols, wires, sources, reached, conflicts):
    """Audit only contenders. A geometrically close but invalid rival cannot veto a route.

    There is exactly one candidate per ordered port pair in a round. The cache is
    discarded on acceptance because both occupancy and reachability then change.
    """
    checked = {}

    def evaluate(proposal):
        _, p, q, line = proposal
        if (p, q) not in checked:
            result = audit(symbols, [*wires, line], sources)
            updated, new_conflicts = result
            valid = len(updated) > len(reached) and not (new_conflicts - conflicts)
            checked[p, q] = result if valid else None
        return checked[p, q]

    ordered = sorted(proposals, key=lambda item: item[:3])
    for candidate in ordered:
        length, p, q, line = candidate
        assessment = evaluate(candidate)
        if assessment is None:
            continue
        margin = max(120, length * .04)
        rivals = (other for other in ordered
                  if abs(length - other[0]) < margin and competing(p, q, other[1], other[2]))
        if not any(evaluate(other) is not None for other in rivals):
            return line, assessment
    return None
