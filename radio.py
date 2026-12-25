"""Match radio drafting symbols in vector space. Only used on the raw DWG in stage 01."""
from collections import defaultdict,Counter
from dataclasses import dataclass,field
import math,re
import shapely as g
from shapely import Point,LineString,Polygon,STRtree

ANT=re.compile(r'^(?:(定向|板状|全向|普通)?天线|ANT|DXTX|TX)[\s._#-]*\d+[A-Z]?$|^(定向|板状)天线$',re.I)
EXCLUDE=re.compile(r'图框|图例|尺寸|标注|索引|半径|覆盖范围|legend|title|dimension|^rv_',re.I)
TRAY=re.compile(r'桥架|线槽|cable[ _-]?tray|tx-gx|预埋|钢管',re.I)
RF=re.compile(r'无线|天线|耦合|功分|公分|分配器|馈线|室分|射频|通信|通讯|antenna|lte|(?:^|[-_ ])(?:tx|dxtx|gf|oh|ant|rf|kx)(?:$|[-_ ])',re.I)
BUILDING=re.compile(r'wall|column|stair|escalator|楼梯|扶梯|门窗|柱|墙|地面|^dm$|广播|时钟|监控|照明|给排水|消防|电源|电话',re.I)

def vector(a,b):
    return (b[0]-a[0],b[1]-a[1])
def dot(a,b):
    return a[0]*b[0]+a[1]*b[1]
def normal(a):
    return (-a[1],a[0])
def angle(u):
    return math.degrees(math.atan2(u[1],u[0]))
def unit(v):
    d=math.hypot(*v)
    return (v[0]/d,v[1]/d)
def mid(p):
    return tuple(p.centroid.coords[0])

@dataclass
class Symbol:
    kind:str
    loop:object
    axis:tuple
    border:set
    detail:set
    label:str=''
    label_id:int=-1
    ports:list=field(default_factory=list)
    def marker(self):
        # Store orientation in vertex order. Moving or rotating the closed outline in CAD
        # also moves or rotates its orientation in stage 02.
        pts=list(self.loop.exterior.coords)[:-1]
        if len(pts)==4:
            j=max(range(4),key=lambda i:dot(vector(pts[i],pts[(i+1)%4]),self.axis))
            pts=pts[j:]+pts[:j]
        return pts

@dataclass
class Recognition:
    records:list=field(default_factory=list)
    proposals:list=field(default_factory=list)
    symbols:list=field(default_factory=list)
    hidden:set=field(default_factory=set)
    refs:dict=field(default_factory=dict)
    cables:list=field(default_factory=list)
    labels:dict=field(default_factory=dict)
    missing:list=field(default_factory=list)
    styles:set=field(default_factory=set)
    adjusted:list=field(default_factory=list)
    gaps:list=field(default_factory=list)
    linked_pins:dict=field(default_factory=dict)

def triangle_inside(center,radius,lines):
    # A straight diameter and two arms that meet at one point ON that diameter.
    # A simple circle, a crossed circle, or a splitter with arms outside does not qualify.
    for i,line in lines:
        a,b=line.coords
        if abs(line.length-2*radius)>.08*radius or line.distance(Point(center))>.06*radius:continue
        axis=unit(vector(a,b))
        arms=[]
        for j,q in lines:
            if i==j:continue
            c,d=sorted(q.coords,key=lambda v:math.dist(v,center))
            if math.dist(c,center)>.4*radius or abs(math.dist(d,center)-radius)>.08*radius:continue
            if line.distance(Point(c))>.06*radius:continue
            u=unit(vector(c,d))
            if .25<abs(dot(u,axis))<.91:arms.append((j,c,u))
        for j,c,u in arms:
            for k,d,v in arms:
                if j==k or math.dist(c,d)>.055*radius:continue
                if dot(u,axis)*dot(v,axis)<0 or dot(u,normal(axis))*dot(v,normal(axis))>0:continue
                if abs(dot(u,axis)-dot(v,axis))>.13:continue
                return (axis if dot(u,axis)>0 else (-axis[0],-axis[1])),{i,j,k}
    return None

