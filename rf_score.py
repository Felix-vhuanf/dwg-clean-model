"""Explainable ranking, drawing-only prototypes, conflict vetoes and review disposition."""
import math,re,json,csv
from collections import Counter,defaultdict
from pathlib import Path
from shapely import Point
from radio import RF,mid
from layers import device
from rf_features import style,handle
from rf_topology import network

def score(scene,cs):
    network(scene,cs)
    cfg=scene.spec;weights=cfg['权重']
    groups=defaultdict(list);associated=defaultdict(list)
    def evidence(c,name,ratio=1.):c.why[name]=round(weights[name]*ratio,2)
    for c in cs:
        s=c.sym
        name,layer,attrs=scene.context(c.ids)
        c.pen=Counter(style(scene.rows[i]) for i in sorted(c.ids)).most_common(1)[0][0]
        c.size=math.sqrt(s.loop.area)
        c.family=(s.kind,c.template,c.pen)
        if not c.negative:groups[c.family].append(c)
        p=s.loop.centroid
        evidence(c,'轮廓',c.similarity);evidence(c,'内部结构',c.structure);evidence(c,'拓扑',c.connectivity)
        if c.learned:evidence(c,'人工模板')
        if c.template.startswith('同图/'):evidence(c,'同图种子')
        if c.same_pen:evidence(c,'样本笔型')
        if c.hits:evidence(c,'端点相接')
        if c.peer:evidence(c,'相邻器件')
        if len(scene.tray.query(p,predicate='dwithin',distance=2.4*c.size)):evidence(c,'桥架附近')
        if RF.search(layer):evidence(c,'无线图层')
        kinds={device(n) for n in name.split()}|attrs
        kinds.discard('')
        if s.kind in kinds:evidence(c,'块名或属性')
        if kinds-{s.kind,'kx'}:c.flags.append('块名或属性与类别冲突')
        match=scene.exclude.search(layer+' '+name)
        if match:c.flags.append('专业排除 '+match[0])
        if re.search('图例|legend|索引|说明',name,re.I) or len(scene.legend_tree.query(p,predicate='dwithin',distance=5*c.size)):
            c.flags.append('位于图例或说明区')
        candidates=[]
        for j in scene.text.query(p,predicate='dwithin',distance=max(3.1*c.size,1300)):
            k,txt,i,l,h=scene.labels[j]
            if k!=s.kind:continue
            d=l.distance(p)
            if d<=max(c.size*2.5,min(4*h,c.size*4)):candidates.append((d,i,txt))
        for row,point in c.leaders:
            for j in scene.text.query(point,predicate='dwithin',distance=c.size):
                k,txt,i,l,h=scene.labels[j]
                if k==s.kind:candidates.append((0,i,txt));evidence(c,'引线')
        if s.label_id>=0:candidates.append((0,s.label_id,s.label))
        if candidates:
            dist,s.label_id,s.label=min(candidates)
            if not c.negative:associated[s.kind,s.label_id].append((dist,c))
            if re.match(r'GF[3-9]',s.label,re.I) and s.kind=='gf':c.flags.append('编号与二功分端口冲突')
        if re.search('图例|legend',layer,re.I) and not (s.label and len(c.hits)>=2):
            c.flags.append('图例层缺少现场接线或编号')
        if s.kind in ('oh','gf') and len(s.ports)!=3:c.flags.append('端口不足')
        if s.kind=='kx':c.flags.append('馈线须人工确认')
        if c.negative:c.flags.append('人工负例')
    for competing in associated.values():
        distance,winner=min(competing,key=lambda pair:(pair[1].template=='编号与外框',pair[0]))
        for d,c in competing:
            if c is winner or c.ids&winner.ids:evidence(c,'编号')
            else:
                c.sym.label='';c.sym.label_id=-1
                c.flags.append('编号由其他候选占用')
    for members in groups.values():
        # Temporary seeds never leave this invocation. Same pen, scale, junctions
        # and pin count are compared after independent strong evidence is collected.
        seeds=[c for c in members if not c.flags and sum(c.why.values())>=cfg['高分']
               and ('编号' in c.why or '块名或属性' in c.why or ('无线图层' in c.why and c.hits))]
        for c in members:
            def similar(o):
                return (o is not c and .65<o.size/c.size<1.55 and not c.ids&o.ids
                    and len(c.sym.ports)==len(o.sym.ports)
                    and sum(abs(a-b) for a,b in zip(c.topo,o.topo))<=3)
            if any(map(similar,members)):evidence(c,'同图重复')
            if any(map(similar,seeds)):evidence(c,'同图种子')
    for c in cs:
        s=c.sym
        c.score=min(100,round(sum(c.why.values())))
        if c.template=='圆形配填充' and not ('编号' in c.why or '块名或属性' in c.why or
                ('同图种子' in c.why and c.hits and '无线图层' in c.why)):c.flags.append('填充圆缺少通信佐证')
        if c.template=='编号与外框' and s.kind in ('jd','rru') and '块名或属性' not in c.why:
            c.flags.append('井室或信源需区分房间与设备')
        if c.template=='编号与外框' and not ('编号' in c.why and ('块名或属性' in c.why or c.hits)):
            c.flags.append('外框缺少独立佐证')
        if not any(k in c.why for k in ('编号','块名或属性','无线图层','端点相接','同图种子','人工模板')):
            c.flags.append('无通信上下文')
    byid=defaultdict(list)
    for c in cs:
        for i in c.ids:byid[i].append(c)
    for c in cs:
        if c.negative:continue
        for i in c.ids:
            for other in byid[i]:
                if other is c:continue
                if other.negative and other.sym.kind==c.sym.kind:
                    c.flags.append('命中负例 '+other.template[:10])
                elif (not other.negative and other.sym.kind!=c.sym.kind and other.score>=cfg['审核']
                      and other.template!='编号与外框' and c.template!='编号与外框'):
                    c.flags.append('分类冲突 '+other.sym.kind)
    for c in cs:
        if c.flags:c.score=min(c.score,cfg['高分']-1)
        if any(f.startswith(('专业排除','位于图例','填充圆缺少','编号由其他','命中负例')) for f in c.flags):
            c.score=min(c.score,cfg['审核']-1)
        c.flags=list(dict.fromkeys(c.flags))
        c.state=('负例' if c.negative else '自动' if not c.flags and c.score>=cfg['高分']
                 else '审核' if c.score>=cfg['审核'] else '保留')
    return sorted(cs,key=lambda c:(c.negative,c.state!='自动',c.template=='编号与外框',-c.score,-c.similarity,not c.learned,min(c.ids)))

