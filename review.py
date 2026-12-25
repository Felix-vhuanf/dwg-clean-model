"""Keep the source symbol and label independently of its model representation."""
from functools import lru_cache
import re, math
import shapely as g
from shapely import Point,LineString,Polygon,STRtree
from outline import footprints

@lru_cache(maxsize=4096)
def review_layer(name):
    s=name.lower()
    if s.startswith('rv_'):return s.upper() if s.upper() in ('RV_TRAY','RV_COM','RV_DEV','RV_ST','RV_ESC','RV_EL','RV_DM','RV_MISC') else 'RV_MISC'
    if re.search('桥架|线槽|cable[ _-]?tray|tx-gx',s):return 'RV_TRAY'
    if re.search('天线|耦合|功分|公分器|功率分配|监测主机|弱电井|antenna|coupler|splitter|rru|(^|[^a-z])(oh|gf|jd|dxtx|ant|tx)(?![a-z])',s):return 'RV_DEV'
    if re.search('通信|通讯|无线|lte|射频|漏缆|馈线|feeder|弱电|天馈|光缆|分布系统|室分|(^|[^a-z])kx',s):return 'RV_COM'
    if re.search('电扶梯|扶梯|escalator|futi|^jz-ft$',s):return 'RV_ESC'
    if re.search('电梯|直梯|客梯|货梯|升降梯|elevator|lift|^jz-dt$',s):return 'RV_EL'
    if re.search('楼梯|stair|step|^jz-lt$',s):return 'RV_ST'
    if '设备' in s and not re.search('风|暖|空调|给排水|消防|水泵',s):return 'RV_MISC'
    return ''

def transport(lines,labels,extent,cfg,stat,warnings):
    groups={k:[l for l in lines[k] if extent.covers(l)] for k in ('STAIR','ESCALATOR','ELEVATOR')}
    for pt in labels:
        if not extent.covers(pt):continue
        # The lift may be drawn as a crossed rectangle on a mixed stair layer.
        near=[l for k in ('STAIR','ESCALATOR','zero') for l in lines[k]
              if 500<=l.length<=24000 and pt.distance(l)<4500]
        for rect in footprints(near,'ELEVATOR')[0]:
            if not rect.buffer(250).covers(pt):continue
            corners=list(rect.exterior.coords)
            diagonal=math.dist(corners[0],corners[2])
            if not any(l.length>1000 and rect.buffer(10).covers(l) and
                       l.distance(rect.centroid)<60 and abs(l.length-diagonal)<80 for l in near):
                continue
            groups['ELEVATOR'].append(LineString(rect.exterior))
            stat['文字定位电梯']+=1
    from flights import recognize,connect_landings
    shafts=footprints(groups['ELEVATOR'],'ELEVATOR')[0] if cfg.get('保留电梯',True) else []
    shapes={'ELEVATOR':g.union_all(shafts,grid_size=.1) if shafts else Polygon()}
    stat['ELEVATOR 轮廓']=len(shafts)
    used=list(shafts)
    cfg['flights']=[]
    for kind in ('STAIR','ESCALATOR'):
        fs=recognize(kind,groups[kind],cfg.get('center',extent.centroid.coords[0]),used) if cfg.get('保留楼梯',True) else []
        if kind=='STAIR':connect_landings(fs,cfg.get('signs',[]))
        else:
            for f in fs:
                nearby=[(p,t) for p,t in cfg.get('signs',[]) if f.area().distance(p)<250]
                if len(nearby)==1:
                    p,t=nearby[0]
                    if f.coords(p.coords[0])[0]>f.length/2:f.reverse()
                    f.direction=-1 if t=='下' else 1
        cfg['flights'].extend(fs)
        stat[kind+' 完整梯段']=len(fs)
        if not fs and groups[kind]:warnings.append(kind+' 无可靠轮廓，保留原线待审核。')
        shapes[kind]=g.union_all([f.area() for f in fs],grid_size=.1) if fs else Polygon()
    return shapes
