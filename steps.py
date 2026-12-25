"""Generate watertight components by extruding longitudinal x/z sections across a flight."""
import math,csv
import shapely as g
from shapely import Polygon,box
from shapely.affinity import translate
from geometry import mesh
from flights import default_spans

def turn_pads(flights,walls):
    lookup={f.code:f for f in flights}
    pads=[]
    for f in flights:
        if not f.turn or f.z0!=0 or f.turn not in lookup:continue
        other=lookup[f.turn]
        x,y=f.coords(other.origin)
        if abs(x-f.length)>40:continue
        low=min(-f.width/2,y-other.width/2)
        high=max(f.width/2,y+other.width/2)
        start=f.length
        depth=min(f.width,other.width,1500)
        while depth>=600:
            p=Polygon([f.point(start,low),f.point(start+depth,low),f.point(start+depth,high),f.point(start,high)])
            if p.intersection(walls).area<.005*p.area:
                pads.append((p,f.code));break
            depth-=25
    return pads

def controls(f,cfg):
    edits=cfg.get('梯段调整',{})
    settings=edits.get(f.code,{})
    partner=edits.get(f.turn,{}) if f.turn else {}
    delta=float(settings.get('高差',partner.get('高差',f.direction*cfg.get('默认梯高差',6000))))
    if '高差' in partner and delta!=float(partner['高差']):
        raise ValueError(f.code+' 和 '+f.turn+' 的折返总高差需要一致')
    if not 1<=abs(delta)<=50000:raise ValueError(f.code+' 高差无效')
    flip=settings.get('反向',False)
    return delta,flip

def section(f,cfg):
    default_spans(f)
    dz,reverse=controls(f,cfg)
    base=cfg['板厚']+dz*f.z0
    dest=cfg['板厚']+dz*f.z1
    spans=f.spans
    count=sum(n for _,_,n in spans)
    if not 1<=count<=2000:raise ValueError(f.code+' 踏步总数异常')
    rise=(dest-base)/count
    esc=f.kind=='ESCALATOR'
    # A flat comb plate belongs at both ends even on a manually drawn belt.
    if esc:
        pad=min(450,.10*f.length)
        spans=[(max(pad,spans[0][0]),min(f.length-pad,spans[-1][1]),count)]
    top=[(0,base)]; rail=[(0,base)]
    def push(arr,x,z):
        if abs(arr[-1][0]-x)>.001 or abs(arr[-1][1]-z)>.001:arr.append((x,z))
    z=base
    if spans[0][0]<1:
        spans=[(min(25,spans[0][1]*.03),spans[0][1],spans[0][2]),*spans[1:]]
    for a,b,n in spans:
        if a<-.01 or b>f.length+.01 or b<=a or n<1 or a<top[-1][0]-.01:raise ValueError(f.code+' 梯段范围错误')
        push(top,a,z);push(rail,a,z)
        for j in range(n):
            x=a+(b-a)*j/n
            z+=rise
            push(top,x,z)
            push(top,a+(b-a)*(j+1)/n,z)
        push(rail,b,z)
    push(top,f.length,dest);push(rail,f.length,dest)
    # Descending flights need an extra riser of clearance below the nosing.
    depth=(360 if esc else 160)+max(0,-rise)
    underside=[(x,z-depth) for x,z in rail]
    return top,rail,underside,count,reverse

