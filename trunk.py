"""Build review-only feeder routes from tray geometry and free device ports."""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import pairwise
import math
import re

from shapely import LineString, Point, STRtree, normalize
from rf_symbols import dot, normal, unit, vector, antenna_hit, mid

TRAY_NAME = re.compile(r'桥架|线槽|cable[ _-]?tray|^tx-gx$', re.I)
EXCLUDED = re.compile(r'图框|图例|标注|尺寸|legend|title|^rv_', re.I)

def grid(pt):
    return tuple(round(v, 1) for v in pt)

def midpoint_segments(edges):
    """Recover the shared run between two parallel tray edges."""
    index = STRtree(edges)
    pairs = []
    for i, edge in enumerate(edges):
        origin, end = edge.coords
        axis = unit(vector(origin, end))
        side = normal(axis)
        for j in index.query(edge, predicate='dwithin', distance=850):
            if j <= i:
                continue
            a, b = edges[j].coords
            if abs(dot(axis, unit(vector(a, b)))) < .9998:
                continue
            offsets = [dot(vector(origin, p), side) for p in (a, b)]
            width = abs(sum(offsets)/2)
            if not 90 <= width <= 850 or abs(offsets[0]-offsets[1]) > 22:
                continue
            left, right = sorted(dot(vector(origin, p), axis) for p in (a, b))
            start, stop = max(0, left), min(edge.length, right)
            overlap = stop-start
            if overlap < 900 or overlap < .55*min(edge.length, edges[j].length):
                continue
            offset = sum(offsets)/4
            coords = [grid(tuple(o + t*u + offset*v for o,u,v in zip(origin,axis,side)))
                      for t in (start,stop)]
            pairs.append((width, -overlap, i, int(j), LineString(coords)))
    used = set()
    for width, overlap, i, j, line in sorted(pairs, key=lambda p:p[:4]):
        if i in used or j in used:
            continue
        used.update((i,j))
        yield line

def tray_segments(rows, cfg, area):
    inferred = {(name.casefold(), str(color)) for name, color in cfg.get('桥架双线图层与颜色', [])}
    by_style = defaultdict(dict)
    explicit = []
    for row in rows:
        if row[0] != 'C':
            continue
        layer = row[2]
        key = (layer.casefold(), row[6] if len(row)>6 else '')
        is_tray = bool(TRAY_NAME.search(layer)) and not EXCLUDED.search(layer)
        if not is_tray and key not in inferred:
            continue
        values = list(map(float, row[4].split()))
        pts = [grid(p) for p in zip(values[::2], values[1::2])]
        if row[3]=='1' and pts[0]!=pts[-1]:
            pts.append(pts[0])
        for a,b in pairwise(pts):
            # Tiny marks and hatch strokes cannot be independent tray runs.
            # Retain short fittings belonging to a longer polyline.
            if math.dist(a,b) < (100 if len(pts)==2 else 12):
                continue
            line = LineString([a,b])
            if area is not None and not area.covers(line):
                continue
            if line.length >= 900:
                by_style[key][normalize(line).wkb] = line
            if is_tray and row[3]=='0':
                explicit.append((key,line))
    centers = {key:list(midpoint_segments(list(edges.values()))) for key,edges in by_style.items()}
    result = [l for paths in centers.values() for l in paths]
    # Some drawings use a dedicated tray centerline or a single schematic line.
    result.extend(l for key,l in explicit if not centers.get(key) or re.search('中心|center',key[0],re.I))
    return list({normalize(l).wkb:l for l in result}.values())

def bridge_fittings(lines):
    """Join facing collinear tray stubs across short fitting gaps, keeping lanes separate."""
    junctions = []
    for i,line in enumerate(lines):
        if line.length<900:continue
        a,b=line.coords
        for p,q in ((a,b),(b,a)):
            junctions.append((i,p,unit(vector(q,p))))
    tree=STRtree([Point(p) for _,p,_ in junctions])
    best={}
    for i,(owner,p,axis) in enumerate(junctions):
        options=[]
        for j in tree.query(Point(p),predicate='dwithin',distance=1250):
            other,q,back=junctions[j]
            if other==owner or math.dist(p,q)<15:continue
            if dot(axis,back)>-.999 or dot(axis,unit(vector(p,q)))<.998:continue
            if abs(dot(vector(p,q),normal(axis)))>30:continue
            options.append((math.dist(p,q),j))
        if options:
            best[i]=min(options)[1]
    return [LineString([junctions[i][1],junctions[j][1]]) for i,j in best.items()
            if i<j and best.get(j)==i]

