"""Local coordinates, line ownership, block ancestry, spatial indices and topology."""
import math,re
from collections import Counter,defaultdict
from dataclasses import dataclass, field
import numpy as np
import shapely as g
from shapely import Point, LineString, Polygon, STRtree
from rf_symbols import mid, normal, unit, vector, dot, TRAY
from layers import layer as category

@dataclass
class Frame:
    center:tuple
    u:tuple
    size:float
    ratio:float
    loop:object
    ids:set
    family:str
    def local(self,p):
        d=vector(self.center,p)
        return [dot(d,self.u)/self.size,dot(d,normal(self.u))/self.size]
    def matrix(self):
        return np.array([self.u,normal(self.u)])*self.size

def frame(pg,ids,free=False):
    if pg.is_empty or not pg.is_valid or pg.area<=.01:return
    rect=pg.minimum_rotated_rectangle
    a,b,c=list(rect.exterior.coords)[:3]
    u,v=vector(a,b),vector(b,c)
    if math.hypot(*u)<math.hypot(*v):u,v=v,u
    w,h=math.hypot(*u),math.hypot(*v)
    if h<=.1:return
    center=mid(rect);family='group' if free else 'rect'
    if not free and pg.area/rect.area<.96:
        radii=[math.dist(q,center) for q in pg.exterior.coords]
        if len(radii)>=8 and max(radii)<1.15*min(radii) and h/w>.85:family='round'
        else:family='other'
    if family=='round':
        center=mid(pg)
        w=2*float(np.mean([math.dist(q,center) for q in list(pg.exterior.coords)[:-1]]))
        h=w
    return Frame(center,unit(u),w,h/w,pg,set(ids),family)

def topology(lines,size):
    # Split T junctions, crossings and coincident strokes once. Separate a crossing
    # in the descriptor from a verified electrical junction in the feeder graph.
    net=g.unary_union(lines,grid_size=max(size*.007,.001))
    ends=Counter()
    for l in g.get_parts(net):
        if l.geom_type=='LineString':
            ends.update([l.coords[0],l.coords[-1]])
    return [sum(t==1 for t in ends.values()),sum(t==3 for t in ends.values()),
            sum(t>=4 for t in ends.values()),len(g.get_parts(g.polygonize(g.get_parts(net))))]

def style(row):
    return '/'.join(row[6:9])

def handle(row):
    return row[9] if len(row)>9 else ''

def points(row):
    pts=np.fromstring(row[4],sep=' ').reshape(-1,2)
    if row[3]=='1' and not np.array_equal(pts[0],pts[-1]):pts=np.vstack((pts,pts[0]))
    return pts

def rings(lines):
    byshape=defaultdict(set);edges=defaultdict(set);pieces=[]
    for i,l in lines.items():
        if l.is_ring:
            byshape[g.normalize(l).wkb].add(i)
        else:
            for a,b in zip(l.coords,list(l.coords)[1:]):
                if a==b:continue
                key=tuple(sorted((a,b)))
                if key not in edges:pieces.append(LineString(key))
                edges[key].add(i)
    for ids in byshape.values():
        yield Polygon(lines[min(ids)]),ids
    if pieces:
        for pg in g.get_parts(g.polygonize(pieces)):
            coords=list(pg.exterior.coords)
            ids=set()
            for a,b in zip(coords,coords[1:]):ids.update(edges[tuple(sorted((a,b)))])
            if ids:yield Polygon(coords),ids

