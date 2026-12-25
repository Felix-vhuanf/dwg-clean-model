"""Local, project-scoped sample history. No implicit write path from inference."""
import json, sqlite3, uuid
from pathlib import Path
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'本机数据'
DB=DATA/'示教.sqlite'
KINDS=('tx','dxtx','oh','gf','kx','rru','jd')

def rules():
    spec=json.loads((ROOT/'器件特征.json').read_text('utf-8-sig'))
    if not (0<spec['审核']<spec['高分']<=100 and .5<spec['相似度']<1 and 0<spec['容差比例']<.15):
        raise ValueError('检查器件特征.json 的分数与归一化容差')
    return spec

def project(path,cfg):
    name=cfg.get('示教项目','').strip()
    return '项目/'+name if name else '图纸/'+str(Path(path).resolve()).casefold()

def history(db=DB):
    if not db.exists():return []
    with closing(sqlite3.connect(db,timeout=8)) as cx:
        return [(n,p,key,stamp,json.loads(body) if body else None)
                for n,p,key,stamp,body in cx.execute('select * from revisions order by rev desc')]

def active(scope,db=DB):
    if not db.exists():return
    with closing(sqlite3.connect(db,timeout=8)) as cx:
        for n,key,body in cx.execute('''select rev,key,body from revisions where rev in
                (select max(rev) from revisions where project=? group by key) and body is not null''',(scope,)):
            yield dict(json.loads(body),id=key,rev=n)

def commit(scope,changes,*,confirmed=False,db=DB):
    """Atomic batch. Restoring an older revision appends a new head, including after deletion."""
    if confirmed is not True or not scope or not changes:raise ValueError('需要人工明确确认')
    db.parent.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(db,timeout=8)) as cx,cx:
        cx.execute('create table if not exists revisions (rev integer primary key, project text, key text, stamp text, body text)')
        cx.execute('begin immediate')
        keys=[]
        for key,obj in changes:
            if key:
                owner=cx.execute('select project from revisions where key=? limit 1',(key,)).fetchone()
                if owner!=(scope,):raise ValueError('不能跨项目修改样本')
            else:
                if not obj:raise ValueError('未选择样本')
                key=uuid.uuid4().hex
            if obj and (obj['kind'] not in KINDS or type(obj['negative'])!=bool or not obj['lines']):
                raise ValueError('样本分类异常')
            cx.execute("insert into revisions(project,key,stamp,body) values(?,?,datetime('now','localtime'),?)",
                       (scope,key,json.dumps(obj,ensure_ascii=False,allow_nan=False) if obj else None))
            keys.append(key)
        return keys

def manage():
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    root=tk.Tk();root.title('通信样本库  ·  选择历史版本后操作，最新版本生效')
    view=ttk.Treeview(root,columns=('版本','状态','编号','类型','正负','备注','时间','项目'),show='headings',height=18)
    for k,w in zip(view['columns'],(55,70,95,65,70,160,148,450)):
        view.heading(k,text=k);view.column(k,width=w)
    view.pack(fill='both',expand=True)
    records={}
    def refresh():
        view.delete(*view.get_children());records.clear();seen=set()
        for n,p,key,stamp,obj in history():
            state='历史' if key in seen else '当前' if obj else '已删除'
            seen.add(key)
            item=view.insert('','end',values=(n,state,key[:10],obj['kind'] if obj else '—',
                ('负例' if obj['negative'] else '正例') if obj else '',obj.get('note','') if obj else '',stamp,p))
            records[item]=(p,key,obj,state,n)
    def change(action):
        if len(view.selection())!=1:return
        p,key,obj,state,n=records[view.selection()[0]]
        if not obj or (state!='当前' and action!='恢复此版'):return
        if action=='修改':
            kind=simpledialog.askstring('修改','类别 tx / dxtx / oh / gf / rru / jd / kx',initialvalue=obj['kind'])
            if not kind:return
            if kind not in KINDS or (kind!=obj['kind'] and {kind,obj['kind']}&{'oh','gf','kx'}):
                return messagebox.showinfo('提示','接线类型改变，需要重新示教并指定端口。')
            note=simpledialog.askstring('修改','备注，例如 灯具',initialvalue=obj.get('note',''))
            if note is None:return
            obj=dict(obj,kind=kind,note=note)
        elif action=='切换正负':
            if obj['negative'] and obj['kind'] in ('gf','oh') and len(obj['ports'])!=3:
                return messagebox.showinfo('提示','转为正例需要重新示教三个端口。')
            obj=dict(obj,negative=not obj['negative'])
        elif action=='删除':obj=None
        if messagebox.askyesno('写入新版本',f'{action} 样本 {key[:10]}，所选版本 {n}？\n{p}'):
            commit(p,[(key,obj)],confirmed=True);refresh()
    for name in ('修改','切换正负','删除','恢复此版'):
        ttk.Button(root,text=name,command=lambda n=name:change(n)).pack(side='left',padx=6,pady=10)
    ttk.Button(root,text='刷新',command=refresh).pack(side='right')
    refresh();root.mainloop()
if __name__=='__main__':manage()