def route_graph(segments, attachments):
    tree = STRtree(segments)
    knots = [set(tuple(l.coords)) for l in segments]
    for endpoint in sorted(set().union(*knots)):
        for j in tree.query(Point(endpoint),predicate='dwithin',distance=15):
            knots[j].add(endpoint)
    for connections in attachments:
        for i,p in connections:
            knots[i].add(p)
    graph = defaultdict(dict)
    for line, nodes in zip(segments,knots):
        a,b=line.coords
        dx,dy=vector(a,b)
        limit=dx*dx+dy*dy
        ordered=sorted(nodes,key=lambda p:(min(limit,max(0,(p[0]-a[0])*dx+(p[1]-a[1])*dy)),p))
        for a,b in pairwise(ordered):
            distance = math.dist(a,b)
            if distance:
                graph[a][b] = graph[b][a] = distance
    return graph

def shortest(source, graph, max_length):
    queue = [(0,source)]
    lengths = {source:0}
    previous = {}
    while queue:
        length, node = heappop(queue)
        if length != lengths[node]:
            continue
        for nxt, distance in graph[node].items():
            cost = length+distance
            if cost <= max_length and cost < lengths.get(nxt,math.inf):
                lengths[nxt] = cost
                previous[nxt] = node
                heappush(queue,(cost,nxt))
    return lengths,previous

