"""Process one NETLOAD command export. Text files are data, never executable code."""
import sys,traceback,json,base64,hashlib
from pathlib import Path
from datetime import datetime
from run import CFG
from cad_data import read_rows,settings
from rf_library import rules,DATA,project,commit,DB,KINDS
from rf_features import Scene,handle,points
from rf_match import teach
from rf_score import log
from radio import detect,mid
from network_check import encode_ports
import shapely as g

def pack(c,rows):
    s=c.sym
    pts=list(c.wire.coords) if c.wire is not None else s.marker()
    meta=encode_ports(s) or {}
    meta.update(confirmed=True,template=c.template)
    if c.ports:meta['taught']=c.ports
    payload=base64.b64encode(json.dumps(meta,ensure_ascii=False).encode()).decode()
    xy=' '.join(str(float(v)) for p in pts for v in p)
    line='|'.join([s.kind,str(c.score),xy,payload,'1' if c.flags else '0'])
    sig=line+'\n'+'\n'.join('\t'.join(rows[i]) for i in sorted(c.ids))
    return hashlib.sha256(sig.encode()).hexdigest()[:32]+'|'+line

def training(rows,cfg,inputs,db=DB):
    scene=Scene(rows,cfg,rules())
    batch=[]
    for raw in inputs:
        kind,sign,owners,pins,note=raw.split('|',4)
        if sign not in ('+','-') or kind not in KINDS:raise ValueError('样本类型错误')
        handles=set(owners.split())
        ids={i for i in scene.lines if handle(rows[i]) in handles}
        if not handles or not ids or ids&scene.explicit:raise ValueError('未选到可学习原始曲线，请避开已确认的建模标记。')
        xy=list(map(float,pins.split()))
        if len(xy)%2:raise ValueError('端口缺坐标')
        t=teach(scene,ids,kind,list(zip(xy[::2],xy[1::2])),sign=='-',note)
        t['source_handles']=sorted(handles)
        batch.append((None,t))
    return batch

def scan(rows,cfg):
    result=detect(rows,dict(cfg,通信符号识别=True,保留馈线=False))
    existing=[];wires=set()
    for r in rows:
        if r[0] not in ('C','P','B') or r[2].lower() not in KINDS:continue
        if r[0]=='C':
            l=g.LineString(points(r))
            if r[2].lower()=='kx':wires.add(g.normalize(g.set_precision(l,.1)).wkb)
            elif l.is_ring or (len(l.coords)==2 and abs(l.length-200)<.1):existing.append(l.centroid)
        elif r[0]=='P':existing.append(g.Point(*map(float,r[3:5])))
        else:existing.append(g.Point(*map(float,r[5:7])))
    index=g.STRtree(existing)
    output=[]
    for c in result.proposals:
        if c.state not in ('审核','自动') or any('负例' in f for f in c.flags):continue
        if c.wire is None:
            if len(index.query(c.sym.loop.centroid,predicate='dwithin',distance=5)):continue
        elif g.normalize(g.set_precision(c.wire,.1)).wkb in wires:continue
        output.append(pack(c,rows))
    return output,result.records

def work(folder):
    source,action,*commands=(folder/'request.txt').read_text('utf-8-sig').splitlines()
    cfg=dict(settings(CFG),_scan=True,_project=project(source,CFG))
    rows=read_rows(folder/'raw.tsv')
    result=[]
    if action=='CONFIRM' and commands:
        batch=training(rows,cfg,commands)
        keys=commit(cfg['_project'],batch,confirmed=True)
        (folder/'saved.txt').write_text(' '.join(keys),'utf8')
    elif action!='SCAN':raise ValueError('没有确认保存样本')
    result,records=scan(rows,cfg)
    path=DATA/'记录'/('示教_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.jsonl')
    log(path,records)
    (folder/'reply.txt').write_text('\n'.join([str(path),*result]),'utf8')

if __name__=='__main__':
    folder=Path(sys.argv[1])
    try:work(folder)
    except Exception:
        (folder/'error.txt').write_text(traceback.format_exc(),'utf8')
        raise
