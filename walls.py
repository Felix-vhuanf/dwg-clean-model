"""Wall recognition, cross-layer pairs and hatch boundaries."""
import math
from collections import defaultdict,Counter
import shapely as g
from shapely import LineString,Point,Polygon,STRtree
from geometry import parts,merged

def recover_walls(refs,unknown):
    # Resolve only unambiguous partners. Never recruit an already paired reference.
    edges=[LineString([a,b]) for l in refs for a,b in zip(l.coords,list(l.coords)[1:]) if math.dist(a,b)>=1200]
    tree=STRtree(edges)
    options=defaultdict(list)
    def partner(x,y,strict):
        a,b=x.coords;c,d=y.coords
        ux,uy=(b[0]-a[0])/x.length,(b[1]-a[1])/x.length
        if abs(ux*(d[1]-c[1])-uy*(d[0]-c[0]))>.002*y.length:return False
        w=x.distance(y)
        if strict and min(abs(w-v) for v in (120,150,180,200,240,250,300,350,400,500,600))>3:return False
        return 39.9<=w<=600.1 and abs(x.project(Point(c))-x.project(Point(d)))>=(.90 if strict else .7)*max(x.length,y.length)
    for x in unknown:
        if len(x.coords)!=2 or not 1200<=x.length<=60000:continue
        matches=[i for i in tree.query(x,predicate='dwithin',distance=601) if partner(x,edges[i],True)]
        if len(matches)==1:options[matches[0]].append(x)
    for i,items in options.items():
        y=edges[i]
        if len(items)==1 and not any(j!=i and partner(y,edges[j],False) for j in tree.query(y,predicate='dwithin',distance=601)):
            yield items[0]

def hatched_profiles(lines):
    # Only ignore strokes wholly contained in a thin closed structural profile.
    single=[l for l in lines if len(l.coords)==2 and l.length<2200]
    if len(single)<12:return [],set()
    tree=STRtree(single)
    exact=[];ignored=set()
    for l in lines:
        if len(l.coords)<5 or math.dist(l.coords[0],l.coords[-1])>.5:continue
        p=Polygon(l.coords[:-1])
        if not p.is_valid or p.area<100000 or p.area/p.length>550:continue
        shell=p.buffer(.5)
        hits=[single[i] for i in tree.query(shell,predicate='covers')]
        if len(hits)<12:continue
        angles=Counter(round(math.degrees(math.atan2(u.coords[1][1]-u.coords[0][1],u.coords[1][0]-u.coords[0][0])))%180 for u in hits)
        if max(angles.values())<10:continue
        exact.append(p)
        ignored.update(id(u) for u in [l,*hits])
        if len(hits)>100:
            # Hatch fragments cut off at a neighbouring block boundary.
            for i in tree.query(p,predicate='dwithin',distance=2400):
                u=single[i]
                if u.length<=1100 and p.distance(u)<2400 and id(u) not in ignored:
                    angle=round(math.degrees(math.atan2(u.coords[1][1]-u.coords[0][1],u.coords[1][0]-u.coords[0][0])))%180
                    if angles[angle]>=50 and min(abs(angle-90),angle,180-angle)>4:
                        ignored.add(id(u))
    return exact,ignored

