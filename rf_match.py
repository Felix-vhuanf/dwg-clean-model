"""Dimensionless stroke matching. All transformations are inverted for port placement."""
import math
import numpy as np
import shapely as g
from shapely import LineString, Point, Polygon
from rf_features import Candidate,training_frame,spoke,frame,topology,style
from radio import Symbol,mid,normal,unit,vector,dot

def teach(scene,ids,kind,ports,negative=False,note=''):
    lines={i:scene.lines[i] for i in sorted(ids) if i in scene.lines}
    if not lines or len(lines)>150:raise ValueError('请选择单个器件的有效线条，每次最多 150 个图元')
    f=training_frame(lines)
    if not f:raise ValueError('没有可用的符号外框或方向')
    if not negative and kind in ('oh','gf') and len(ports)!=3:raise ValueError('请点选三个有效端口')
    if any(math.dist(a,b)<.005*f.size for i,a in enumerate(ports) for b in ports[:i]):
        raise ValueError('接线端口重合，请重新指定')
    if any(not np.isfinite(q).all() or math.dist(q,f.center)>4*f.size for q in ports):
        raise ValueError('端口在符号范围以外')
    if not negative and kind=='gf' and len(ports)==3:
        a,b,c=ports
        if abs(dot(unit(vector(b,c)),unit(vector(a,b))))>.995:raise ValueError('功分器输入和输出口不能位于同一直线')
    if kind=='kx' and len(lines)>1:
        merged=g.line_merge(g.MultiLineString(list(lines.values())))
        if merged.geom_type!='LineString' or merged.is_closed:raise ValueError('馈线示教需要选择一条连续开放路径')
    if kind=='kx' and any(l.is_closed for l in lines.values()):raise ValueError('不能用闭合线示教馈线')
    return dict(kind=kind,negative=negative,note=note,family=f.family,ratio=f.ratio,size=f.size,
        lines=[[f.local(p) for p in l.coords] for l in lines.values()],
        pens=sorted({style(scene.rows[i]) for i in lines}),topo=topology(list(lines.values()),f.size),
        ports=[f.local(p) for p in ports])

def builtin(template):
    w,h=template['box'];a=w/2;b=h/2
    lines=[[(-a,-b),(a,-b),(a,b),(-a,b),(-a,-b)],*template['lines']]
    return dict(id=template['id'],kind=template['kind'],family='rect',ratio=h/w,size=w,
        lines=[(np.array(l)/w).tolist() for l in lines],pens=[],topo=topology([LineString(l) for l in lines],w),
        ports=(np.array(template['ports'])/w).tolist(),negative=False)

def samples(coords):
    a=np.asarray(coords);b=np.roll(a,-1,axis=0)
    sizes=np.maximum(2,np.minimum(36,np.ceil(np.linalg.norm(b-a,axis=1)/.05).astype(int)))
    return np.vstack([np.linspace(p,q,n) for p,q,n in zip(a[:-1],b[:-1],sizes)])

def transforms(family):
    for x in [1,-1]:
        for y in [1,-1]:
            t=np.diag([x,y]);yield t
            if family in ('round','other'):yield t[::-1]

def pin_symbol(k,pg,axis,border,detail,pins):
    if k in ('gf','oh') and len(pins)==3:
        if k=='oh':
            axis=unit(vector(pins[0],pins[1]))
            if dot(normal(axis),vector(mid(pg),pins[2]))<0:axis=tuple(-x for x in axis)
        else:
            axis=unit(vector(pins[1],pins[2]))
            if dot(normal(axis),vector(mid(pg),pins[0]))>0:axis=tuple(-x for x in axis)
        pg=pg.minimum_rotated_rectangle
    sym=Symbol(k,pg,axis,border,detail)
    if k in ('gf','oh') and len(pins)==3:
        for j,p in enumerate(pins):
            u=axis if k=='oh' and j<2 else normal(axis)
            sign=-1 if dot(vector(mid(pg),p),u)<0 else 1
            sym.ports.append((p,tuple(x*sign for x in u),'分配口' if k=='gf' else '贯通口' if j<2 else '支路口'))
    return sym