def rectangular(p,lines):
    pts=list(p.exterior.coords)[:-1]
    if len(pts)!=4 or p.area/p.minimum_rotated_rectangle.area<.995:return
    a,b,c,d=pts
    if math.dist(a,b)<math.dist(b,c):a,b,c,d=b,c,d,a
    w,h=math.dist(a,b),math.dist(b,c)
    if not 1.65<=w/h<=4.5:return
    org=mid(p)
    x=unit(vector(a,b));y=normal(x)
    def local(q):
        v=vector(org,q)
        return dot(v,x)/w,dot(v,y)/h
    ports={-1:[],1:[]};through=[];tap=[];elbow=[]
    for i,l in lines:
        (u,v),(s,t)=map(local,l.coords)
        if abs(s-u)<.045 and abs(t-v)>.23:
            if abs(v)>abs(t):u,v,s,t=s,t,u,v
            sign=1 if t>0 else -1
            if abs(abs(v)-.5)<.065 and v*t>0 and .77<abs(t)<2.7:
                ports[sign].append((u,i,abs(t-v)))
            if abs(u)<.12 and abs(v)<.41 and .62<abs(t)<1.7:
                tap.append((u,v,i,sign))
        if abs(t-v)<.06:
            if min(u,s)<-.53 and max(u,s)>.53 and abs(v)<.20:
                through.append(i)
            if .16<abs(s-u)<.51 and abs(v)<.41:elbow.append((u,v,s,i))
    # Coupler: central through-line plus an actual connected L tap.
    if through:
        for u,v,i,side in tap:
            for a,b,c,j in elbow:
                if abs(v-b)<.055 and min(abs(a-u),abs(c-u))<.035 and abs(b)>.07:
                    return 'oh',(x[0]*side,x[1]*side),{through[0],i,j}
        return
    # Splitter: three outward stubs. Two symmetrical outputs and one centred input.
    for side in (-1,1):
        if len(ports[side])!=2 or len(ports[-side])!=1:continue
        (a,i,l),(b,j,m)=sorted(ports[side]);c,k,n=ports[-side][0]
        if -.47<a<-.12 and .12<b<.47 and abs(a+b)<.09 and abs(c)<.08 and max(l,m,n)<1.35*min(l,m,n):
            return 'gf',(x[0]*side,x[1]*side),{i,j,k}

def identify(segments,labels,radio,allow_plain=False):
    """Recover rings from endpoints without creating new junctions at crossings."""
    if not segments:return
    keys=list(segments)
    edges=[segments[k] for k in keys]
    tree=STRtree(edges)
    try:
        polys=g.build_area(g.MultiLineString(edges))
    except g.errors.GEOSException:
        return
    for pg in g.get_parts(polys):
        if pg.geom_type!='Polygon' or not pg.is_valid or not 8000<=pg.area<=4000000:continue
        p=Polygon(pg.exterior)
        n=len(p.exterior.coords)-1
        if n!=4 and not 8<=n<=160:continue
        center=mid(p)
        radius=math.sqrt(p.area/math.pi)
        if n>4 and any(abs(math.dist(q,center)-radius)>.09*radius for q in p.exterior.coords):continue
        if n==4 and p.area/p.minimum_rotated_rectangle.area<.995:continue
        nearby=tree.query(p,predicate='dwithin',distance=radius*1.5)
        border=set();lines=[]
        edge=p.boundary
        for j in nearby:
            l=edges[j]
            if edge.covers(l):
                border.add(keys[j])
            else:lines.append((keys[j],l))
        if not border:continue
        lab=sorted((math.dist(center,pt),i,s) for i,(pt,s,height) in labels.items()
                   if math.dist(center,pt)<=min(3000,max(4.3*radius,height*3.2)))
        if len(lab)>1 and lab[1][0]<lab[0][0]*1.15:lab=[]
        ref,text=(lab[0][1],lab[0][2]) if lab else (-1,'')
        if n==4:
            found=rectangular(p,lines)
            if found:
                k,axis,details=found
                sym=Symbol(k,p,axis,border,details)
                for key in sorted(details):
                    l=segments[key]
                    for a,b in (l.coords,list(l.coords)[::-1]):
                        if p.distance(Point(a))<2:continue
                        outward=unit(vector(b,a))
                        role='分配口' if k=='gf' else '贯通口' if abs(dot(axis,outward))>.98 else '支路口'
                        sym.ports.append((a,outward,role))
                if len(sym.ports)==3:yield sym
            elif allow_plain and re.search('板状|定向|DXTX',text,re.I) and not lines:
                a,b,c=list(p.exterior.coords)[:3]
                axis=unit(vector(a,b) if math.dist(a,b)>math.dist(b,c) else vector(b,c))
                yield Symbol('dxtx',p,axis,border,set(),text,ref)
        else:
            match=triangle_inside(center,radius,lines)
            if match and (radio or text) and not re.search('板状|定向|DXTX',text,re.I):
                axis,details=match
                yield Symbol('tx',p,axis,border,details,text,ref)

