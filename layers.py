"""Canonical layer names and classification for raw DWG only."""
from functools import lru_cache
import re

DEV=('tx','dxtx','oh','gf','rru','jd')
@lru_cache(maxsize=4096)
def short(s):return re.split(r'[$|]',s.lower().strip())[-1]
@lru_cache(maxsize=4096)
def device(s):
    s=short(s)
    if re.search('半径|覆盖|引线|标注|图例|说明|馈线|编号|范围|支架',s):return ''
    if s in DEV:return s
    for k,pattern in [('dxtx','定向天线|板状天线|板式天线'),('tx','天线|^tx[-_0-9]+$'),
                      ('oh','耦合|^oh[-_0-9]+$'),('gf','功分|公分器|[二三四两234]公分|功率分配|^gf[-_0-9]+$'),
                      ('rru','监测主机|^rru[-_0-9]+$'),('jd','^放?弱电井$|^kx-zd$')]:
        if re.search(pattern,s):return k
    return ''

@lru_cache(maxsize=4096)
def layer(s):
    s=short(s)
    if re.search('标注|尺寸|轴线|图框|图例|编号|填充|开洞|墙饰|墙面|注释|索引|半径|title|dim|text|axis|hatch|legend',s):return '-'
    if s=='wall_profile':return 'profile'
    if re.search('wall|墙|^jz-qt$|^qt$',s):return 'WALL'
    if re.search('柱|column|(^|[-_])col($|[-_])|^jz-z$',s):return 'COLUMN'
    if re.search('扶梯|escalator|futi|^jz-ft$',s):return 'ESCALATOR'
    if re.search('电梯|直梯|客梯|货梯|升降梯|elevator|lift|^jz-dt$',s):return 'ELEVATOR'
    if re.search('楼梯|stair|step|^jz-lt$',s):return 'STAIR'
    if s in ('dm','地面','底板','jz-dm','floor','floor_outline','楼板','地板') or re.search('(地面|地板|底板|楼板).*轮廓',s):return 'dm'
    d=device(s)
    if d:return d
    if re.search('^kx|^jz-kx|馈线|射频电缆|漏缆|feeder',s):return 'KX'
    if re.search('无线|通信|桥架|射频|tx-gx|lte|cabletray',s):return '?kx'
    return 'zero' if s=='0' else '-'

