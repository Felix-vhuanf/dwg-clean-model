"""Wall-supported floor plates and independent landing / tread footprints (millimetres)."""
import math
import shapely as g
from shapely import Polygon,STRtree

from geometry import parts as area_parts

def plate(walls,cap):
    # Close local breaks only. The empty space between remote entrances is never triangulated.
    candidates=[]
    for r in sorted({min(cap,i) for i in (100,250,500,750,1000,1250,1500,2000,2500,3000)}):
        net=walls.buffer(r,join_style=2,mitre_limit=1.5).buffer(-r,join_style=2,mitre_limit=1.5)
        solids=[]
        for p in area_parts(net):
            outer=Polygon(p.exterior)
            # Drop narrow fragments without an interior, for example isolated details.
            if outer.area>=1e6 and not outer.buffer(-400).is_empty:
                solids.append(outer)
        if not solids:continue
        geom=g.union_all(solids,grid_size=.1)
        cover=walls.intersection(geom.buffer(120)).area/max(1,walls.area)
        candidates.append((r,geom,cover))
        if r>1500 and len(candidates)>=2:
            # Only widen the local gap search for a thin remnant, never a healthy plate.
            before=next((x[1] for x in candidates if x[0]==1500),None)
            if before is not None and before.area/max(before.length,1)>=1000:
                candidates=[x for x in candidates if x[0]<=1500]
                break
        if len(candidates)>=2:
            prev,now=candidates[-2:]
            if prev[2]>=.90 and prev[1].area/max(1,prev[1].length)>1000 and prev[1].area>1.35*walls.area and abs(now[1].area-prev[1].area)<prev[1].area*.025:
                break
    if not candidates:return Polygon(),0,0
    # Stop at the first stable plate with enough locally supported walls.
    r,geom,cover=candidates[-1]
    if len(candidates)>1 and candidates[-2][2]>=.90 and abs(geom.area-candidates[-2][1].area)<geom.area*.025:
        r,geom,cover=candidates[-2]
    return geom.simplify(2),r,cover

def platform(walls,cols):
    """Use paired outer wall runs in the local station axis. Never span unsupported bays."""
    from shapely.affinity import rotate
    if walls.is_empty:return Polygon()
    rect=list(walls.minimum_rotated_rectangle.exterior.coords)
    a,b=max(zip(rect,rect[1:]),key=lambda ab: math.dist(*ab))
    angle=math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))
    origin=walls.centroid
    local=rotate(walls,-angle,origin=origin)
    x,y,X,Y=local.bounds
    L=X-x
    width=Y-y
    if L<60000 or L<5*width or not 9000<=width<=45000:return Polygon()
    mid=(y+Y)/2
    cores=rotate(cols,-angle,origin=origin)
    if sum(abs(c.centroid.y-mid)<width*.28 for c in area_parts(cores))<3:return Polygon()
    sides=[[],[]]
    for poly in area_parts(local):
        l,h,r,t=poly.bounds
        if r-l<6000 or t-h>width*.2:continue
        if h>mid+.28*width:sides[1].append((l,r,t))
        elif t<mid-.28*width:sides[0].append((l,r,h))
    spans=[]
    for l,r,low in sides[0]:
        for u,v,high in sides[1]:
            lo=max(l,u);hi=min(r,v)
            if hi-lo>=6000:spans.append((lo,hi,low,high))
    if not spans or max(b-a for a,b,_,_ in spans)<.65*L:return Polygon()
    spans.sort()
    if spans[0][0]>x+500 or spans[-1][1]<X-500:return Polygon()
    boxes=[]
    for i,(lo,hi,low,high) in enumerate(spans):
        if i:
            left=spans[i-1][1]
            if lo-left>500:return Polygon()
            lo=min(lo,left)
        boxes.append(g.box(lo,low,hi,high))
    slab=g.union_all(boxes,grid_size=.1)
    if slab.geom_type!='Polygon':return Polygon()
    return g.set_precision(rotate(slab,angle,origin=origin),.1)

