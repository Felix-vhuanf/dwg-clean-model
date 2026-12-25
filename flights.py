"""Recover one run from aligned flights, their nosings, landings and longitudinal edges."""
import math
from dataclasses import dataclass
from statistics import median
import shapely as g
from shapely import LineString,Polygon,Point,STRtree
from outline import footprints

def unit(a,b):
    length=math.dist(a,b)
    return ((b[0]-a[0])/length,(b[1]-a[1])/length)

@dataclass
class Flight:
    kind:str
    origin:tuple
    axis:tuple
    length:float
    width:float
    spans:list
    source:str
    code:str=''
    # relative levels for switchback or split flights
    z0:float=0
    z1:float=1
    direction:int=1
    turn:str=""
    def point(self,x,y=0):
        u,v=self.axis
        return (self.origin[0]+u*x-v*y,self.origin[1]+v*x+u*y)
    def coords(self,p):
        dx,dy=p[0]-self.origin[0],p[1]-self.origin[1]
        u,v=self.axis
        return dx*u+dy*v,dy*u-dx*v
    def corners(self):
        h=self.width/2
        return [self.point(0,-h),self.point(self.length,-h),self.point(self.length,h),self.point(0,h)]
    def area(self):return Polygon(self.corners())
    def reverse(self):
        self.origin=self.point(self.length)
        self.axis=tuple(-n for n in self.axis)
        self.spans=[(self.length-b,self.length-a,n) for a,b,n in reversed(self.spans)]
    def metadata(self):
        return dict(id=self.code,spans=[[round(a/self.length,7),round(b/self.length,7),n] for a,b,n in self.spans],
                    source=self.source,z0=self.z0,z1=self.z1,sign=self.direction,turn=self.turn)

def rectangle(kind,points,meta=None):
    """The first edge of an encoded loop stores its longitudinal direction."""
    poly=Polygon(points)
    if not poly.is_valid or poly.area<1e5:raise ValueError(kind+' 轮廓无效，请检查自交或尺寸')
    rect=poly.minimum_rotated_rectangle
    if poly.area/rect.area<.995:raise ValueError(kind+' 非矩形，请按实际方向拆为各梯段闭合矩形。')
    if meta and len(points)==4:
        a,b,c,d=points
    else:
        a,b,c,d=list(rect.exterior.coords)[:4]
        if math.dist(a,b)<math.dist(b,c):a,b,c,d=b,c,d,a
    length,width=math.dist(a,b),math.dist(a,d)
    if min(length,width)<300:raise ValueError('梯段小于 300 mm，请复核')
    f=Flight(kind,((a[0]+d[0])/2,(a[1]+d[1])/2),unit(a,b),length,width,[],'闭合外框')
    if meta:
        f.spans=[(a*length,b*length,int(n)) for a,b,n in meta['spans']]
        f.code=meta['id'];f.source=meta['source']
        f.z0=meta['z0'];f.z1=meta['z1'];f.direction=meta['sign'];f.turn=meta.get('turn','')
    return f

def edges_of(lines):
    return [LineString([a,b]) for l in lines for a,b in zip(l.coords,list(l.coords)[1:]) if math.dist(a,b)>=650]

def join_runs(kind,lines):
    runs=[]
    footprints(lines,kind,runs)
    # Merge only along the same tread centreline. Adjacent parallel lanes remain independent.
    runs.sort(key=lambda r:-math.dist(r[0],r[1]))
    while runs:
        a,b,w,n=runs.pop(0)
        f=Flight(kind,a,unit(a,b),math.dist(a,b),w,[],'踏步序列')
        spans=[(0,f.length,n)]
        change=True
        while change:
            change=False
            for j,(c,d,ww,m) in enumerate(runs):
                if abs(w-ww)>65:continue
                x,y=f.coords(c);u,v=f.coords(d)
                if max(abs(y),abs(v))>60 or abs(y-v)>max(5,abs(x-u)*.008):continue
                lo,hi=sorted((x,u))
                if lo>spans[-1][1]+2200 or hi<spans[0][0]-2200:continue
                if any(min(hi,q)-max(lo,p)>90 for p,q,_ in spans):continue
                spans.append((lo,hi,m));spans.sort()
                runs.pop(j);change=True;break
        # Retain clear breaks as horizontal landings. Absorb isolated drafting gaps.
        start=spans[0][0];finish=spans[-1][1]
        f.origin=f.point(start);f.length=finish-start
        joined=[]
        for lo,hi,n in spans:
            lo-=start;hi-=start
            if joined and (lo-joined[-1][1]<500 or kind=='ESCALATOR'):
                l,h,k=joined.pop()
                missed=max(0,round((lo-h)/max(150,(h-l)/k)))
                joined.append((l,hi,k+n+missed))
            else:joined.append((lo,hi,n))
        f.spans=joined
        yield f

def fit_edges(f,edges,tree):
    # Combine interrupted rails on each side, then use the outermost symmetric pair.
    sides=[[],[]];esc=f.kind=='ESCALATOR'
    margin=620 if esc else 300
    for i in tree.query(f.area().buffer(1000)):
        e=edges[i]
        (a,y),(b,z)=map(f.coords,e.coords)
        h=(y+z)/2
        if abs(y-z)>max(5,abs(a-b)*.008) or not f.width/2-100<=abs(h)<=f.width/2+margin:continue
        lo,hi=sorted((a,b))
        if hi<0 or lo>f.length:continue
        sides[int(h>0)].append((abs(h),lo,hi))
    def chains(side):
        for h,a,b in side:
            left,right=a,b
            for _ in range(len(side)):
                prev=left,right
                for v,p,q in side:
                    if abs(v-h)<12 and p<=right+100 and q>=left-100:left,right=min(left,p),max(right,q)
                if prev==(left,right):break
            if min(f.length,right)-max(0,left)>=.75*f.length:
                yield h,left,right
    A,B=[list(chains(ls)) for ls in sides]
    pairs=[(h+j,max(x,u),min(y,v)) for h,x,y in A for j,u,v in B
           if abs(h-j)<60 and min(y,v)-max(x,u)>.70*f.length]
    if not pairs:return
    w,a,b=max(pairs,key=lambda p:(round(p[0]/20),p[2]-p[1]))
    extra=4800 if esc else 1900
    left=a if -extra<=a<=0 else 0
    right=b if f.length<=b<=f.length+extra else f.length
    f.origin=f.point(left)
    f.spans=[(x-left,y-left,n) for x,y,n in f.spans]
    f.length=right-left
    f.width=max(w,f.width)
    f.source='双侧边线及踏步'