def solids(f,cfg,ox,oy):
    top,rail,under,count,reverse=section(f,cfg)
    esc=f.kind=='ESCALATOR'
    half=f.width/2
    skirt=min(.22*f.width,290) if esc else 0
    clear=half-skirt
    def extrude(poly,left,right):
        p=Polygon(poly)
        if not p.is_valid or p.area<1:raise ValueError(f.code+' 剖面错误')
        v,faces=mesh(p,right-left)
        pts=[]
        for x,z,q in v:
            u,w=f.point(f.length-x if reverse else x,q-left if reverse else right-q)
            pts.append((u-ox,w-oy,z))
        return pts,faces
    yield 'body',extrude(top+under[::-1],-clear,clear)
    for sign in (-1,1):
        def strip(profile,h1,h2,offset,thick):
            y=offset*sign
            outline=[(x,z+h2) for x,z in profile]+[(x,z+h1) for x,z in reversed(profile)]
            return extrude(outline,y-thick/2,y+thick/2)
        y=half-(skirt*.49 if esc else min(50,half*.15))
        if esc:
            left,right=sorted([sign*clear,sign*half])
            yield 'body',extrude([(x,z+70) for x,z in rail]+under[::-1],left,right)
            yield 'side',strip(rail,70,910,y,42)
            yield 'rail',strip(rail,910,985,y,104)
        else:
            # Posts land on the actual horizontal tread, including intermediate landings.
            # At a T landing both sides are exits to other flights.
            side_rail=rail
            if f.z1==.5 and not f.turn and len(rail)>2 and abs(rail[-1][1]-rail[-2][1])<.01:
                side_rail=rail[:-1]
            run_length=side_rail[-1][0]
            n=max(1,math.ceil(run_length/1250))
            for i in range(n+1):
                x=45+i*(run_length-90)/n
                ground=next(z for (a,z),(b,w) in zip(top,top[1:]) if a<=x<=b and b>a)
                level=next(z+(w-z)*(x-a)/(b-a) for (a,z),(b,w) in zip(rail,rail[1:]) if a<=x<=b and b>a)
                if level+920>ground:
                    yield 'rail',extrude(list(box(x-17,ground,x+17,level+935).exterior.coords)[:-1],sign*y-17,sign*y+17)
            yield 'rail',strip(side_rail,925,980,y,58)
            yield 'rail',strip(side_rail,540,570,y,30)

def components(flights,pads,cfg,ox,oy):
    groups={}
    def add(name,data):
        vs,ff=groups.setdefault(name,([],[]))
        points,triangles=data
        offset=len(vs)
        vs.extend(points);ff.extend((a+offset,b+offset,c+offset) for a,b,c in triangles)
    for f in flights:
        root='JZ-FT' if f.kind=='ESCALATOR' else 'JZ-LT'
        for part,data in solids(f,cfg,ox,oy):
            add(root+{'body':'','side':'-SIDE','rail':'-RAIL'}[part],data)
    byid={f.code:f for f in flights}
    for pg,code in pads:
        if code not in byid:continue
        fl=byid[code]
        z=cfg['板厚']+controls(fl,cfg)[0]*fl.z1
        vs,ff=mesh(translate(pg,-ox,-oy),160)
        add('JZ-LT',([(u,v,w+z-160) for u,v,w in vs],ff))
    return groups

def inventory(out,flights,cfg,ox,oy,warnings):
    with (out/'梯段清单.csv').open('w',encoding='utf-8-sig',newline='') as file:
        w=csv.writer(file)
        w.writerow(['编号','种类','模型起点X','起点Y','终点X','终点Y','外宽mm','长度mm','踏步数','中间平台数','起点标高','终点标高','来源','复核'])
        for f in flights:
            top,rail,under,count,flip=section(f,cfg)
            a,b=f.origin,f.point(f.length)
            if flip:a,b=b,a
            h=abs(top[-1][1]-top[0][1])
            notes=[]
            if h/count>220 or h/f.length>.8:notes.append('高差与梯长比例偏大，核实层高或局部台阶')
            if len(f.spans)==1 and '闭合外框'==f.source:notes.append('按长轴推测')
            if f.turn:notes.append('折返 '+f.turn)
            if notes:warnings.append(f.code+' '+'，'.join(notes))
            w.writerow([f.code,f.kind,*[round(v,2) for v in [a[0]-ox,a[1]-oy,b[0]-ox,b[1]-oy,f.width,f.length]],count,len(f.spans)-1,round(top[0][1],2),round(top[-1][1],2),f.source,'，'.join(notes)])