def ground(dm,walls,cols,cfg,warnings,review=None):
    from geometry import contours
    cap=max(100,min(3000,float(cfg.get('地面局部闭合上限',3000))))
    rings,open_count=contours(dm,cfg['地面拼接容差'])
    if open_count:warnings.append('dm 有 %d 条未闭合或多余线，原线保留在 RV_DM。'%open_count)
    result=Polygon()
    for poly in sorted(rings,key=lambda p:-p.area):result=g.symmetric_difference(result,poly,grid_size=.1)
    # Detect old convex fallback plates even when they have been saved on dm.
    auto=None
    if not result.is_empty:
        if cfg.get('采用已确认dm',False) and not open_count:
            return result,'已确认 dm'
        remote=result.boundary.difference(walls.buffer(2000)).length
        suspect=remote>max(9000,result.boundary.length*.12)
        if suspect:auto=plate(walls,cap)
        oversized=suspect and (auto[0].is_empty or result.difference(auto[0]).area>result.area*.22)
        if not oversized and not open_count:
            if not result.envelope.buffer(500).covers(walls):warnings.append('dm 未覆盖全部墙，请核对外圈。')
            return result,'原图 dm'
        if oversized:warnings.append('dm 存在远离墙体的大跨度边线，已隔离到 RV_DM。')
    if dm and review is not None:
        review.extend(('RV_DM',l,'dm','原地面待核') for l in dm)
    slab=platform(walls,cols) if cfg.get('站台分段补面',True) else Polygon()
    if not slab.is_empty and not dm:
        warnings.append('地面按站台两侧墙分段推算，请核对轨行区边界和端部。')
        return slab,'站台双侧长墙分段补面'
    geom,r,coverage=auto or plate(walls,cap)
    if not dm and cfg.get('站厅补面',True) and not geom.is_empty:
        hall=hall_floor(walls,cols,geom)
        if not hall.is_empty:
            warnings.append('地面按站厅墙线与柱列补面，请核对出入口、挑空及端部。')
            return hall,'站厅分区补面'
    if not geom.is_empty and not result.is_empty:
        for p in area_parts(result):
            for hole in p.interiors:
                if geom.covers(Polygon(hole)):geom=geom.difference(Polygon(hole))
    if r>1500:
        warnings.append('墙体开口较宽，扩大了局部闭合范围，请重点核对出入口。')
    thin=geom.area/max(geom.length,1)<1000 and walls.envelope.length>80000
    if geom.is_empty or coverage<.82 or geom.area<1.3*walls.area or thin:
        warnings.append('墙网不足以确定地面，已停止自动出模。请在 dm 补画外圈和洞口。')
        return Polygon(),'待补画 dm'
    warnings.append('地面按墙网推算，未使用整体凸包。请核对出入口、挑空和孔洞。')
    return geom,'沿墙估算，局部闭合 %d mm'%r