def room_feeder(rows, radio, existing, cfg, area, sources, *, trays=None):
    """Use the tray end inside the labelled room. Mark the first feeder for approval."""
    segments = list(trays) if trays is not None else tray_segments(rows,cfg,area)
    labels = [tuple(map(float,r[3:5])) for r in rows if r[0]=='T'
              and '弱电综合设备室' in r[7] and area.covers(Point(*map(float,r[3:5])))]
    explicit = bool(sources)
    if not explicit and len(labels)!=1:
        return []
    if not segments:
        return []
    if len(sources)>1:return []
    anchor = sources[0] if explicit else labels[0]
    choices = []
    for segment in segments:
        if segment.length<1200:
            continue
        a,b=segment.coords
        for start,exit_pt in ((a,b),(b,a)):
            dist=math.dist(start,anchor)
            if dist>8000 or (explicit and dist>450):
                continue
            # A room stub points away from the label and ends at the corridor tray.
            if math.dist(exit_pt,anchor) < dist+900:
                continue
            if not any(other is not segment and other.distance(Point(exit_pt))<=450 for other in segments):
                continue
            choices.append((dist,start,exit_pt))
    choices.sort()
    if not choices or (len(choices)>1 and choices[1][0]-choices[0][0]<300):
        return []
    _,start,exit_pt=choices[0]
    if not explicit:
        sources.append(start)
    if any(line.distance(Point(sources[0]))<10 for line in existing):
        return []
    terminals=[]
    for sym in radio.symbols:
        for pin,axis,role in sym.ports:
            if role=='支路口' or pin in radio.linked_pins:
                continue
            if role=='分配口' and dot(axis,normal(sym.axis))>0:
                continue
            if math.dist(exit_pt,pin)>1250 or any(line.distance(Point(pin))<35 for line in existing):
                continue
            lead=grid(tuple(v+120*d for v,d in zip(pin,axis)))
            elbow=grid(tuple(v+dot(vector(lead,exit_pt),normal(axis))*d for v,d in zip(lead,normal(axis))))
            pts=list(dict.fromkeys([sources[0],start,exit_pt,elbow,lead,pin]))
            line=LineString(pts)
            if not line.is_simple or not area.covers(line):
                continue
            if any(line.intersection(s.loop).length>1 for s in radio.symbols):
                continue
            terminals.append((line.length,line))
    terminals.sort(key=lambda pair:pair[0])
    if not terminals or (len(terminals)>1 and terminals[1][0]-terminals[0][0]<150):
        return []
    first=terminals[0][1]
    leads=[first]
    # Check the other direction along the corridor when the room stub reaches a tee.
    # A second lead is a proposal, not a tee connection in the feeder.
    corridor=unit(vector(exit_pt,start))
    side=normal(corridor)
    first_pin=first.coords[-1]
    facing=next(axis for s in radio.symbols for p,axis,role in s.ports if p==first_pin)
    if abs(dot(facing,side))<.98:
        return leads
    options=[]
    for s in radio.symbols:
        if any(p==first_pin for p,_,_ in s.ports):
            continue
        for p,axis,role in s.ports:
            if role!='贯通口' or dot(axis,facing)>-.98 or math.dist(p,exit_pt)>12000:
                continue
            if dot(vector(exit_pt,p),facing)<500:
                continue
            if any(l.distance(Point(p))<35 for l in existing):
                continue
            lane=grid(tuple(x+dot(vector(exit_pt,p),corridor)*v for x,v in zip(exit_pt,corridor)))
            # Offset parallel runs so either candidate is independently selectable.
            shift=tuple(65*v for v in facing)
            entry=grid(tuple(a+b for a,b in zip(start,shift)))
            corner=grid(tuple(a+b for a,b in zip(lane,shift)))
            if facing_span(corner,facing,p,axis,segments,450) is None:
                continue
            leg=LineString(list(dict.fromkeys([sources[0],entry,corner,p])))
            if leg.is_simple and area.covers(leg) and not any(leg.intersection(obj.loop).length>1 for obj in radio.symbols):
                options.append(leg)
    if options:
        leads.append(min(options,key=lambda l:l.length))
    # A third exit is possible when a distinct tray continues across the corridor.
    across=unit(vector(start,exit_pt))
    straight=[]
    for s in radio.symbols:
        for p,axis,role in s.ports:
            if role!='贯通口' or dot(axis,across)>-.98 or p in radio.linked_pins:continue
            if not 250<dot(vector(exit_pt,p),across)<1600:continue
            if abs(dot(vector(exit_pt,p),side))>450:continue
            if not any(e.distance(Point(p))<200 and e.length>2000 for e in segments):continue
            shift=tuple(130*v for v in facing)
            entry=grid(tuple(a+b for a,b in zip(start,shift)))
            corner=grid(tuple(a+b for a,b in zip(exit_pt,shift)))
            approach=grid(tuple(a+240*v for a,v in zip(p,axis)))
            offset=dot(vector(corner,approach),axis)
            elbow=grid(tuple(a+offset*v for a,v in zip(corner,axis)))
            entry=grid(tuple(a+130*v for a,v in zip(entry,across)))
            leg=LineString([sources[0],entry,corner,elbow,approach,p])
            if leg.is_simple and area.covers(leg) and not any(leg.intersection(obj.loop).length>1 for obj in radio.symbols):
                straight.append(leg)
    if len(straight)==1:leads.extend(straight)
    return leads

def antenna_ends(symbols, existing):
    """Keep the far end of a lead attached to a TX out of the trunk port pool."""
    adjacency = defaultdict(set)
    antennas = [s for s in symbols if s.kind in ('tx','dxtx')]
    seeds = set()
    for wire in existing:
        a,b = grid(wire.coords[0]),grid(wire.coords[-1])
        adjacency[a].add(b)
        adjacency[b].add(a)
        for pt in (a,b):
            if any(antenna_hit(s,pt) for s in antennas):
                seeds.add(pt)
    stack = list(seeds)
    while stack:
        for nxt in adjacency[stack.pop()] - seeds:
            seeds.add(nxt)
            stack.append(nxt)
    return seeds