def style(r):
    return (r[1],r[2].lower(),r[6] if len(r)>6 else '')

def antenna_hit(s,pt):
    # Free attachment anywhere in the footprint. Only a route endpoint counts.
    if s.kind not in ('tx','dxtx'):return False
    return s.loop.distance(Point(pt))<=min(25,.09*math.sqrt(s.loop.area/math.pi))

def port_matches(symbols,a,b,limit):
    # a: last vertex at equipment, b: previous vertex out on the feeder.
    # Only the free end of a drawn lead is a port, never the side of the rectangle.
    if a==b:return []
    forward=unit(vector(a,b))
    matches=[]
    for j,s in enumerate(symbols):
        for pt,axis,role in s.ports:
            gap=math.dist(a,pt)
            if gap>limit:continue
            v=vector(pt,b)
            if dot(v,axis)<min(5,math.dist(a,b)*.2) or dot(v,forward)<=0:continue
            # Permit an actual bend at a pin. For overshoots/gaps require alignment.
            if gap>2 and dot(axis,forward)<.86:continue
            if abs(dot(vector(a,pt),normal(forward)))>min(40,math.dist(a,b)*.16):continue
            if gap>2 and dot(unit(v),forward)<.96:continue
            matches.append((gap,j,pt,role))
    return sorted(matches)

def tap_repair(symbols, line, end, radius):
    """Correct a displaced antenna lead only on the outward side of one nearby L tap."""
    pts = list(line.coords)
    if end == 0:
        pts.reverse()
    before, tip = pts[-2:]
    direction = unit(vector(tip, before))
    choices = []
    for owner, symbol in enumerate(symbols):
        for pin, axis, role in symbol.ports:
            if role not in ('支路口','分配口') or math.dist(tip, pin) > radius:
                continue
            if role=='分配口' and dot(axis,normal(symbol.axis))<0:
                continue
            if dot(axis, direction) < .93 or dot(axis, vector(pin, before)) < 250:
                continue
            # Require the original wire to arrive at the short side containing the tap.
            reach = dot(axis, vector(pin, tip))
            if reach < -250 or abs(dot(normal(axis), vector(pin, tip))) > 300:
                continue
            if dot(axis, vector(mid(symbol.loop), tip)) <= 0:
                continue
            # Preserve the incoming run up to a short right-angle offset in front of the tap.
            lead = min(120, dot(axis, vector(pin, before)) / 3)
            offset = (lead - reach) / dot(direction, axis)
            bend = tuple(round(t + offset*d, 1) for t,d in zip(tip,direction))
            elbow = tuple(round(t + lead*d, 1) for t,d in zip(pin,axis))
            tail = [bend,elbow,pin] if math.dist(bend,elbow)>10 else [pin]
            corrected = pts[:-1] + tail
            route = LineString(corrected if end else corrected[::-1])
            if not route.is_simple or any(LineString([before,*tail]).intersection(obj.loop).length>1
                    for obj in symbols if obj.kind in ('gf','oh')):
                continue
            choices.append((owner, pin, route,role))
    return choices[0] if len(choices)==1 else None

def fit_ports(result,limit,tap_radius=0):
    proposals=defaultdict(list)
    repairs={}
    for i,l in enumerate(result.cables):
        for end,adj in ((0,1),(-1,-2)):
            a,b=l.coords[end],l.coords[adj]
            if any(antenna_hit(s,a) for s in result.symbols):continue
            options=port_matches(result.symbols,a,b,limit)
            opposite=l.coords[-1 if end==0 else 0]
            if any(antenna_hit(s,opposite) for s in result.symbols):
                options=[o for o in options if o[3]!='贯通口' and not (
                    o[3]=='分配口' and any(pt==o[2] and dot(axis,normal(result.symbols[o[1]].axis))<0
                    for pt,axis,_ in result.symbols[o[1]].ports))]
                if not options and tap_radius:
                    repair=tap_repair(result.symbols,l,end,tap_radius)
                    if repair:
                        owner, pin, route, role=repair
                        repairs[i]=route
                        options=[(math.dist(a,pin),owner,pin,role)]
            if not options or (len(options)>1 and options[1][0]-options[0][0]<40):
                result.gaps.append(a)
                continue
            gap,j,pt,role=options[0]
            proposals[pt].append((i,end,role,gap))
    edits=defaultdict(dict)
    for pt,items in proposals.items():
        if len(items)>1:
            result.gaps.extend(result.cables[i].coords[end] for i,end,*_ in items)
            continue
        i,end,role,gap=items[0]
        edits[i][end]=(pt,role)
    for i,changes in edits.items():
        l=result.cables[i]
        pts=list(l.coords)
        for end,(pt,role) in changes.items():pts[end]=pt
        new=repairs[i] if i in repairs else LineString(pts)
        if new.is_closed or not new.is_simple or new.length<5:
            result.gaps.extend(l.coords[j] for j in changes)
            continue
        if not l.equals_exact(new,.01):
            result.adjusted.append(l)
            result.cables[i]=new
        for pt,role in changes.values():result.linked_pins[pt]=role

