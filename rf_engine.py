"""Tie recognition to review, without any DB writes or model generation."""
from collections import Counter
import math
import shapely as g
from radio import Symbol,mid,unit,vector
from rf_features import Scene,Candidate,points,repaired_frames
from rf_library import rules,active
from rf_match import semantic,builtin,matches,teach,pin_symbol
from rf_score import score,record
from cad_data import metadata

def confirmed(scene):
    for i in sorted(scene.explicit):
        r=scene.rows[i];k=r[2].lower()
        if k not in ('tx','oh','gf','jd','rru','dxtx'):continue
        obj=metadata(r)
        if not obj or not obj.get('confirmed'):continue
        pts=[tuple(p) for p in points(r)]
        if not scene.lines[i].is_ring:raise ValueError('已确认的器件外框损坏')
        a,b=pts[:2];d=pts[-2]
        pins=[tuple(o+x*(u-o)+y*(v-o) for o,u,v in zip(a,b,d)) for x,y,role in obj.get('pins',[])]
        yield pin_symbol(k,g.Polygon(pts),unit(vector(a,b)),{i},set(),pins)

def classify(rows,cfg,window,strict,result,cache=None):
    scene=Scene(rows,cfg,rules(),window,cache)
    custom=list(active(cfg['_project'])) if cfg.get('_project') else []
    custom+=cfg.get('_templates',[])
    templates=[builtin(t) for t in scene.spec['模板']]+custom
    candidates=[Candidate(s,{'tx':'圆加Y','oh':'贯通加L','gf':'一入两出','dxtx':'定向外框与编号'}[s.kind])
                for s in strict if s.border|s.detail and (s.border|s.detail)<=scene.lines.keys()]
    if custom or len(scene.source)<3000:
        known=set().union(*(f.ids for f in scene.frames))
        scene.frames.extend(repaired_frames(scene.source,known))
    else:
        # Restrict the second graph on dense sheets to symbol-scale strokes
        # in labelled neighbourhoods, or radio layers, independent of colour.
        from radio import RF
        likely={i:l for i,l in scene.source.items() if RF.search(rows[i][2])}
        for k,txt,i,axis,ht in scene.labels:
            for j in scene.nearby(axis,6*ht):
                if j in scene.source:likely[j]=scene.source[j]
        scene.frames.extend(repaired_frames(likely,set().union(*(f.ids for f in scene.frames))))
    candidates.extend(matches(scene,templates))
    used=set().union(*(c.ids for c in candidates if not c.negative))
    candidates.extend(c for c in semantic(scene) if not c.ids&used)
    # Seed one local search per distinct clean, structurally complete family.
    # All temporary examples are discarded once this drawing has been ranked.
    seeds={}
    for c in candidates:
        s=c.sym
        if c.template not in ('贯通加L','一入两出','圆加Y') or c.template in seeds:continue
        if not (s.label or any('无线' in rows[i][2] for i in c.ids)):continue
        name,layers,attrs=scene.context(c.ids)
        if scene.exclude.search(name+' '+layers) or any(n.negative and n.ids&c.ids for n in candidates):continue
        pins=[p for p,axis,role in sorted(s.ports,key=lambda pin:pin[2]=='支路口')]
        if s.kind=='gf':
            from radio import dot,normal
            pins=[p for p,axis,r in sorted(s.ports,key=lambda pin:dot(pin[1],normal(s.axis)))]
        try:t=teach(scene,c.ids,s.kind,pins)
        except ValueError:continue
        if t['family'] in ('round','rect'):
            seeds[c.template]=dict(t,id='同图/'+c.template)
    for c in matches(scene,seeds.values(),used):
        if not c.ids&used:
            candidates.append(c);used.update(c.ids)
    ranked=score(scene,candidates)
    approved=list(confirmed(scene))
    result.symbols.extend(approved)
    for s in approved:
        result.hidden.update(s.border)
        result.records.append(dict(kind=s.kind,state='人工确认',xy=list(mid(s.loop)),rows=sorted(s.border)))
    accepted=[];occupied=set()
    for c in ranked:
        s=c.sym
        if not c.negative and any(s.loop.centroid.distance(o.loop.centroid)<.18*math.sqrt(o.loop.area) for o in approved):
            c.state='已有确认';c.flags.append('已有人工作图标记')
        elif not c.negative and c.ids&occupied:
            c.state='合并';c.flags.append('重叠候选已合并')
        elif not c.negative and s.kind not in cfg.get('保留设备',scene.patterns) and s.kind!='kx':
            c.state='已停用'
        elif not c.negative:
            occupied.update(c.ids);result.proposals.append(c)
            if c.state=='自动':accepted.append(s)
            else:
                for i in c.ids:
                    if i not in scene.explicit:result.refs[i]='RV_'+s.kind.upper() if c.state=='审核' else 'RV_ORIGINAL'
        if c.negative:
            for i in c.ids:result.refs.setdefault(i,'RV_ORIGINAL')
        if c.state in ('审核','保留','负例'):
            for i in c.ids:
                if rows[i][2].lower()=='kx':
                    result.refs.pop(i,None)
        if s.label_id>=0:result.labels.setdefault(s.label_id,'RV_LINK')
        result.records.append(record(c,rows))
    for k,txt,i,l,h in scene.labels:result.labels.setdefault(i,'RV_LINK' if k in ('tx','dxtx') else 'RV_COM')
    return accepted