def nearby_branches(radio,existing,area):
    """A tap may supply one nearby antenna, and an antenna receives just one lead."""
    candidates = defaultdict(list)
    points = [p for l in existing for p in (l.coords[0],l.coords[-1])]
    for s in radio.symbols:
        for pin,axis,role in s.ports:
            if role!='支路口' or pin in radio.linked_pins or any(math.dist(pin,q)<35 for q in points):
                continue
            for ant in radio.missing:
                if any(antenna_hit(ant,p) for p in points):
                    continue
                target=mid(ant.loop)
                distance=math.dist(pin,target)
                if not 100<distance<=3000:
                    continue
                alignment=dot(unit(vector(pin,target)),axis)
                if alignment<.45:
                    continue
                ray=LineString([pin,target])
                end=grid(ray.intersection(ant.loop).coords[0])
                line=LineString([pin,end])
                if line.length<30 or (area is not None and not area.covers(line)):
                    continue
                if any(line.intersection(obj.loop).length>1 for obj in radio.symbols if obj is not ant):
                    continue
                score=distance*(2-alignment)
                candidates[pin].append((score,target,line))
                candidates[target].append((score,pin,line))
    winner={}
    for node,items in candidates.items():
        items.sort(key=lambda item:item[0])
        if len(items)==1 or items[1][0]>1.15*items[0][0]:
            winner[node]=items[0]
    return [line for p,(_,q,line) in winner.items() if p<q and q in winner and winner[q][1]==p]

def splitter_branches(rows,radio,existing,cfg,area, *, trays=None):
    """Prefer a facing GF input near a free tap if it serves a nearby antenna."""
    if trays is None:trays=tray_segments(rows,cfg,area)
    if not trays:return []
    free=[(p,a,r,s) for s in radio.symbols for p,a,r in s.ports if p not in radio.linked_pins and
          not any(l.distance(Point(p))<25 for l in existing)]
    pairs=[]
    for p,axis,role,s in free:
        if role!='支路口':continue
        for q,b,kind,t in free:
            if kind!='分配口' or dot(b,normal(t.axis))>0:continue
            if dot(axis,b)>-.98 or not 800<dot(vector(p,q),axis)<5000:continue
            if abs(dot(vector(p,q),normal(axis)))>800:continue
            if not any(math.dist(mid(ant.loop),q)<6000 and dot(vector(q,mid(ant.loop)),b)<0
                       for ant in radio.missing):continue
            lead=grid(tuple(x+250*a for x,a in zip(p,axis)))
            corner=grid(tuple(x+dot(vector(lead,q),normal(axis))*a for x,a in zip(lead,normal(axis))))
            l=LineString([p,lead,corner,q]).simplify(1)
            if not area.covers(l) or any(l.intersection(obj.loop).length>1 for obj in radio.symbols):continue
            if any(min(e.distance(l.interpolate(i/6,normalized=True)) for e in trays)>cfg['桥架端口距离']
                   for i in range(1,6)):continue
            pairs.append((p,q,l))
    return [l for p,q,l in pairs if sum(p==a or q==b for a,b,_ in pairs)==1]

def facing_span(start,axis,finish,other,segments,reach):
    """Short jumpers between facing terminals, longer runs require continuous tray evidence."""
    if axis is None or other is None:
        return None
    direction=unit(vector(start,finish))
    if min(dot(axis,direction),-dot(other,direction))<.985:
        return None
    line=LineString([start,finish])
    if line.length<=2000:
        return line
    intervals=[]
    for edge in segments:
        a,b=edge.coords
        if abs(dot(unit(vector(a,b)),direction))<.98:
            continue
        if max(abs(dot(vector(start,p),normal(direction))) for p in (a,b))>reach:
            continue
        intervals.append(sorted(dot(vector(start,p),direction) for p in (a,b)))
    stop=0
    for a,b in sorted(intervals):
        if a>stop+1250:
            break
        stop=max(stop,b)
    return line if stop>=line.length-reach else None

