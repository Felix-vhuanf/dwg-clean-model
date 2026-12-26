"""Single input contract for the CAD bridge. All distances are millimetres."""
import base64
from collections import Counter
import json
import math
from layers import DEV

NUMERIC = {'C':(4,5),'T':(3,7),'P':(3,5),'B':(5,8),'H':(3,7)}
MIN_FIELDS = {'C':5,'T':8,'P':5,'B':8,'H':7,'WARN':2,'OFF':2,'SKIP':2}
UNITS = {'Millimeters','Undefined','Unitless'}

def review_scopes(rows):
    """Bridge emits parents before children. A reference block owns its full subtree."""
    blocks = {}
    for row in rows:
        layer = None
        if row[0] in ('B', 'C', 'T', 'P', 'H'):
            layer = blocks.get(row[1])
            if layer is None and row[2].strip().casefold().startswith('rv_'):
                layer = row[2].strip()
            if row[0] == 'B' and layer is not None:
                blocks[row[3]] = layer
        yield row, layer


def read_rows(path, *, reviewed=False):
    rows=[line.split('\t') for line in path.read_text('utf-8-sig').splitlines()]
    if (len(rows)<2 or len(rows[0])!=2 or rows[0][0]!='UNIT'
        or len(rows[-1])!=2 or rows[-1][0]!='END' or not rows[-1][1].isdigit()):
        raise ValueError('DWG 提取不完整，未读到完整的单位和结束标记。')
    unit=rows[0][1]
    if unit not in UNITS or (reviewed and unit!='Millimeters'):
        raise ValueError('图纸单位为 '+unit+'，请先转换为毫米。')
    for number,row in enumerate(rows[1:-1],2):
        kind=row[0]
        try:
            if kind not in MIN_FIELDS or len(row)<MIN_FIELDS[kind]:
                raise ValueError('图元记录缺少字段或类型未知')
            if kind not in NUMERIC:continue
            if not row[2].strip():raise ValueError('缺少图层')
            start,end=NUMERIC[kind]
            fields=row[start:end]
            if kind=='C':
                fields=row[4].split()
                if row[3] not in ('0','1') or len(fields)<4 or len(fields)%2:
                    raise ValueError('曲线坐标不成对或顶点不足')
            if not all(math.isfinite(float(x)) for x in fields):
                raise ValueError('存在无效坐标或角度')
        except ValueError as exc:
            label=row[2] if len(row)>2 else kind
            raise ValueError(f'提取记录第 {number} 行，{label} 图层，{exc}') from exc
    return rows

def metadata(row):
    # Native curves created in AutoCAD have an empty XData field followed by colour.
    if len(row)<6 or not row[5].strip():return None
    try:
        obj=json.loads(base64.b64decode(row[5],validate=True))
        if not isinstance(obj,dict):raise ValueError
        layer=row[2].lower()
        if layer in ('stair','escalator','lt_landing'):
            if not isinstance(obj['id'],str) or not obj['id']:raise ValueError
            if layer!='lt_landing':
                if not (0<=obj['z0']<obj['z1']<=1 and obj['sign'] in (1,-1)
                        and isinstance(obj['source'],str) and isinstance(obj.get('turn',''),str)
                        and isinstance(obj['spans'],list)):raise ValueError
                prior=0
                for a,b,n in obj['spans']:
                    if not (prior<=a<b<=1 and type(n)==int and 1<=n<=2000):raise ValueError
                    prior=b
        if layer in ('oh','gf') and ('rf' in obj or 'pins' in obj):
            if obj.get('rf')!=layer or not isinstance(obj['pins'],list):raise ValueError
            roles=('分配入','分配出','分配出') if layer=='gf' else ('贯通口','贯通口','支路口')
            if Counter(role for x,y,role in obj['pins'])!=Counter(roles):raise ValueError
            if len({(x,y) for x,y,_ in obj['pins']})!=3:raise ValueError
            for x,y,_ in obj['pins']:
                if type(x) not in (int,float) or type(y) not in (int,float) or not (-5<x<6 and -5<y<6):
                    raise ValueError
        return obj
    except (TypeError,KeyError,ValueError,OverflowError) as exc:
        raise ValueError(f'{row[2]} 扩展数据损坏，请核对原始轮廓，起点 {row[4][:36]}') from exc

def settings(cfg):
    """Validate once per job. Never store inferred geometry back into user settings."""
    def numeric(v):
        return type(v) in (int,float) and math.isfinite(v)
    for key in ('墙高','板厚','默认墙厚','墙线最大长度','地面拼接容差','墙缝修补','地面局部闭合上限',
                '端口修正上限','天线支路修正上限','桥架端口距离','桥架建议最大长度','全图接入搜索半径','默认梯高差'):
        if key not in cfg:continue
        val=cfg[key]
        zero=key in ('端口修正上限','天线支路修正上限','墙缝修补','地面拼接容差')
        if not numeric(val) or not (0<=val<1e7 if zero else 0<val<1e7):
            raise ValueError('设置.json 参数无效，请核对 '+key)
    for key in ('站台分段补面','站厅补面','保留馈线','通信符号识别','桥架补线建议','默认隐藏参考线',
                '保留楼梯','保留电梯','跨层补墙','采用已确认dm'):
        if key in cfg and type(cfg[key])!=bool:
            raise ValueError('设置.json 的 '+key+' 应为 true 或 false')
    window=cfg.get('范围毫米',[])
    if not isinstance(window,list) or (window and (len(window)!=4 or not all(map(numeric,window))
            or window[0]>=window[2] or window[1]>=window[3])):
        raise ValueError('范围毫米需要依次填写最小 X、最小 Y、最大 X、最大 Y，整图使用 []')
    if not isinstance(cfg.get('保留设备'),list) or any(k not in DEV for k in cfg['保留设备']):
        raise ValueError('保留设备含未知类型，请检查设置.json')
    edits=cfg.get('梯段调整',{})
    if not isinstance(edits,dict):raise ValueError('梯段调整需要按编号填写')
    for name,edit in edits.items():
        if not isinstance(edit,dict) or type(edit.get('反向',False))!=bool or ('高差' in edit and
                (not numeric(edit['高差']) or not 1<=abs(edit['高差'])<=50000)):
            raise ValueError('梯段调整参数异常 '+name)
    result=cfg.copy()
    for key in ('图层映射','块名映射'):
        mapping=cfg.get(key,{})
        valid={*DEV,'ELEVATOR','ESCALATOR','WALL','COLUMN','dm','STAIR','KX','-'}
        if not isinstance(mapping,dict) or any(not k.strip() or not isinstance(v,str) or v not in valid for k,v in mapping.items()):
            raise ValueError(key+' 中有无效名称或目标图层')
        result[key]={k.strip().lower():v for k,v in mapping.items()}
        if len(result[key])!=len(mapping):raise ValueError(key+' 中有大小写重复项')
    return result