def record(c,rows):
    s=c.sym
    return dict(kind=s.kind,xy=list(mid(s.loop)),score=c.score,state=c.state,template=c.template,
        label=s.label,rows=sorted(c.ids),handles=sorted({handle(rows[i]) for i in c.ids}),
        layers=sorted({rows[i][2] for i in c.ids}),pen=c.pen,topology=c.topo,
        contacts=sorted(c.hits),ports=c.ports or [list(p) for p,a,r in s.ports],
        similarity=round(c.similarity,4),support=c.why,against=c.flags)

def log(path,records):
    path=Path(path);path.parent.mkdir(exist_ok=True,parents=True)
    with path.open('w',encoding='utf8') as stream:
        for row in records:print(json.dumps(row,ensure_ascii=False),file=stream)
    # Excel-readable companion, kept outside the one-DWG handoff folder.
    with path.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        w=csv.writer(stream)
        w.writerow(['类别','编号','去向','评分','原X','原Y','模板','端口原坐标','图层','句柄','笔型','端点/分支/交叉/闭环','支持项及分值','反对或待核原因'])
        def safe(text):return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text
        for row in records:
            xy=row.get('xy') or row.get('path',[['','']])[0]
            support=row.get('support',{})
            w.writerow([row['kind'],safe(row.get('label','')),row['state'],row.get('score',''),*xy,
                        safe(row.get('template',row.get('source',''))),str(row.get('ports',[])),
                        safe(','.join(row.get('layers',[]))),','.join(row.get('handles',[])),safe(row.get('pen','')),
                        str(row.get('topology','')),str(support),'，'.join(row.get('against',[]))])
