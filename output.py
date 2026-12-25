import math,csv,base64,json
from pathlib import Path
import shapely as g
from geometry import parts, mesh
from shapely.affinity import translate
from PIL import Image,ImageDraw,ImageFont

def preview(out,shapes,cables,devices,mode,guess):
    font=lambda n:ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',n)
    x,y,X,Y=g.total_bounds([*shapes.values(),*cables,*[g.Point(u,v) for _,u,v,_,_ in devices]])
    scale=min(2570/max(X-x,1),1500/max(Y-y,1))
    W=2700;H=int((Y-y)*scale)+320
    img=Image.new('RGB',(W,H),'#0e1827');d=ImageDraw.Draw(img)
    def xy(a,b):return (round(W/2+(a-(x+X)/2)*scale),round(168+(Y-b)*scale))
    d.text((60,32),('待复核  /  ' if guess else '')+out.name.split('_建模_')[0]+'     审核底图预览',fill='#ffffff',font=font(42))
    d.text((60,H-80),'地面来源   '+mode+'      ·      '+str(len(devices))+' 个设备点位      ·      '+str(len(cables))+' 条馈线路径      ·      详见清图报告',fill='#bacbdb',font=font(29))
    for i,(k,label,c) in enumerate([('dm','地面','#405674'),('STAIR','楼梯','#6989ca'),('ESCALATOR','扶梯','#60bacd'),('ELEVATOR','电梯','#b799ed'),('WALL','墙体','#f7ede1'),('COLUMN','柱','#f7b067'),('KX','馈线','#3dddc5'),('DEV','设备','#ff657d')]):
        a=W-1230+i*145
        d.rounded_rectangle((a,50,a+22,72),radius=4,fill=c)
        d.text((a+33,39),label,fill='white',font=font(27))
        if k not in shapes:continue
        for p in sorted(parts(shapes[k]),key=lambda p:-p.area):
            d.polygon([xy(*q) for q in p.exterior.coords],fill=c)
            for h in p.interiors:d.polygon([xy(*q) for q in h.coords],fill='#0e1827' if k=='dm' else '#405674')
    for l in cables:d.line([xy(*q) for q in l.coords],fill='#3dddc5',width=4)
    counts={}
    for k,u,v,ang,s in devices:
        i,j=xy(u,v); counts[k]=counts.get(k,0)+1
        d.ellipse((i-8,j-8,i+8,j+8),'#ff657d','white',2)
        d.text((i+10,j-33),k.upper()+str(counts[k]),font=font(20),fill='white',stroke_width=2,stroke_fill='#0e1827')
    img.save(out/'清图预览.png')