def wall_model(lines,cfg,stat,guess,kept=None):
    # Rectangular wall outlines can be rotated. Preserve narrow closed profiles exactly.
    if kept is None:kept=[]
    polys=[]; segments={}
    for ln in lines:
        if ln.is_ring:
            pg=Polygon(ln)
            if pg.is_valid and pg.area>100 and pg.length/2<=cfg['墙线最大长度']+1200 and pg.minimum_rotated_rectangle.area>0:
                rect=pg.minimum_rotated_rectangle
                if min(math.dist(a,b) for a,b in zip(rect.exterior.coords,list(rect.exterior.coords)[1:]))<=1200 and not guess:
                    kept.append(ln);polys.append(pg);stat['原位闭合墙']+=1;continue
        for a,b in zip(ln.coords,list(ln.coords)[1:]):
            dist=math.dist(a,b)
            if dist>cfg['墙线最大长度']:stat['超长墙线']+=1
            if dist<(1200 if guess else 5):continue
            key=tuple(sorted(tuple(round(v,1) for v in p) for p in (a,b)))
            if key in segments:stat['重线']+=1
            else:segments[key]=LineString(key)
    lines=list(segments.values())
    if not lines:return merged(polys)
    tree=STRtree(lines)
    data=[]
    for line in lines:
        a,b=line.coords
        t=math.atan2(b[1]-a[1],b[0]-a[0])
        data.append((a,b,line.length,math.cos(t),math.sin(t)))
    candidates=[]
    for i,(a,b,L,x,y) in enumerate(data):
        for j in tree.query(lines[i],predicate='dwithin',distance=1001):
            if j<=i:continue
            c,d,M,u,v=data[j]
            if abs(x*v-y*u)>.004:continue
            h=(c[1]-a[1])*x-(c[0]-a[0])*y
            w=abs(h)
            if not 39.9<=w<=1000.1:continue
            if guess and min(abs(w-t) for t in [120,150,180,200,240,250,300,350,400,500,600,800])>2:continue
            t0,t1=sorted((p[0]-a[0])*x+(p[1]-a[1])*y for p in (c,d))
            ov=min(L,t1)-max(0,t0)
            ratio=ov/min(L,M)
            if ov<max(100,w*.9) or ratio<(.90 if guess else .62):continue
            if max(L,M)>cfg['墙线最大长度']:
                if guess or min(L,M)<cfg['墙线最大长度'] or ov/max(L,M)<.85:continue
            strict=w<=600 and ratio>.8 and max(L,M)<1.15*min(L,M)
            if not strict and w<199 and ratio<.85:continue
            # Prefer aligned ends and similar spans. Consume only the shared interval.
            z0,z1=sorted((p[0]-c[0])*u+(p[1]-c[1])*v for p in (a,b))
            candidates.append((not strict,round(1-ratio,2),w,-ov,i,int(j),h,(max(0,t0),min(L,t1)),(max(0,z0),min(M,z1))))
    def pos(i,t,h=0):
        a,b,L,x,y=data[i]
        return a[0]+t*x-h*y,a[1]+t*y+h*x
    used=defaultdict(list)
    for loose,_,w,_,i,j,h,ab,cd in sorted(candidates):
        if any(min(b,d)-max(a,c)>1 for k,(a,b) in ((i,ab),(j,cd)) for c,d in used[k]):continue
        a,b=ab
        if b-a>cfg['墙线最大长度']:stat['超长双线保护']+=1
        polys.append(Polygon([pos(i,a),pos(i,b),pos(i,b,h),pos(i,a,h)]))
        used[i].append(ab);used[j].append(cd)
        stat['分段或宽墙配对' if loose else '严格配对']+=1
    if not guess:
        for i,(_,_,L,x,y) in enumerate(data):
            if L>cfg['墙线最大长度']:continue
            t=0
            for lo,hi in sorted(used[i])+[(L,L)]:
                if lo-t>=(40 if not used[i] else 120):
                    polys.append(LineString([pos(i,t),pos(i,lo)]).buffer(cfg['默认墙厚']/2,cap_style='flat'))
                    stat['单线加厚']+=1
                t=max(t,hi)
    kept.extend(l for i,l in enumerate(lines) if used[i] or (not guess and 40<=l.length<=cfg["墙线最大长度"]))
    w=merged(polys)
    r=cfg['墙缝修补']/2
    if r>0 and not guess:
        w=w.buffer(r,join_style=2,mitre_limit=1.5).buffer(-r,join_style=2,mitre_limit=1.5)
    return merged([p for p in parts(g.make_valid(w)) if p.area>50])