def trace(rows,curves,result,explicit,limit,tap_radius=0):
    """Use exact endpoint graphs, not intersecting polygons or nearest-neighbour wiring."""
    from layers import layer
    if not result.symbols:return
    tree=STRtree([s.loop for s in result.symbols])
    pins=[Point(pt) for s in result.symbols for pt,axis,role in s.ports]
    ptree=STRtree(pins)
    groups=defaultdict(dict)
    for i,l in curves.items():
        r=rows[i];name=r[2]
        if i in result.hidden or i in result.refs or name.lower() in explicit:continue
        if layer(name)=='KX':continue
        if l.is_closed or l.length<12 or l.length>150000 or TRAY.search(name) or BUILDING.search(name):continue
        if l.length>1.8*math.dist(l.coords[0],l.coords[-1]):continue
        groups[style(r)][i]=l
    linked=set()
    for key,pool in groups.items():
        # Each connected set is traversed from endpoints only. Crossings stay disconnected.
        ends=defaultdict(list);anchors=defaultdict(set);points=defaultdict(set)
        # One spatial query per style instead of constructing and querying
        # separate GEOS objects for each end of every drawing primitive.
        tips=[]
        for i,l in pool.items():
            coords=list(l.coords)
            for a,b in ((coords[0],coords[1]),(coords[-1],coords[-2])):
                ends[a].append(i)
                if a!=b:tips.append((i,a,b))
        if not tips:continue
        end_points=g.points([a for i,a,b in tips])
        for k,j in zip(*tree.query(end_points,predicate='dwithin',distance=30)):
            i,a,_=tips[k]
            if antenna_hit(result.symbols[j],a):
                anchors[i].add(int(j));points[a].add(int(j))
        if pins:
            for k in sorted(set(ptree.query(end_points,predicate='dwithin',distance=limit)[0])):
                i,a,b=tips[k]
                opts=port_matches(result.symbols,a,b,limit)
                if opts and (len(opts)==1 or opts[1][0]-opts[0][0]>=40):
                    anchors[i].add(opts[0][1]);points[a].add(opts[0][1])
        if not anchors:continue
        visited=set();chains=[]
        for i in anchors:
            if i in visited:continue
            stack=[i];ids=set();branch=False
            while stack:
                j=stack.pop()
                if j in ids:continue
                ids.add(j)
                for p in [pool[j].coords[0],pool[j].coords[-1]]:
                    if len(ends[p])>2:branch=True
                    stack.extend(ends[p])
            visited.update(ids)
            if branch or len(ids)>80:continue
            line=g.line_merge(g.MultiLineString([pool[j] for j in sorted(ids)]))
            if line.geom_type!='LineString' or not line.is_simple or line.is_closed:continue
            # After joining collinear or bent pieces, internal vertices no longer count as endpoints.
            devices=points[line.coords[0]] | points[line.coords[-1]]
            if devices:chains.append((ids,devices,line))
        # Infer the style from independent antenna contacts, never from colour alone.
        antennas={j for _,ds,_ in chains for j in ds if result.symbols[j].kind in ('tx','dxtx')}
        purity=sum(len(ids) for ids,ds,l in chains)/len(pool)
        trusted=len(antennas)>=2 and purity>=.62
        for ids,ds,l in chains:
            if len(ds)<2 and not (trusted and ds & antennas):
                for i in ids:
                    if RF.search(key[1]):result.refs[i]='RV_WIRE'
                continue
            if not trusted and (not RF.search(key[1]) or purity<.25):
                if RF.search(key[1]):
                    for i in ids:result.refs[i]='RV_WIRE'
                continue
            if ds & antennas and any(
                role=='贯通口' and Point(pin).distance(l.boundary)<=2
                for idx in ds for pin,axis,role in result.symbols[idx].ports):
                for source_id in ids:result.refs[source_id]='RV_WIRE'
                continue
            result.cables.append(l)
            result.hidden.update(ids)
            linked.update(ds)
            result.styles.add(key)
    fit_ports(result,limit,tap_radius)
    result.missing=[s for j,s in enumerate(result.symbols) if s.kind in ('tx','dxtx') and j not in linked]