def repaired_frames(lines,known):
    """Try a second endpoint graph only on edges not belonging to closed frames.
    This graph proposes anchors only. All scores use unmodified input strokes."""
    remaining={i:l for i,l in lines.items() if i not in known and len(l.coords)<=180 and not l.is_closed}
    if not remaining:return
    ids=list(remaining)
    pts=np.array([q for l in remaining.values() for q in (l.coords[0],l.coords[-1])])
    if not len(pts):return
    tips=g.points(pts)
    nearby=STRtree(tips)
    eps=np.repeat([min(12,max(.15,l.length*.025)) for l in remaining.values()],2)
    unique,counts=np.unique(pts,axis=0,return_counts=True)
    fixed={tuple(p) for p,n in zip(unique,counts) if n>1}
    moved=set()
    for k,(x,y) in enumerate(pts):
        if (x,y) in fixed:continue
        opts=sorted((math.dist(pts[j],pts[k]),int(j)) for j in nearby.query(tips[k],predicate='dwithin',distance=eps[k])
                    if j!=k and (j//2!=k//2 or len(remaining[ids[k//2]].coords)>3))
        if not opts or (len(opts)>1 and opts[1][0]<1.5*opts[0][0] and not np.array_equal(pts[opts[0][1]],pts[opts[1][1]])):continue
        pts[k]=pts[opts[0][1]];moved.add(ids[k//2])
    if not moved:return
    for j,i in enumerate(ids):
        if i in moved:
            a=np.array(remaining[i].coords);a[0]=pts[2*j];a[-1]=pts[2*j+1]
            remaining[i]=LineString(a)
    for pg,members in rings(remaining):
        if members&moved and pg.area>10:
            f=frame(pg,members)
            if f:yield f

def spoke(f,lines):
    axes=[]
    for i,l in lines.items():
        if i in f.ids or len(l.coords)>12:continue
        a,b=l.coords[0],l.coords[-1]
        if max(math.dist(f.center,p) for p in (a,b))>.57*f.size:continue
        if math.dist(a,b)>.15*f.size:axes.append((math.dist(a,b),unit(vector(a,b))))
    return max(axes)[1] if axes else f.u

def training_frame(lines):
    shapes=list(rings(lines))
    if shapes:
        pg,ids=max(shapes,key=lambda pair:pair[0].area)
        f=frame(pg,ids)
        if f:
            if f.family=='round':f.u=spoke(f,lines)
            return f
    hull=g.MultiLineString(list(lines.values())).minimum_rotated_rectangle
    if hull.geom_type=='Polygon':return frame(hull,lines,True)
    l=max(lines.values(),key=lambda x:x.length)
    return frame(l.buffer(l.length*.02,cap_style='flat').minimum_rotated_rectangle,lines,True)

@dataclass
class Candidate:
    sym:object
    template:str
    similarity:float=1.
    structure:float=1.
    connectivity:float=1.
    learned:bool=False
    negative:bool=False
    same_pen:bool=False
    flags:list=field(default_factory=list)
    why:dict=field(default_factory=dict)
    score:int=0
    state:str=''
    wire:object=None
    ports:list=field(default_factory=list)
    @property
    def ids(self):return self.sym.border|self.sym.detail

class Scene:
    def __init__(self,rows,cfg,spec,window=None,cache=None):
        self.spec=spec;self.rows=rows;cache=cache or {}
        self.patterns={k:re.compile('(?:'+'|'.join(v)+')',re.I) for k,v in spec['类别'].items()}
        self.exclude=re.compile(spec['排除'],re.I)
        self.names={'0':''};self.blocks=defaultdict(set);self.attrs=defaultdict(set)
        self.labels=[];self.hatches=[];self.lines={};self.trays=[];self.explicit=set()
        self.legend=[]; self.paths={};self.off=set()
        blocked=set()
        for i,r in enumerate(rows):
            if r[0] not in ('B','C','T','H'):continue
            parent,layer=r[1:3]
            skip=parent in blocked or layer.lower() in cfg.get('图层映射',{}) or layer.lower().startswith(('rv_match','rv_score'))
            if r[0]=='B':
                if skip or r[4].lower() in cfg.get('块名映射',{}):blocked.add(r[3])
                self.names[r[3]]=self.names.get(parent,'')+' '+r[4]+' '+layer
                self.paths[r[3]]=parent
                continue
            if skip:continue
            if r[0]=='T':
                text=r[7].strip()
                if re.fullmatch(r'图\s*例|图纸说明|legend|索引表',text,re.I):self.legend.append(Point(*map(float,r[3:5])))
                for k,pat in self.patterns.items():
                    if pat.fullmatch(text):
                        pt=tuple(map(float,r[3:5]));ht=float(r[5]);a=float(r[6])
                        d=ht*len(text)*.65
                        end=(pt[0]+d*math.cos(a),pt[1]+d*math.sin(a))
                        self.labels.append((k,text,i,LineString([pt,end]),ht))
                        if parent!='0':self.attrs[parent].add(k)
                continue
            if r[0]=='H':
                x,y,X,Y=map(float,r[3:7]);self.hatches.append(g.box(x,y,X,Y));continue
            line=cache.get(i)
            if line is None:
                pts=points(r)
                if len(pts)>1000:continue
                line=g.set_precision(LineString(pts),.1)
                if line.is_empty or line.length<.5 or (window is not None and not window.covers(line)):continue
            if TRAY.search(layer):self.trays.append(line);continue
            if layer.lower().startswith('rv_') and not cfg.get('_scan'):continue
            # Architectural ownership is established before spatial association.
            # An adjacent telecom label may never reclassify an existing wall or slab.
            if category(layer) in ('WALL','profile','dm','COLUMN','STAIR','ESCALATOR','ELEVATOR'):continue
            if layer.lower() == 'kx' and not cfg.get('_scan'):
                # A formal circuit can support a contact but cannot become a symbol stroke.
                self.explicit.add(i)
            elif r[5:6] and r[5] and layer.lower() in (*self.patterns,'stair','escalator','lt_landing'):
                self.explicit.add(i)
            self.lines[i]=line
            if parent!='0':self.blocks[parent].add(i)
        self.index=list(self.lines)
        self.tree=STRtree(list(self.lines.values()))
        self.text=STRtree([l[3] for l in self.labels]);self.tray=STRtree(self.trays)
        self.hatch=STRtree(self.hatches);self.legend_tree=STRtree(self.legend)
        self.frames=[]
        source={i:l for i,l in self.lines.items() if i not in self.explicit and l.length<=60000 and len(l.coords)<=260}
        for p,ids in rings(source):
            if not 10<p.area<1e8:continue
            f=frame(p,ids)
            if f and f.ratio>.04:self.frames.append(f)
        self.source=source

    def nearby(self,geom,d):
        return {self.index[j] for j in self.tree.query(geom,predicate='dwithin',distance=d)}
    def connected(self,ids):
        # Used for open, exploded symbols. Never join two strokes at a midspan crossing.
        ends=defaultdict(set)
        for i in ids:
            l=self.lines[i]
            for p in (l.coords[0],l.coords[-1]):ends[p].add(i)
        unseen=set(ids)
        while unseen:
            i=unseen.pop();pool={i};stack=[i]
            while stack:
                l=self.lines[stack.pop()]
                for p in (l.coords[0],l.coords[-1]):
                    add=ends[p]&unseen;unseen-=add;pool|=add;stack.extend(add)
            yield pool
    def context(self,ids):
        parents={self.rows[i][1] for i in ids};attrs=set()
        for parent in parents:
            while parent!='0' and parent in self.paths:
                attrs.update(self.attrs[parent]);parent=self.paths[parent]
        return (' '.join(sorted({self.names.get(k,'') for k in parents})),
                ' '.join(sorted({self.rows[i][2] for i in ids})),attrs)
