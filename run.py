"""本机离线流程，源图仅读取并复制。"""
import sys, os, subprocess, shutil, json, traceback, argparse
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
CFG=json.loads((ROOT/'设置.json').read_text('utf-8-sig'))

def cad(folder,mode):
    script=folder/'bridge.scr'
    script.write_text('_NETLOAD\n"'+(ROOT/'Bridge.dll').as_posix()+'"\nWBQCLEAN\n',encoding='mbcs')
    log=folder/(mode+'.log')
    with log.open('wb') as f:
        proc=subprocess.run([CFG['AutoCAD'],'/i',folder/'input.dwg','/s',script,'/l','en-US'],cwd=folder,
            env=dict(os.environ,WBQOUT=str(folder),WBQMODE=mode),stdout=f,stderr=subprocess.STDOUT,
            timeout=420,creationflags=subprocess.CREATE_NO_WINDOW)
    if (folder/'error.txt').exists():raise RuntimeError((folder/'error.txt').read_text('utf-8-sig'))
    if proc.returncode or not (folder/('raw.tsv' if mode=='read' else 'clean.dwg')).exists():
        raise RuntimeError('AutoCAD 未完成，请检查授权、受信任目录及 '+str(log))

def verify_copy(tmp):
    from quality import verify_review
    check=tmp/'readback'
    check.mkdir()
    shutil.copyfile(tmp/'clean.dwg',check/'input.dwg')
    cad(check,'read')
    message,alerts=verify_review(tmp/'clean.dat',check/'raw.tsv')
    print(message,flush=True)
    for note in alerts:print('复核  '+note,flush=True)

def process(src,output=None,model=False,check_only=False):
    from cad_data import settings
    cfg=settings(CFG)
    if model and check_only:raise ValueError('建模与单独检查不能同时运行。')
    for program in (['AutoCAD','3dsMax'] if model else ['AutoCAD']):
        if not Path(cfg[program]).is_file():raise FileNotFoundError('请检查设置.json 中的程序路径 '+program+' '+cfg[program])
    if src.suffix.lower()!='.dwg' or not src.is_file():raise ValueError('请选择 DWG 文件')
    out=(output or src.parent).resolve()/(src.stem+('_建模_' if model else '_检查_' if check_only else '_待审核_')+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir(parents=True,exist_ok=False)
    print('结果目录',out,flush=True)
    tmp=out/'work'
    tmp.mkdir()
    try:
        print('1/3 读取图纸副本',flush=True)
        shutil.copyfile(src,tmp/'input.dwg')
        cad(tmp,'read')
        raw=tmp/'raw.tsv'
        if check_only:
            from approved import build_reviewed
            print('2/3 检查已保存的轮廓、梯段与接线',flush=True)
            print(build_reviewed(raw,tmp,dict(cfg,check_only=True)),flush=True)
            for name in ('清图报告.txt','清图预览.png','设备点位.csv','梯段清单.csv'):
                if name=='清图预览.png' and not (tmp/name).exists():continue
                (tmp/name).rename(out/name)
            shutil.rmtree(tmp)
            print('3/3 检查完成，未启动 Max。请查看清图报告.txt。',flush=True)
            return out
        if not model:
            from plan import clean
            if any(line.lower().split('\t')[2:3]==['wall_profile'] for line in raw.read_text('utf-8-sig').splitlines()):
                raise ValueError('疑似已经清图。请用原始 DWG 运行 01，已审核底图直接用 02。')
            print('2/3 归层、合并梯段和地面扣洞',flush=True)
            from rf_library import DATA,project
            cfg['_project']=project(src,cfg)
            cfg['_trace']=DATA/'记录'/(out.name+'.jsonl')
            print(clean(raw,tmp,cfg),flush=True)
            print('识别记录',cfg['_trace'],flush=True)
            print('3/3 写入可编辑底图',flush=True)
            (tmp/'work/clean.dat').replace(tmp/'clean.dat')
            cad(tmp,'write')
            verify_copy(tmp)
            (tmp/'clean.dwg').rename(out/'待审核底图.dwg')
            shutil.rmtree(tmp)
            print('请用 CAD 复核并另存 DWG，补齐 KX、tx 等，再用 02 选择审核后的文件。')
            return out
        from approved import build_reviewed
        print('2/3 仅读取审核图中的建模层',flush=True)
        print(build_reviewed(raw,out,cfg),flush=True)
        shutil.rmtree(tmp)
        print('3/3 正在后台生成 Max 模型',flush=True)
        start=subprocess.STARTUPINFO()
        start.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        start.wShowWindow=subprocess.SW_HIDE
        with (out/'Max.log').open('wb') as f:
            proc=subprocess.run([CFG['3dsMax'],'-q','-silent','-mi','-U','MAXScript',ROOT/'后台建模.ms'],cwd=out,
                env=dict(os.environ,WBQ_DESKTOP='1',WBQ_PLAN=str(out/'清图.wbq')),stdout=f,stderr=subprocess.STDOUT,timeout=1200,startupinfo=start)
        native=out/'清图_建模.max'
        fallback=out/'清图_建模.fbx'
        if proc.returncode:raise RuntimeError('Max 异常退出，请核对 Max.log。')
        if native.is_file() and native.stat().st_size>1024:
            result=out/'模型回读.txt'
            if not result.exists():
                raise RuntimeError('Max 已写出，但未通过重新打开检查，请查看模型回读.txt。')
            from quality import verify_max
            verify_max(out)
            print('已生成并回读 '+str(native))
        elif fallback.is_file() and fallback.stat().st_size>1024:
            print('Max 原生保存失败，已输出 FBX。原始参数和方向保存在清图.wbq。')
        else:raise RuntimeError('已生成建模数据，Max 未完成。请检查 Max.log 和建模日志。')
        return out
    except Exception:
        (out/'运行错误.txt').write_text(traceback.format_exc(),'utf-8-sig')
        raise
    finally:
        (tmp/'input.dwg').unlink(missing_ok=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',nargs='*',type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--model',action='store_true')
    mode.add_argument('--check',action='store_true')
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if not args.source:
        from tkinter import Tk,filedialog
        root=Tk()
        root.withdraw()
        args.source=list(map(Path,filedialog.askopenfilenames(title='选已审核并保存的 DWG，确认按当前图层建模' if args.model else '选待检查的审核 DWG，不建模' if args.check else '选择原始单层 DWG，仅生成审核底图',filetypes=[('AutoCAD','*.dwg')])))
        root.destroy()
    errors=0
    for src in args.source:
        try:
            path=process(src.resolve(),args.out,args.model,args.check)
            if not args.out and len(args.source)==1:os.startfile(path)
        except Exception:
            errors+=1
            traceback.print_exc()
    sys.exit(int(errors>0))