def corners(start,axis,finish,back,tree,reach):
    """Find tray-supported turns between terminal axes, including staggered parallel runs."""
    if axis is None or back is None or not len(tree):
        return []
    delta=vector(start,finish)
    if dot(delta,axis)<30 or dot(delta,back)>-30:
        return []
    recipes=[]
    det=dot(normal(axis),back)
    if abs(det)>.2:
        distance=dot(normal(delta),back)/det
        elbow=grid(tuple(p+distance*v for p,v in zip(start,axis)))
        if distance>=30 and dot(vector(finish,elbow),back)>30:
            recipes.append([start,elbow,finish])
    elif dot(axis,back)<-.99 and abs(dot(delta,normal(axis)))>350:
        # Align a transverse leg with an observed tray, rather than inventing a bend.
        span=dot(delta,axis)
        for edge in tree.geometries:
            if edge.length<900 or abs(dot(unit(vector(*edge.coords)),axis))>.03:
                continue
            offset=dot(vector(start,edge.coords[0]),axis)
            if not 40<offset<span-40:continue
            a=grid(tuple(p+offset*v for p,v in zip(start,axis)))
            b=grid(tuple(p+(span-offset)*v for p,v in zip(finish,back)))
            if edge.distance(LineString([a,b]))<=reach:
                recipes.append([start,a,b,finish])
    valid=[]
    for pts in recipes:
        # A turn needs a tray end/fitting. Two uninterrupted crossing centerlines
        # give no evidence of a junction.
        if any(not any(min(math.dist(p,e) for e in tree.geometries[k].coords)<=reach+450
                       for k in tree.query(Point(p),predicate='dwithin',distance=reach))
               for p in pts[1:-1]):
            continue
        route=LineString(pts)
        if route.length>math.dist(start,finish)*1.85:continue
        n=max(2,math.ceil(route.length/250))
        samples=[route.interpolate(j/n,normalized=True) for j in range(n+1)]
        _,distances=tree.query_nearest(samples,return_distance=True,all_matches=False)
        if max(distances)<=reach and sum(distances)/len(distances)<=reach*.7:
            valid.append(route)
    return valid