def default_spans(f):
    if f.spans:return
    pad=min(f.length*.15,1200) if f.kind=='ESCALATOR' else 0
    n=max(3,round((f.length-2*pad)/300))
    f.spans=[(pad,f.length-pad,n)]

def recognize(kind,lines,center,obstacles):
    edges=edges_of(lines);tree=STRtree(edges)
    frames=[Polygon(l) for l in lines if l.is_ring and Polygon(l).area>=1e6 and Polygon(l).area<=180e6]
    frames=[p for p in frames if p.is_valid and p.area>=p.minimum_rotated_rectangle.area*.995]
    result=[]
    for f in join_runs(kind,lines):
        seed=f.area()
        match=[p for p in frames if p.buffer(60).covers(seed) and p.area<=seed.area*4]
        fit_edges(f,edges,tree)
        if match:
            p=min(match,key=lambda s:s.area)
            loc=[f.coords(q) for q in p.exterior.coords]
            xs,ys=zip(*loc)
            if max(ys)-min(ys)<f.width*1.6 and max(xs)-min(xs)>f.length*.7:
                f.origin=f.point(min(xs),(min(ys)+max(ys))/2)
                f.length=max(xs)-min(xs);f.width=max(ys)-min(ys)
                f.spans=[(max(0,a-min(xs)),min(f.length,b-min(xs)),n) for a,b,n in f.spans]
                f.source='闭合外框及踏步'
        result.append(f)
    for p in sorted(frames,key=lambda pg:-pg.area):
        if any(p.intersects(f.area()) for f in result):continue
        f=rectangle(kind,list(p.exterior.coords)[:-1])
        if f.length>=1200 and f.width>=750:result.append(f)
    selected=[]
    for f in sorted(result,key=lambda z:-z.length):
        if math.dist(f.origin,center)>math.dist(f.point(f.length),center):f.reverse()
        default_spans(f)
        pg=f.area()
        if any(pg.intersection(q).area>pg.area*.02 for q in obstacles):continue
        obstacles.append(pg);selected.append(f)
    selected.sort(key=lambda f:(round(f.area().centroid.x),round(f.area().centroid.y)))
    for i,f in enumerate(selected,1):f.code=('FT' if kind=='ESCALATOR' else 'LT')+str(i).zfill(2)
    return selected

def connect_landings(fs,signs):
    # Where a central flight meets two opposed branches, extend its landing across their gap.
    linked=set()
    for stem in fs:
        for flip in [False,True]:
            if stem.code in linked:break
            tip=stem.point(stem.length if not flip else 0)
            arms=[]
            for f in fs:
                if f is stem or f.code in linked:continue
                if abs(sum(a*b for a,b in zip(stem.axis,f.axis)))>.01:continue
                x,y=f.coords(tip)
                if abs(abs(y)-f.width/2)>200:continue
                if abs(min(abs(x),abs(x-f.length))-stem.width/2)>300:continue
                arms.append((f,x,y))
            if len(arms)!=2:continue
            a,b=arms
            if math.dist(a[0].area().centroid.coords[0],b[0].area().centroid.coords[0])<stem.width:continue
            if flip:stem.reverse()
            stem.z1=.5
            pad=max(abs(y)+f.width/2 for f,x,y in arms)
            stem.length+=pad
            for f,x,y in arms:
                if x>f.length/2:f.reverse()
                trim=stem.width/2+min(x,f.length-x)
                f.origin=f.point(trim)
                f.length-=trim
                f.spans=[(max(0,l-trim),r-trim,n) for l,r,n in f.spans]
                f.z0=.5
                linked.add(f.code)
            linked.add(stem.code)
    for f in fs:
        if f.code in linked:continue
        close=[(p,s) for p,s in signs if f.area().distance(p)<450]
        for p,s in close:
            # An adjacent parallel return flight can share a half-landing.
            pair=None
            for b in fs:
                if f is b or b.code in linked:continue
                x,y=f.coords(b.origin)
                if abs(sum(i*j for i,j in zip(f.axis,b.axis)))<.999:continue
                if abs(f.length-b.length)>200 or f.length>6500:continue
                if abs(abs(y)-(f.width+b.width)/2)>350:continue
                if min(abs(x),abs(x-f.length))>200:continue
                pair=b;break
            if f.coords(p.coords[0])[0]>f.length/2:f.reverse()
            f.direction=-1 if s=='下' else 1
            linked.add(f.code)
            if pair:
                if sum(i*j for i,j in zip(f.axis,pair.axis))>0:pair.reverse()
                f.z1=.5;pair.z0=.5;pair.direction=f.direction
                gap=math.dist(f.point(f.length),pair.origin)-(f.width+pair.width)/2
                # A single landing spans both lanes at the turn.
                if -5<gap<=350:
                    f.turn=pair.code
                    pair.turn=f.code
                linked.add(pair.code)
            break
