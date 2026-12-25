"""Planar operations in millimetres and indexed mesh generation. No I/O."""
import math
import shapely as g
from shapely import LineString,Point,Polygon,STRtree
from shapely.geometry.polygon import orient

def parts(o):
    if o.is_empty:return []
    if o.geom_type=='Polygon':return [o]
    return [p for m in getattr(o,'geoms',[]) for p in parts(m)]

def merged(polys):
    return g.union_all(polys,grid_size=.1) if polys else Polygon()

def contours(lines,tol):
    # Snap only dangling endpoints, retaining original interior vertices and diagonal orientation.
    if not lines:return [],0
    ends=[p for l in lines for p in (l.coords[0],l.coords[-1])]
    tree=STRtree([Point(p) for p in ends])
    fixed=list(ends)
    # Never pull an open lead onto a closed outline, move a junction or pick
    # an arbitrary neighbour when there are multiple equally close ends.
    proposals={}
    for i,p in enumerate(ends):
        if lines[i//2].is_closed:continue
        options=[]
        for j in tree.query(Point(p),predicate='dwithin',distance=tol):
            if j==i or lines[j//2].is_closed:continue
            if i//2==j//2 and len(lines[i//2].coords)<4:continue
            options.append((math.dist(ends[j],p),int(j)))
        options.sort()
        if options and options[0][0]>.001 and (len(options)==1 or options[1][0]-options[0][0]>.1):
            proposals[i]=options[0][1]
    for i,j in proposals.items():
        if proposals.get(j)==i:
            fixed[i]=tuple((a+b)/2 for a,b in zip(ends[i],ends[j]))
    net=[LineString([fixed[2*i],*list(l.coords)[1:-1],fixed[2*i+1]]) for i,l in enumerate(lines)]
    faces,cuts,dangles,bad=g.polygonize_full(g.get_parts(merged(net)))
    return [Polygon(o.exterior) for o in parts(faces)],sum(len(o.geoms) for o in (cuts,dangles,bad))

def mesh(pg,height,which='solid'):
    verts={}; faces=[]
    def index(x,y,z):
        key=(x,y,z)
        if key not in verts:verts[key]=len(verts)+1
        return verts[key]
    for poly in parts(pg):
        poly=orient(poly,1)
        if which in ('solid','side'):
            for ring in (poly.exterior,*poly.interiors):
                pts=list(ring.coords)
                for a,b in zip(pts,pts[1:]):
                    if a==b:continue
                    i,j,k,l=index(*a,0),index(*b,0),index(*b,height),index(*a,height)
                    faces.extend([(i,j,k),(i,k,l)])
        if which!='side':
            tris=g.constrained_delaunay_triangles(poly).geoms
            if not math.isclose(sum(t.area for t in tris),poly.area,rel_tol=1e-7,abs_tol=.01):
                raise ValueError('三角面面积校验失败')
            for t in tris:
                pts=list(orient(t,1).exterior.coords)[:3]
                if which!='bottom':faces.append(tuple(index(x,y,height) for x,y in pts))
                if which!='top':faces.append(tuple(index(x,y,0) for x,y in reversed(pts)))
    if not faces:raise ValueError('空网格')
    return list(verts),faces