def export(out,cfg,shapes,cables,placed,stat,warnings,mode,guess):
    (out/'work').mkdir(exist_ok=True)
    shapes={k:g.set_precision(g.make_valid(p),.1) for k,p in shapes.items()}
    wall=shapes['WALL']
    from steps import inventory,turn_pads,components
    reviewed=cfg.get('reviewed',False)
    flights=cfg.get('flights',[])
    pads=cfg.get('pads',[]) if reviewed else turn_pads(flights,wall)
    if reviewed:ox,oy=0,0
    else:
        x,y,X,Y=wall.bounds
        ox,oy=round((x+X)/2,1),round((y+Y)/2,1)
    holes=g.union_all([shapes['STAIR'],shapes['ESCALATOR'],*[p for p,_ in pads]],grid_size=.1)
    floor=shapes['dm']
    # A quarter mm clearance avoids slivers when rotated CAD edges are re-read
    # after a change of origin and snapped onto the 0.1 mm model grid.
    cutters=holes if reviewed else holes.buffer(.25,join_style='mitre')
    net=g.difference(floor,cutters,grid_size=.1)
    if not floor.is_empty and net.is_empty:raise ValueError('梯段覆盖整个地面，请检查图层')
    if net.intersection(holes).area>100:raise ValueError('地面扣洞不完整，请检查梯段轮廓')
    shapes['dm']=net
    stat['梯段及平台开洞投影面积㎡']=round(holes.area/1e6,3)
    stat['共享折返平台']=len(pads)
    inventory(out,flights,cfg,ox,oy,warnings)
    if reviewed:
        from quality import assess
        warnings.extend(assess(shapes,flights,pads))
        preview(out,shapes,cables,placed,mode,guess)
    if not reviewed:write_plan(out,cfg,shapes,cables,placed,ox,oy,flights,pads)
    with (out/'设备点位.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['类型','原X','原Y','模型X','模型Y','原旋转度','来源'])
        for k,u,v,a,s in placed:w.writerow([k,u,v,u-ox,v-oy,a,("'"+s) if s.startswith(('=','+','-','@')) else s])
    ncol=len(parts(shapes['COLUMN']))
    missing=['未找到柱轮廓，请检查 COLUMN 映射。'] if not ncol else []
    report=['【仅供复核】' if guess else '【清图完成，请复核估算项】',
            '墙体净平面面积 %.2f ㎡    柱截面 %d 处    设备 %d 个    馈线 %d 条'%(wall.area/1e6,ncol,len(placed),len(cables)),
            '地面 %.2f ㎡    %s    洞口 %d 个'%(shapes['dm'].area/1e6,mode,sum(len(p.interiors) for p in parts(shapes['dm']))),
            '原图毫米坐标 = 模型毫米坐标 + (%.3f, %.3f)'%(ox,oy),'','复核事项',*warnings,*missing,'','处理统计（SKIP 为非曲线图元，OFF 为冻结或关闭图层）']
    report.extend('%s   %s'%p for p in stat.items())
    if reviewed:
        report[0]='【审核图检查，未启动 Max】' if cfg.get('check_only') else '【按审核底图建模】'
        report.append('仅按当前图层生成。设备以设备点位.csv 为准，梯段方向及标高见梯段清单.csv。')
    (out/'清图报告.txt').write_text('\n'.join(report),'utf-8-sig')
    if not reviewed or shapes['dm'].is_empty:
        return '\n'.join(report[:3]+[w for w in warnings if w.startswith(('通信识别','通信复核','通信端口','桥架补线建议','LT','FT','柱层','解析异常','地面','墙网','高风险'))])
    h=cfg['墙高'];t=cfg['板厚']
    expected=g.difference(net,shapes['ELEVATOR'],grid_size=.1)
    drops=cfg.get('drops',{})
    (out/'建模校验.txt').write_text(f'{expected.area/1e6:.9f} {t} {len(cables)+len(drops)}','ascii')
    with (out/'清图.wbq').open('w',encoding='utf-8-sig') as f:
        print('WBQ2',int(guess),len(placed),file=f)
        print(str(cfg['器件库']).rstrip('/\\')+'/',file=f)
        for name,k,z,which in [('JZ-QT','WALL',h,'side'),('JZ-QT-1','WALL',h,'top'),('JZ-QT-2','WALL',h,'bottom'),('JZ-Z','COLUMN',h,'solid'),('JZ-DM','dm',t,'solid'),('JZ-DT','ELEVATOR',t,'solid')]:
            if shapes[k].is_empty:continue
            target=shapes[k]
            if k=='dm':
                target=g.difference(target,shapes['ELEVATOR'],grid_size=.1)
                if target.is_empty:raise ValueError('楼电梯覆盖整个地面，请检查输入轮廓。')
            if k=='WALL' and not shapes['COLUMN'].is_empty:
                target=g.difference(target,shapes['COLUMN'],grid_size=.1)
            verts,faces=mesh(translate(target,-ox,-oy),z,which)
            print('M',name,len(verts),len(faces),file=f)
            for v in verts:print('%.3f %.3f %.3f'%v,file=f)
            for face in faces:print(*face,file=f)
        for name,(verts,faces) in components(flights,pads,cfg,ox,oy).items():
            print('M',name,len(verts),len(faces),file=f)
            for v in verts:print('%.3f %.3f %.3f'%v,file=f)
            for face in faces:print(*face,file=f)
        for l in cables:
            print('K',len(l.coords),file=f)
            for u,v in l.coords:print('%.3f %.3f'%(u-ox,v-oy),file=f)
        for i,(k,u,v,a,s) in enumerate(placed):
            suffix=' DROP %.3f %.3f'%drops[i] if i in drops else ' NONE'
            print('D',k,'%.3f %.3f %.6f'%(u-ox,v-oy,a)+suffix,file=f)
        print('END',file=f)
    return '\n'.join(report[:3])

def write_plan(out,cfg,shapes,cables,placed,ox,oy,flights,pads):
    with (out/'work/clean.dat').open('w',encoding='ascii') as f:
        def path(k,pts,closed,meta=None):
            line=k+' '+str(int(closed))+' '+' '.join(f'{u-ox:.6f} {v-oy:.6f}' for u,v in pts)
            if meta:line+='|'+base64.b64encode(json.dumps(meta,ensure_ascii=False).encode()).decode()
            print(line,file=f)
        for k,pg in shapes.items():
            if k in ('STAIR','ESCALATOR'):continue
            for poly in parts(pg):
                for ring in [poly.exterior,*poly.interiors]:
                    path('WALL_PROFILE' if k=='WALL' else k,list(ring.coords)[:-1],True)
        for fl in flights:
            path(fl.kind,fl.corners(),True,fl.metadata())
            from steps import controls
            dz,flip=controls(fl,cfg)
            a,b=fl.point(.65*fl.length),fl.point(.89*fl.length)
            if flip:a,b=b,a
            rise=dz*(fl.z1-fl.z0)
            count=sum(n for _,_,n in fl.spans)
            note=' 核高差' if abs(rise)/count>220 or abs(rise)>.8*fl.length else ''
            text=f'{fl.code} {rise:+.0f}{note}'
            h=min(220,fl.length*.065)
            angle=math.atan2(b[1]-a[1],b[0]-a[0])
            mid=fl.point(fl.length/2,0)
            print('RV_CHECK' if note else 'RV_ID','T',mid[0]-ox-len(text)*h*.28,mid[1]-oy,h,0,base64.b64encode(text.encode()).decode(),file=f)
            r=min(fl.length*.08,400)
            path('RV_ID',[a,b],False)
            path('RV_ID',[(b[0]-r*math.cos(angle+q),b[1]-r*math.sin(angle+q)) if q else b for q in (-.42,0,.42)],False)
        for pg,code in pads:path('LT_LANDING',list(pg.exterior.coords)[:-1],True,{'id':code})
        for x,y in cfg.get('rf_sources',[]):
            print('RF_SOURCE','P',x-ox,y-oy,file=f)
            path('RV_SOURCE',[(x+125*math.cos(i*math.pi/12),y+125*math.sin(i*math.pi/12)) for i in range(24)],True)
        for l in cables:path('KX',l.coords,False)
        # Review graphics are never KX. Keep the marker interior empty for endpoint snap.
        for x,y in cfg.get('radio_gaps',[]):
            path('RV_GAP',[(x-100,y),(x,y+100),(x+100,y),(x,y-100)],True)
        for x,y in cfg.get('radio_pins',[]):
            path('RV_PIN',[(x+38*math.cos(i*math.pi/6),y+38*math.sin(i*math.pi/6)) for i in range(12)],True)
        for k,u,v,a,s in placed:
            marker=cfg.get('markers',{}).get((k,u,v))
            if marker:
                path(k,marker,True,cfg.get('rf_ports',{}).get((k,u,v)))
                continue
            t=math.radians(a)
            dx,dy=100*math.cos(t),100*math.sin(t)
            path(k,[(u-dx,v-dy),(u+dx,v+dy)],False)
        with (out/'审核图元.csv').open('w',encoding='utf-8-sig',newline='') as af:
            w=csv.writer(af);w.writerow(['审核层','原图层','类型','块名或文字','原X','原Y'])
            def safe(s):return "'"+s if s.startswith(('=','+','-','@')) else s
            for k,l,src,desc in cfg.get('review',[]):
                pts=list(l.coords)
                cl=l.is_closed and len(pts)>3
                path(k,pts[:-1] if cl else pts,cl)
                w.writerow([k,safe(src),'线',safe(desc),*pts[0]])
            for k,u,v,h,a,txt,src in cfg.get('texts',[]):
                print(k,'T',u-ox,v-oy,h,a,base64.b64encode(txt.encode('utf8')).decode('ascii'),file=f)
                w.writerow([k,safe(src),'文字',safe(txt),u,v])
        print('@OFF RV_HATCH',file=f)
        if cfg.get('radio_mode'):print('@OFF RV_KX_ORIG RV_UNLINKED',file=f)
        if cfg.get('radio_mode') and cfg.get('默认隐藏参考线',True):
            print('@OFF RV_OTHER RV_TRAY RV_COM RV_MISC RV_ST RV_ESC RV_EL RV_DM',file=f)
