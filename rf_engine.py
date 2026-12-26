"""Tie recognition to review, without any DB writes or model generation."""
import math
import shapely as g
from rf_symbols import RF, decode_symbol, dot, mid, normal, unit, vector
from layers import DEV
from rf_features import Scene,Candidate,points,repaired_frames
from rf_library import rules,active
from rf_match import semantic,builtin,matches,teach,pin_symbol
from rf_score import score,record
from cad_data import metadata, review_scopes

def restore_confirmed(rows, cfg, window, result):
    """Read human decisions before, and independently of, candidate recognition."""
    layers = cfg.get('图层映射', {})
    blocks = cfg.get('块名映射', {})
    skipped = set()
    enabled = cfg.get('保留设备', DEV)
    for i, (row, review) in enumerate(review_scopes(rows)):
        if row[0] not in ('B', 'C'):
            continue
        kind = row[2].lower()
        excluded = row[1] in skipped or review is not None or layers.get(kind) == '-'
        if row[0] == 'B':
            if excluded or blocks.get(row[4].lower()) == '-':
                skipped.add(row[3])
            continue
        if excluded or kind not in DEV or len(row) < 6 or not row[5]:
            continue
        if layers.get(kind, kind) != kind:
            continue
        coords = [tuple(map(float, q)) for q in points(row)]
        line = g.LineString(coords)
        if window is not None and not window.covers(line):
            continue
        meta = metadata(row)
        if not meta or meta.get('confirmed') is not True:
            continue
        result.hidden.add(i)
        if kind not in enabled:
            continue
        if not line.is_ring or coords[0] == coords[1]:
            raise ValueError(kind + ' 已确认的器件外框损坏')
        decoded = decode_symbol(kind, coords, meta)
        # pin_symbol expects the teaching order. CAD stores ports in entity order.
        order = ('分配入', '分配出') if kind == 'gf' else ('贯通口', '支路口')
        pins = [p.point for p in sorted(decoded.ports, key=lambda p: order.index(p.role))]
        symbol = pin_symbol(kind, decoded.loop, unit(vector(*coords[:2])), {i}, set(), pins)
        result.confirmed.add(i)
        result.symbols.append(symbol)
        result.records.append(dict(kind=kind, state='人工确认', xy=list(mid(symbol.loop)), rows=[i]))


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
            pins=[p for p,axis,r in sorted(s.ports,key=lambda pin:dot(pin[1],normal(s.axis)))]
        try:t=teach(scene,c.ids,s.kind,pins)
        except ValueError:continue
        if t['family'] in ('round','rect'):
            seeds[c.template]=dict(t,id='同图/'+c.template)
    for c in matches(scene,seeds.values(),used):
        if not c.ids&used:
            candidates.append(c);used.update(c.ids)
    ranked=score(scene,candidates)
    approved=result.symbols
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
