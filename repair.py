"""Explicit opt-in correction of fragmented dm on a copy of an existing platform review."""
from run import Path,sys,cad,shutil,datetime
from approved import read_approved
from outline import platform,area_parts
import shapely as g

def rebuild(a,pads):
    old=a['dm']
    slab=platform(a['WALL'],a['COLUMN'])
    if slab.is_empty or old.area>slab.area*.85 or len(area_parts(old))<2:
        raise ValueError('未找到有双侧长墙支撑的残缺站台，请手动核对 dm。')
    voids=[g.Polygon(h) for p in area_parts(old) for h in p.interiors]
    stairs=g.union_all([a['STAIR'],a['ESCALATOR'],*[p for p,k in pads]])
    mask=g.union_all([stairs.buffer(.25,join_style=2),a['ELEVATOR'],*voids],grid_size=.1)
    floor=g.difference(g.union(old,slab,grid_size=.1),mask,grid_size=.1)
    if not floor.is_valid or floor.intersection(stairs).area>1:raise ValueError('洞口校验失败')
    return floor

def repair(src,root):
    out=root.resolve()/('站台补面_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    tmp=out/'work'
    tmp.mkdir(parents=True)
    shutil.copyfile(src,tmp/'input.dwg')
    cad(tmp,'read')
    raw=tmp/'raw.tsv'
    before=read_approved(raw)
    a,fs,pads,c,d,_,_=before
    floor=rebuild(a,pads)
    with (tmp/'clean.dat').open('w',encoding='ascii') as f:
        for p in area_parts(floor):
            for ring in [p.exterior,*p.interiors]:
                print('dm 1',*(v for pt in ring.coords[:-1] for v in pt),file=f)
    shutil.copyfile(tmp/'input.dwg',tmp/'source.dwg')
    cad(tmp,'floor')
    check=tmp/'check'
    check.mkdir()
    shutil.copyfile(tmp/'clean.dwg',check/'input.dwg')
    cad(check,'read')
    b,fs2,pads2,c2,d2,_,_=read_approved(check/'raw.tsv')
    if (floor.symmetric_difference(b['dm']).area>1 or d!=d2 or c!=c2 or
        any(not a[k].equals(b[k]) for k in a if k!='dm') or pads!=pads2 or len(fs)!=len(fs2)):
        raise ValueError('回读校验失败，已保留检查目录')
    path=out/'站台补面_待审核.dwg'
    (tmp/'clean.dwg').rename(path)
    shutil.rmtree(tmp)
    print(path,round(a['dm'].area/1e6,2),round(floor.area/1e6,2),flush=True)
    return path

if __name__=='__main__':
    if len(sys.argv)>1:src=Path(sys.argv[1])
    else:
        from tkinter import filedialog
        file=filedialog.askopenfilename(title='选择已有站台审核图，仅补地面并另存',filetypes=[('DWG','*.dwg')])
        if not file:sys.exit()
        src=Path(file)
    repair(src,src.parent)