def footprints(lines,kind,runs=None):
    """Prefer explicit closed rectangles. Infer stair flights only from periodic parallel treads."""
    from geometry import contours
    lift=kind=='ELEVATOR'
    shells=[];segments=[]
    for l in lines:
        if l.is_ring:
            pg=Polygon(l)
            if pg.area>5e5:shells.append(pg)
        elif len(l.coords)==2 and 600<=l.length<=(8000 if lift else 6000):
            segments.append(l)
    if lift and segments:
        # Exterior shaft walls can be split into separate lines, sometimes with crossed diagonals.
        net=g.union_all(segments,grid_size=1)
        faces=g.polygonize(g.get_parts(net))
        shells.extend(area_parts(g.union_all(list(faces.geoms))))
        if not shells:shells.extend(contours(segments,5)[0])
    accepted=[]
    def take(pg):
        if not pg.is_valid or pg.is_empty or pg.area<1e6:return False
        rect=pg.minimum_rotated_rectangle
        if rect.area==0 or pg.area/rect.area<.965:return False
        a,b,c=list(rect.exterior.coords)[:3]
        lo,hi=sorted((math.dist(a,b),math.dist(b,c)))
        if not (750<=lo<=8000 and hi<=(7000 if lift else 45000)):return False
        if lift and (lo<1100 or hi>lo*2.6):return False
        if any(rect.intersection(other).area>1 for other in accepted):return False
        accepted.append(rect)
        return True
    for pg in sorted(shells,key=lambda p:-p.area):take(pg)
    if lift:return accepted,0
    n=len(accepted)
    # Sort by the projection of each tread centre onto the flight direction.
    segments=list({g.normalize(l).wkb:l for l in segments}.values())
    centres=[l.centroid for l in segments]
    tree=STRtree(centres); pool=set(range(len(segments)))
    for i,l in enumerate(segments):
        if i not in pool:continue
        a,b=l.coords
        ux,uy=(b[0]-a[0])/l.length,(b[1]-a[1])/l.length
        def pos(t,h):return (a[0]+ux*t-uy*h,a[1]+uy*t+ux*h)
        group=[]
        for j in tree.query(centres[i],predicate='dwithin',distance=42000):
            if j not in pool:continue
            m=segments[j]
            if abs(l.length-m.length)>max(30,.04*l.length):continue
            c,d=m.coords
            if abs((d[0]-c[0])*uy-(d[1]-c[1])*ux)>.012*m.length:continue
            dx,dy=centres[j].x-a[0],centres[j].y-a[1]
            if abs(dx*ux+dy*uy-l.length/2)>45:continue
            group.append((dy*ux-dx*uy,int(j)))
        group.sort()
        pool.difference_update(j for _,j in group)
        if len(group)<4:continue
        levels=[]
        for h,j in group:
            if not levels or h-levels[-1]>40:levels.append(h)
        # Only a regular sequence, never a hull around all neighbouring symbols.
        start=0
        while start+3<len(levels):
            pitch=levels[start+1]-levels[start]
            if not 150<=pitch<=450:start+=1;continue
            end=start+1
            while end+1<len(levels) and abs(levels[end+1]-levels[end]-pitch)<max(22,.1*pitch):end+=1
            if end-start>=3:
                low,high=levels[start]-pitch/2,levels[end]+pitch/2
                if high-low>=900:
                    pg=Polygon([pos(0,low),pos(l.length,low),pos(l.length,high),pos(0,high)])
                    if runs is not None and pg.area>1e6:
                        runs.append((pos(l.length/2,low),pos(l.length/2,high),l.length,end-start+1))
                    take(pg)
                start=end+1
            else:start+=1
    return accepted,len(accepted)-n


def hall_floor(walls,cols,base):
    # Require a large gap with columns inside, plus wall support on its perimeter.
    if base.area<500e6 or len([p for p in area_parts(base) if p.area>100e6])<2:return Polygon()
    covered=base.buffer(100)
    missing=[p.centroid for p in area_parts(cols) if not covered.covers(p.centroid)]
    if len(missing)<6:return Polygon()
    net=walls.buffer(4000,join_style=2,mitre_limit=1.5).buffer(-4000,join_style=2,mitre_limit=1.5)
    for p in area_parts(net):
        slab=Polygon(p.exterior)
        if slab.area<base.area*1.15 or slab.area>base.area*2.4:continue
        if base.difference(slab).area>.02*base.area:continue
        if slab.boundary.difference(walls.buffer(600)).length>.1*slab.length:continue
        extra=max(area_parts(slab.difference(base)),key=lambda poly:poly.area)
        supports=[pt for pt in missing if extra.covers(pt)]
        if extra.area<200e6 or len(supports)<6:continue
        # Reject a tight column cluster from an unrelated detail.
        x,y,X,Y=g.total_bounds(supports)
        if max(X-x,Y-y)<4000:continue
        if extra.boundary.difference(walls.buffer(1100)).length>.25*extra.length:continue
        slab=g.set_precision(slab.simplify(2),.1)
        # Trim small exterior wedges caused by mitres where oblique walls meet.
        wedges=[q for q in area_parts(slab.difference(walls)) if q.area<2e6
                and q.boundary.intersection(slab.boundary).length>300 and q.area/q.length<160]
        if wedges:
            trimmed=g.difference(slab,g.union_all(wedges),grid_size=.1)
            if trimmed.geom_type=='Polygon':slab=trimmed.simplify(1)
        return slab
    return Polygon()
