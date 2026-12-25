"""Offline checks for human labels. Never updates the live classifier or its sample DB."""
import argparse,csv,json,math
from pathlib import Path
from rf_library import rules,KINDS
from collections import Counter

def entries(file):
    return [json.loads(line) for line in Path(file).read_text('utf-8-sig').splitlines() if line.strip()]

def evaluate(truth,predictions,radius=25,complete=False):
    if not truth or not 0<radius<1e5:raise ValueError('需要明确的人工标注和正匹配半径')
    if any(k not in KINDS or k=='kx' or not math.isfinite(x+y) for k,x,y in truth):
        raise ValueError('测评仅接受设备类和原图毫米坐标')
    pairs=sorted((math.hypot(x-u,y-v),i,j) for i,(k,x,y) in enumerate(truth)
                 for j,(d,u,v) in enumerate(predictions) if d==k and math.hypot(x-u,y-v)<=radius)
    match={};used=set()
    # Maximum cardinality with deterministic distance ordering in each neighbourhood.
    options={}
    for dist,i,j in pairs:options.setdefault(i,[]).append(j)
    def assign(i,seen):
        for j in options.get(i,[]):
            if j in seen:continue
            seen.add(j)
            if j not in match or assign(match[j],seen):
                match[j]=i;return True
        return False
    for i in sorted(options):assign(i,set())
    used.update(match.values())
    tp=len(match)
    out={'已标注':len(truth),'同类命中':tp,'未命中':[i+1 for i in range(len(truth)) if i not in used]}
    if complete:
        n=len(predictions)
        out.update({'召回率':tp/len(truth),'漏识别率':1-tp/len(truth),'正确率':tp/n if n else None,
                    '误识别占输出比例':(n-tp)/n if n else None,'额外输出':n-tp})
    return out

def calibrate(examples):
    """Small, bounded grid on explicitly reviewed decisions incl. rejected examples.
    Only returns suggestions. Split by drawing before invoking this function."""
    cfg=rules()
    rows=[e for e in examples if e.get('人工确认') in ('正确','错误') and e.get('support') and not e.get('against')]
    if any(sum(r['人工确认']==v for r in rows)<5 for v in ['正确','错误']):
        raise ValueError('校准集需含足够的人工正反例，至少各五个无硬性否决的候选。')
    def attempt(context,structure,threshold):
        n=Counter()
        for r in rows:
            s=sum(v*(structure if k in ('轮廓','内部结构','拓扑') else context) for k,v in r['support'].items())
            n[round(s)>=threshold,r['人工确认']=='正确']+=1
        tp=n[True,True];fp=n[True,False];fn=n[False,True]
        f=5*tp/max(1,5*tp+4*fp+fn)
        return (-f,fp,abs(threshold-cfg['高分']),abs(1-structure)+abs(1-context),context,structure,threshold)
    _,_,_,_,c,s,t=min(attempt(c,s,t) for c in (.8,1,1.2) for s in (.85,1,1.15) for t in range(cfg['审核']+1,100))
    return {'建议高分':t,'建议权重':{k:round(v*(s if k in ('轮廓','内部结构','拓扑') else c),3)
                              for k,v in cfg['权重'].items()},'校准条数':len(rows),'需独立图纸复测':True}

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('input',type=Path)
    parser.add_argument('--labels',type=Path)
    parser.add_argument('--radius',type=float,default=25)
    parser.add_argument('--complete',action='store_true',help='确认该图所测全部器件已完整标注')
    parser.add_argument('--calibrate',action='store_true')
    args=parser.parse_args()
    if args.calibrate:result=calibrate(entries(args.input))
    else:
        if not args.labels:parser.error('使用 --labels 指定人工标注 CSV')
        with args.labels.open(encoding='utf-8-sig',newline='') as file:
            truth=[(r['类型'],float(r['原X']),float(r['原Y'])) for r in csv.DictReader(file) if r['人工确认']=='是']
        if args.input.suffix=='.csv':
            with args.input.open(encoding='utf-8-sig',newline='') as file:
                pred=[(r['类型'],float(r['原X']),float(r['原Y'])) for r in csv.DictReader(file)]
        else:
            pred=[(r['kind'],*r['xy']) for r in entries(args.input) if r['state'] in ('自动','原图标记或显式映射','人工确认') and 'xy' in r]
        result=evaluate(truth,pred,args.radius,args.complete)
    print(json.dumps(result,ensure_ascii=False,indent=2))