def matches(scene,templates,skip=frozenset()):
    frames=list(scene.frames)
    if any(t['family']=='group' for t in templates):
        groups=list(scene.blocks.values())+list(scene.connected(set(scene.lines)-scene.explicit))
        for ids in groups:
            if 1<=len(ids)<=150:
                f=training_frame({i:scene.lines[i] for i in ids})
                if f and f.family=='group':frames.append(f)
    tol=scene.spec['容差比例']
    for t in templates:
        learned='rev' in t
        kind=t['kind']
        strokes=[samples(l) for l in t['lines']]
        cloud=np.vstack(strokes)
        offsets=np.cumsum([len(a) for a in strokes])[:-1]
        radius=np.linalg.norm(cloud,axis=1).max()+tol
        target=g.MultiLineString(t['lines'])
        mask=target.buffer(tol*1.35)
        g.prepare(mask)
        for f in frames:
            if f.family!=t['family'] or abs(f.ratio-t['ratio'])>max(.05,.13*t['ratio']):continue
            if kind=='kx' and (len(t['lines'])==1 and len(t['lines'][0])==2):
                # A straight segment alone has no distinguishing geometry.
                if not any('馈线' in scene.rows[i][2] or scene.rows[i][2].lower()=='kx' for i in f.ids):continue
            if f.ids&skip:continue
            if t['id'].startswith('同图/') and not any(style(scene.rows[i]) in t['pens'] for i in f.ids):continue
            near=scene.nearby(Point(f.center),radius*f.size)
            if len(near)>250 and not learned:continue
            if f.family=='round':
                f.u=spoke(f,{i:scene.lines[i] for i in near})
            matrix=f.matrix()
            pool={}
            for i in near-scene.explicit:
                l=scene.lines[i]
                if l.length>max(6,target.length*1.5)*f.size:continue
                xy=(np.asarray(l.coords)-f.center)@matrix.T/(f.size*f.size)
                if np.linalg.norm(xy,axis=1).max()>radius+.05:continue
                pool[i]=xy
            if not pool or not f.ids&pool.keys():continue
            if not learned and sum(len(v)-1 for v in pool.values())<max(3,len(strokes)-2):continue
            # Align the candidate to the teaching frame. Filter clutter by whole source
            # entity before measuring templated coverage; never capture a crossing feeder.
            best=None
            # Fast rejection by a small set of required strokes before precise coverage.
            xy=np.vstack(list(pool.values()))
            if len(strokes)>1 and len(xy)<4:continue
            for transform in transforms(f.family):
                local={i:LineString(q@transform) for i,q in pool.items()}
                aligned={i:l for i,l in local.items() if mask.covers(l)}
                if not aligned:continue
                net=g.MultiLineString(list(aligned.values()))
                distances=g.distance(g.points(cloud),net)
                covered=np.maximum(0,1-np.maximum(0,distances-.009)/(tol*1.5))
                per=[float(np.mean(x)) for x in np.split(covered,offsets)]
                similarity=.48*float(covered.mean())+.52*float(np.mean(per))
                if similarity<scene.spec['相似度']:continue
                if not learned and sum(x>.73 for x in per[1:])<len(per)-2:continue
                if best is None or similarity>best[0]:best=similarity,aligned,transform
            if best is None:continue
            similarity,aligned,transform=best
            ids=set(aligned)
            topo=topology(list(aligned.values()),1.)
            agreement=1-sum(abs(x-y) for x,y in zip(topo,t['topo']))/max(4,sum(topo)+sum(t['topo']))
            mx=transform@f.matrix()
            pins=[tuple(map(float,p@mx+f.center)) for p in map(np.array,t['ports'])]
            pg=f.loop if f.family=='round' else f.loop.minimum_rotated_rectangle
            sym=pin_symbol(kind,pg,unit(mx[0]),f.ids&ids,ids-f.ids,pins)
            c=Candidate(sym,t['id'],similarity,similarity if len(strokes)>1 or sum(topo)>1 else 0,
                        agreement,learned,t['negative'],bool(set(t['pens'])&{style(scene.rows[i]) for i in ids}))
            c.ports=pins
            if kind=='kx':
                wire=g.line_merge(g.MultiLineString([scene.lines[i] for i in ids]))
                if wire.geom_type!='LineString' or wire.is_closed:continue
                c.wire=wire
            if similarity<.93:c.flags.append('局部接头或内线缺失')
            if learned and len(strokes)==1 and sum(topo)<=1:c.flags.append('单一轮廓')
            if c.template.startswith('同图/') and not c.same_pen:c.flags.append('笔型不符')
            yield c

def semantic(scene):
    """Hatched antennas and contextual device outlines. Do not promote a bare circle."""
    for f in scene.frames:
        if f.family not in ('round','rect'):continue
        pt=Point(f.center)
        textids=scene.text.query(pt,predicate='dwithin',distance=3.2*f.size)
        names,layers,attrs=scene.context(f.ids)
        kinds=set(attrs)
        for v in names.split():
            from layers import device
            if device(v):kinds.add(device(v))
        for ix in textids:
            k,label,idx,l,ht=scene.labels[ix]
            if l.distance(pt)<=max(f.size*1.8,ht*2.5):kinds.add(k)
        hatched=False
        if f.family=='round':
            for j in scene.hatch.query(pt,predicate='intersects'):
                h=scene.hatches[j]
                if h.centroid.distance(pt)<.1*f.size and .73<h.area/(f.size*f.size)<1.25:hatched=True
            if not hatched:
                near=scene.nearby(pt,.51*f.size)-f.ids
                dirs=[]
                for i in near:
                    l=scene.lines[i]
                    if len(l.coords)==2 and .25*f.size<=l.length<=1.05*f.size and f.loop.buffer(.03*f.size).covers(l):
                        dirs.append(unit(vector(*l.coords)))
                hatched=any(sum(abs(dot(d,u))>.995 for u in dirs)>=3 for d in dirs)
            if hatched and ('tx' in kinds or len(scene.nearby(f.loop,.03*f.size)-f.ids)):
                yield Candidate(Symbol('tx',f.loop,f.u,f.ids,set()),'圆形配填充',1.,.89,.74)
        for kind in kinds:
            if kind not in ('rru','jd','dxtx','tx','oh','gf'):continue
            if kind=='tx' and (hatched or f.family!='round'):continue
            if kind!='tx' and f.family!='rect':continue
            c=Candidate(Symbol(kind,f.loop,f.u,f.ids,set()),'编号与外框',1.,0.,.4)
            if kind in ('gf','oh','tx'):c.flags.append('缺少独立内部特征')
            yield c