def detect(rows,cfg,window=None):
    from layers import DEV,device,short
    result=Recognition()
    if not cfg.get('通信符号识别',True):return result
    lm={k.lower() for k in cfg.get('图层映射',{})}
    bm={k.lower() for k in cfg.get('块名映射',{})}
    labels={};groups=defaultdict(dict);blocked=set();curves={}
    for i,r in enumerate(rows):
        if r[0] not in ('T','B','C'):continue
        parent,name=r[1:3]
        skip=parent in blocked or name.lower() in lm or EXCLUDE.search(name)
        if r[0]=='B':
            if skip or EXCLUDE.search(r[4]) or r[4].lower() in bm:
                blocked.add(r[3])
            continue
        if skip:continue
        if r[0]=='T':
            text=r[7].strip()
            if ANT.fullmatch(text):
                pt=tuple(map(float,r[3:5]))
                if window is None or window.covers(Point(pt)):labels[i]=(pt,text,float(r[5]))
            continue
        if TRAY.search(name) or BUILDING.search(name):continue
        values=list(map(float,r[4].split()))
        pts=list(zip(values[::2],values[1::2]))
        if len(pts)<2 or len(pts)>240:continue
        if r[3]=='1' and pts[0]!=pts[-1]:pts.append(pts[0])
        l=g.set_precision(LineString(pts),.1)
        if l.is_empty or l.length<2 or (window is not None and not window.covers(l)):continue
        curves[i]=l
        if l.length>9000:continue
        group=groups[style(r)]
        for n,(a,b) in enumerate(zip(l.coords,list(l.coords)[1:])):
            if 2<=math.dist(a,b)<=3000:
                group[i,n]=LineString([a,b])
    found=[];known=set()
    # Retry drawings where a few edges were moved to another layer. Combine just
    # the same pen and parent block, never a different-colour crossing or tray.
    def passes():
        by_pen=defaultdict(dict)
        for key,segments in groups.items():
            yield key,segments
            if RF.search(key[1]) or key[1] in ('0','1','defpoints'):
                by_pen[key[0],key[2]].update(segments)
        for (parent,pen),segments in by_pen.items():
            if len({rows[i][2] for i,n in segments})>1:
                yield (parent,'',pen),segments
    for key,segments in passes():
        if len(segments)<4:continue
        radio=bool(RF.search(key[1]))
        for s in identify(segments,labels,radio,True):
            # A polyline must belong to a single symbol, never swallow a connected route.
            used=s.border|s.detail
            ids={i for i,n in used}
            if ids & known:continue
            if any(len(curves[i].coords)-1!=sum(j==i for j,n in used) for i in ids):continue
            s.border={i for i,n in s.border}
            s.detail={i for i,n in s.detail}-s.border
            found.append(s)
            known.update(ids)
    from rf_engine import classify
    found=classify(rows,cfg,window,found,result,curves)
    counts=Counter(s.label_id for s in found if s.label_id>=0)
    for s in found:
        if s.label_id>=0 and counts[s.label_id]!=1:s.label_id=-1
        if s.kind not in cfg.get('保留设备',DEV):continue
        if any(s.loop.intersection(p.loop).area>.8*s.loop.area for p in result.symbols):continue
        result.symbols.append(s)
        result.hidden.update(s.border)
        for i in s.detail:result.refs[i]='RV_PORT'
        if s.label_id>=0:result.labels[s.label_id]='RV_ANT'
    for i in labels:
        if i not in result.labels:result.labels[i]='RV_LINK'
    if cfg.get('保留馈线',True):
        limit=float(cfg.get('端口修正上限',200))
        if not 0<=limit<=300:raise ValueError('端口修正上限需在 0 到 300 mm 之间')
        tap_radius=float(cfg.get('天线支路修正上限',350)) if limit else 0
        if not 0<=tap_radius<=500:raise ValueError('天线支路修正上限需在 0 到 500 mm 之间')
        trace(rows,curves,result,lm,limit,tap_radius)
    return result
