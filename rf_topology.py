"""Electrical evidence uses endpoints. A line crossing a symbol is not a connection."""
from collections import defaultdict
import math
from shapely import Point,STRtree
from rf_features import topology
from radio import mid,TRAY

def contacts(scene,c):
    s=c.sym
    points=[p for p,axis,role in s.ports]
    target=s.loop
    size=math.sqrt(target.area)
    eps=max(.3,size*.035)
    candidates=scene.nearby(target,.5*size)-c.ids
    hits={};leaders=[]
    for i in sorted(candidates):
        line=scene.lines[i]
        if line.is_closed or line.length<eps*2 or scene.exclude.search(scene.rows[i][2]):continue
        for j in (0,-1):
            tip=line.coords[j]
            if points:
                d,k=min((math.dist(p,tip),k) for k,p in enumerate(points))
                if d>eps:continue
            elif target.distance(Point(tip))<=eps:k=0
            else:continue
            other=Point(line.coords[-1-j])
            if target.distance(other)<=eps:continue
            if '引线' in scene.rows[i][2] or 'leader' in scene.rows[i][2].lower():
                leaders.append((i,other))
            else:hits.setdefault(k,set()).add(i)
    return hits,leaders

def network(scene,cs):
    owners=defaultdict(set)
    for j,c in enumerate(cs):
        c.hits,c.leaders=contacts(scene,c)
        for ids in c.hits.values():
            for i in ids:owners[i].add(j)
        c.topo=topology([scene.lines[i] for i in c.ids if i in scene.lines],math.sqrt(c.sym.loop.area))
    for j,c in enumerate(cs):
        c.peer=any(any(other!=j and not (cs[other].ids&c.ids)
                       and cs[other].template!='编号与外框' for other in owners[i])
                   for ids in c.hits.values() for i in ids)