def suggest(rows, radio, existing, cfg, area=None, *, trays=None):
    if not cfg.get('桥架补线建议',True) or not radio.symbols:
        return []
    segments = list(trays) if trays is not None else tray_segments(rows,cfg,area)
    segments.extend(bridge_fittings(segments))
    max_drop = float(cfg.get('桥架端口距离',450))
    max_route = float(cfg.get('桥架建议最大长度',40000))
    if not 0 < max_drop <= 2000 or not 0 < max_route <= 200000:
        raise ValueError('桥架补线距离或最大长度超出范围')
    occupied = STRtree(existing)
    points = []
    ports = []
    gf_side={}
    for i,s in enumerate(radio.symbols):
        for p,axis,role in s.ports:
            pin = Point(p)
            if (role=='支路口' or p in radio.linked_pins
                or len(occupied.query(pin,predicate='dwithin',distance=35))
                or (area is not None and not area.covers(pin))):
                continue
            if s.kind=='gf' and len(s.ports)==3:
                gf_side[p]=dot(axis,normal(s.axis))>0
            ports.append((p,axis,i))
    antenna_points=antenna_ends(radio.symbols,existing)
    for p in radio.gaps:
        if grid(p) in antenna_points:
            continue
        if area is not None and not area.covers(Point(p)):
            continue
        if any(math.dist(p,q)<35 for q,_,_ in ports):
            continue
        ports.append((p,None,-1))
    index = STRtree(segments)
    for p,axis,owner in ports:
        options = []
        for j in index.query(Point(p),predicate='dwithin',distance=max_drop):
            line = segments[j]
            coords = [grid(line.interpolate(line.project(Point(p))).coords[0])]
            if axis is not None:
                # Match the port's outward direction when crossing a tray side.
                ray = LineString([p,tuple(a+max_drop*b for a,b in zip(p,axis))])
                intersection = ray.intersection(line)
                if intersection.geom_type=='Point' and not intersection.is_empty:
                    coords.append(grid(intersection.coords[0]))
            if axis is not None:
                tangent=unit(vector(*line.coords))
                if abs(dot(tangent,axis))>.98 and math.dist(coords[0],p)>25:
                    # Lead into an offset but parallel tray with a short diagonal.
                    advance=min(300,max_drop*.65)
                    approach=tuple(x+advance*d for x,d in zip(p,axis))
                    q=grid(line.interpolate(line.project(Point(approach))).coords[0])
                    if math.dist(q,p)<=max_drop:coords.append(q)
            for q in coords:
                delta = vector(p,q)
                if axis is not None and math.dist(p,q)>25 and dot(unit(delta),axis)<.45:
                    continue
                options.append((int(j),q))
        points.append(sorted(set(options),key=lambda t:(math.dist(p,t[1]),t))[:5])
    graph = route_graph(segments,points)
    symbols = [s.loop for s in radio.symbols]
    equipment = STRtree(symbols)
    matches = defaultdict(list)
    for i,(start,axis,owner) in enumerate(ports):
        for j in range(i+1,len(ports)):
            finish,other_axis,other=ports[j]
            if start in gf_side and gf_side.get(finish)==gf_side[start]:continue
            if owner==other or not 50<math.dist(start,finish)<=max_route:
                continue
            line=facing_span(start,axis,finish,other_axis,segments,max_drop)
            routes=[line] if line is not None else corners(start,axis,finish,other_axis,index,max_drop)
            for route in routes:
                if route.length>max_route or (area is not None and not area.covers(route)):
                    continue
                if any(route.intersection(symbols[k]).length>1 for k in equipment.query(route)):
                    continue
                if any(route.intersection(existing[k].buffer(30)).length>100 for k in occupied.query(route,predicate='dwithin',distance=30)):
                    continue
                cost=route.length
                matches[i].append((cost,j,route))
                matches[j].append((cost,i,route))
    for i, options in enumerate(points):
        start, _, owner = ports[i]
        for _, head in options:
            lengths, previous = shortest(head,graph,max_route)
            for j in range(i+1,len(ports)):
                finish, _, other = ports[j]
                if start in gf_side and gf_side.get(finish)==gf_side[start]:continue
                if owner==other or math.dist(start,finish)<300:
                    continue
                for _, tail in points[j]:
                    if tail not in lengths or lengths[tail]<250:
                        continue
                    cost = lengths[tail]+3*(math.dist(start,head)+math.dist(finish,tail))
                    path = [tail]
                    while path[-1]!=head:
                        path.append(previous[path[-1]])
                    nodes = list(dict.fromkeys([start,*reversed(path),finish]))
                    route = LineString(nodes)
                    if any(axis is not None and dot(axis,unit(vector(a,b)))<.3
                           for axis,a,b in ((ports[i][1],nodes[0],nodes[1]),(ports[j][1],nodes[-1],nodes[-2]))):
                        continue
                    if route.coords[-1]!=finish or not route.is_simple or not 0 < route.length <= max_route:
                        continue
                    if area is not None and not area.covers(route):
                        continue
                    if any(route.intersection(symbols[k]).length>10
                           for k in equipment.query(route,predicate='intersects')):
                        continue
                    if any(route.intersection(existing[k].buffer(30)).length>max(150,.12*route.length)
                           for k in occupied.query(route,predicate='dwithin',distance=30)):
                        continue
                    matches[i].append((cost,j,route))
                    matches[j].append((cost,i,route))
    # Once a pair is chosen, remove both occupied ports and all alternative
    # connections between those devices before considering the next tier.
    result=[]
    used=set()
    joined=set()
    while True:
        preferred={}
        for i,options in matches.items():
            if i in used:
                continue
            available=[]
            for cost,j,path in options:
                owners=frozenset((ports[i][2],ports[j][2]))
                if j in used or (-1 not in owners and owners in joined):
                    continue
                if any(path.intersection(other.buffer(25)).length>150 for other in result):
                    continue
                available.append((cost,j,path))
            if not available:
                continue
            best=min(available,key=lambda item:item[0])
            margin=max(220,.08*best[0])
            finalists=[item for item in available if item[0]<=best[0]+margin]
            if len({j for _,j,_ in finalists})>1:
                continue
            if len(finalists)>1 and len(index):
                def score(candidate):
                    cost,j,line=candidate
                    samples=[line.interpolate(t/12,normalized=True) for t in range(1,12)]
                    distances=index.query_nearest(samples,return_distance=True,all_matches=False)[1]
                    return cost+sum(distances)/len(samples)
                ranked=sorted(finalists,key=score)
                best=ranked[0]
                if any(score(option)-score(best)<20 and option[2].hausdorff_distance(best[2])>125
                       for option in ranked[1:]):
                    continue
            preferred[i]=best
        mutual=[(cost,i,j,path) for i,(cost,j,path) in preferred.items()
                if i<j and j in preferred and preferred[j][1]==i]
        if not mutual:
            return result
        _,i,j,path=min(mutual,key=lambda item:item[0])
        result.append(path)
        used.update((i,j))
        joined.add(frozenset((ports[i][2],ports[j][2])))
