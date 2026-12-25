using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.EditorInput;
using App=Autodesk.AutoCAD.ApplicationServices.Core.Application;
using Ex=System.Exception;
using Process=System.Diagnostics.Process;
using ProcessStartInfo=System.Diagnostics.ProcessStartInfo;

public partial class WbqBridge {
    const string Preview="WBQPRE32";
    const string MarkLayer="RV_MATCH";
    const string TextLayer="RV_SCORE";
    static string Home {get{return Path.GetDirectoryName(typeof(WbqBridge).Assembly.Location);}}
    static string Python {
        get {
            var path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","Python","Python314","python.exe");
            if(!File.Exists(path))throw new FileNotFoundException("找不到 Python 3.14，请检查安装路径",path);
            return path;
        }
    }
    Editor ed;
    Database drawing;
    void Guard(Action command){
        var doc=App.DocumentManager.MdiActiveDocument;
        ed=doc.Editor;drawing=doc.Database;
        var old=CultureInfo.CurrentCulture;
        try{
            System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
            if(!drawing.TileMode)throw new Ex("请切换到模型空间。");
            if(!File.Exists(drawing.Filename))throw new Ex("请先将图纸另存到项目目录。");
            command();
        }catch(Ex e){ed.WriteMessage("\nRF 操作停止  "+e.Message);}
        finally{System.Threading.Thread.CurrentThread.CurrentCulture=old;}
    }
    string Ask(string prompt,string choices,string fallback){
        var opts=new PromptKeywordOptions("\n"+prompt+" ");
        foreach(var word in choices.Split(' '))opts.Keywords.Add(word);
        opts.AllowNone=true;opts.Keywords.Default=fallback;
        var ans=ed.GetKeywords(opts);
        if(ans.Status==PromptStatus.None)return fallback;
        if(ans.Status!=PromptStatus.OK)throw new Ex("已取消");
        return ans.StringResult;
    }
    ObjectId[] SelectIds(string prompt){
        var res=ed.GetSelection(new PromptSelectionOptions{MessageForAdding="\n"+prompt,AllowDuplicates=false});
        if(res.Status!=PromptStatus.OK)throw new Ex("未选中，未写入");
        return res.Value.GetObjectIds();
    }
    [CommandMethod("RFTEACH")]
    public void Teach(){Guard(delegate{
        var batch=new List<string>();
        do{
            string kind=Ask("本次示教类别","TX DXTX OH GF RRU JD KX","TX").ToLowerInvariant();
            bool positive=Ask("正例还是该类别的反例","Positive Negative","Positive")=="Positive";
            var ids=SelectIds("框选一个完整符号，Shift 点选排除杂线，回车完成本组");
            var handles=String.Join(" ",ids.Select(id=>id.Handle.ToString()));
            var pts=new List<string>();
            var names=new string[0];
            if(positive){
                if(kind=="oh")names=new[]{"贯通端一","贯通端二","支路端"};
                else if(kind=="gf")names=new[]{"输入端","输出端一","输出端二"};
                else if(Ask("是否指定接线点","Yes No","No")=="Yes")
                    names=kind=="kx"?new[]{"起点","终点"}:new[]{"有效接线点"};
            }
            foreach(string name in names){
                var res=ed.GetPoint("\n请捕捉 "+name+" ");
                if(res.Status!=PromptStatus.OK)throw new Ex("示教取消，未保存");
                var p=res.Value.TransformBy(ed.CurrentUserCoordinateSystem);
                pts.Add(p.X.ToString("R"));pts.Add(p.Y.ToString("R"));
            }
            string note="";
            if(!positive){
                var text=ed.GetString("\n反例备注，例如 灯具，可回车跳过 ");
                if(text.Status==PromptStatus.Cancel)throw new Ex("示教已取消");
                note=Clean(text.StringResult??"").Replace('|',' ');
            }
            batch.Add(String.Join("|",kind,positive?"+":"-",handles,String.Join(" ",pts),note));
            ed.WriteMessage("\n第 "+batch.Count+" 组 "+kind+" "+(positive?"正例":"负例")+"，所选对象 "+ids.Length+"，端口 "+names.Length);
        }while(Ask("继续框选下一个独立符号","Yes No","No")=="Yes");
        if(Ask("确认将上述 "+batch.Count+" 组样本永久写入当前项目库并扫描全图","Yes No","No")!="Yes")return;
        Render(Scan(batch));
    });}
    [CommandMethod("RFSCAN")]
    public void FindSimilar(){Guard(delegate{Render(Scan(null));});}
    [CommandMethod("RFCLEAR")]
    public void RemovePreview(){Guard(delegate{
        using(var tx=drawing.TransactionManager.StartTransaction()){Clear(tx,null);tx.Commit();}
        ed.Regen();
    });}
    [CommandMethod("RFSAMPLES")]
    public void Manage(){Guard(delegate{
        Process.Start(new ProcessStartInfo(Python,"-E \""+Path.Combine(Home,"rf_library.py")+"\""){
            UseShellExecute=false,WorkingDirectory=Home,CreateNoWindow=true});
    });}
    List<string[]> Scan(List<string> batch){
        var path=Path.Combine(Path.GetTempPath(),"rf32_"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(path);
        var req=new List<string>{drawing.Filename,batch==null?"SCAN":"CONFIRM"};
        if(batch!=null)req.AddRange(batch);
        File.WriteAllLines(Path.Combine(path,"request.txt"),req);
        seq=count=0;
        ed.WriteMessage("\n正在本机解析图元与匹配模板，请稍候…");
        using(sw=new StreamWriter(Path.Combine(path,"raw.tsv"),false,new System.Text.UTF8Encoding(false)))
        using(tr=drawing.TransactionManager.StartTransaction()){
            hasData=((RegAppTable)tr.GetObject(drawing.RegAppTableId,OpenMode.ForRead)).Has("WBQ23");
            sw.WriteLine("UNIT\t"+drawing.Insunits);
            Walk(SymbolUtilityServices.GetBlockModelSpaceId(drawing),Matrix3d.Identity,"0",0,0);
            tr.Commit();sw.WriteLine("END\t"+count);
        }
        var info=new ProcessStartInfo(Python,"-E -X utf8 \""+Path.Combine(Home,"teach.py")+"\" \""+path+"\""){
            UseShellExecute=false,WorkingDirectory=Home,CreateNoWindow=true};
        using(var proc=Process.Start(info)){
            if(!proc.WaitForExit(420000)){proc.Kill();throw new Ex("匹配超时，检查 "+path);}
            if(File.Exists(Path.Combine(path,"saved.txt")))ed.WriteMessage("\n确认样本已保存。");
            if(proc.ExitCode!=0){
                string file=Path.Combine(path,"error.txt");
                throw new Ex((File.Exists(file)?File.ReadAllLines(file).Last():"请检查本机 Python 环境")+" "+path);
            }
        }
        var response=File.ReadAllLines(Path.Combine(path,"reply.txt"));
        ed.WriteMessage("\n识别依据 "+response[0]);
        var result=response.Skip(1).Select(l=>l.Split('|')).ToList();
        foreach(string file in new[]{"raw.tsv","saved.txt","reply.txt","request.txt"}){
            var item=Path.Combine(path,file);
            if(File.Exists(item))File.Delete(item);
        }
        Directory.Delete(path,false);
        return result;
    }
    ObjectId Layer(Transaction tx,string name,short color){
        var lt=(LayerTable)tx.GetObject(drawing.LayerTableId,OpenMode.ForRead);
        if(lt.Has(name)){
            var rec=(LayerTableRecord)tx.GetObject(lt[name],OpenMode.ForRead);
            if(rec.IsLocked||rec.IsOff||rec.IsFrozen)throw new Ex("请先开启、解冻并解锁图层 "+name);
            return lt[name];
        }
        lt.UpgradeOpen();
        var layer=new LayerTableRecord{Name=name,IsPlottable=!name.StartsWith("RV_")};
        layer.Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,color);
        lt.Add(layer);tx.AddNewlyCreatedDBObject(layer,true);
        return layer.ObjectId;
    }
    void Add(Transaction tx,Entity e,string app,string value){
        var apps=(RegAppTable)tx.GetObject(drawing.RegAppTableId,OpenMode.ForRead);
        if(!apps.Has(app)){
            apps.UpgradeOpen();var record=new RegAppTableRecord{Name=app};
            apps.Add(record);tx.AddNewlyCreatedDBObject(record,true);
        }
        var space=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(drawing),OpenMode.ForWrite);
        space.AppendEntity(e);tx.AddNewlyCreatedDBObject(e,true);
        using(var data=new ResultBuffer(new TypedValue(1001,app))){
            for(int j=0;j<value.Length;j+=200)data.Add(new TypedValue(1000,value.Substring(j,Math.Min(200,value.Length-j))));
            e.XData=data;
        }
    }
    string Tag(Entity e){
        if(e==null || !(e.Layer==MarkLayer || e.Layer==TextLayer))return null;
        using(var data=e.GetXDataForApplication(Preview)){
            if(data!=null)foreach(TypedValue v in data)if(v.TypeCode==1000)return (string)v.Value;
        }
        return null;
    }
    void Clear(Transaction tx,HashSet<string> keys){
        var space=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(drawing),OpenMode.ForRead);
        foreach(ObjectId id in space.Cast<ObjectId>().ToArray()){
            var e=tx.GetObject(id,OpenMode.ForRead) as Entity;
            var key=Tag(e);
            if(key!=null && (keys==null || keys.Contains(key))){
                e.UpgradeOpen();e.Erase();
            }
        }
    }
    Polyline Shape(string[] row){
        var pts=row[3].Split(' ').Select(Double.Parse).ToArray();
        var pl=new Polyline();pl.SetDatabaseDefaults(drawing);
        for(int i=0;i<pts.Length;i+=2)pl.AddVertexAt(i/2,new Point2d(pts[i],pts[i+1]),0,0,0);
        pl.Closed=row[1]!="kx";return pl;
    }
    void Render(List<string[]> rows){
        using(var tx=drawing.TransactionManager.StartTransaction()){
            Clear(tx,null);
            var ml=Layer(tx,MarkLayer,3);var tl=Layer(tx,TextLayer,2);
            foreach(var r in rows){
                var pl=Shape(r);var b=pl.GeometricExtents;
                double h=Math.Max(5,Math.Min(220,b.MinPoint.DistanceTo(b.MaxPoint)*.1));
                short color=(short)(r[5]=="1"?30:3);
                pl.LayerId=ml;pl.ColorIndex=color;pl.ConstantWidth=.13*h;
                Add(tx,pl,Preview,r[0]);
                var text=new DBText();text.SetDatabaseDefaults(drawing);
                text.LayerId=tl;text.ColorIndex=color;text.Height=h;
                text.Position=new Point3d(b.MinPoint.X,b.MaxPoint.Y+h*.4,0);
                text.TextString=r[1].ToUpperInvariant()+" "+r[2]+(r[5]=="1"?" ?":"");
                Add(tx,text,Preview,r[0]);
            }
            tx.Commit();
        }
        ed.Regen();ed.WriteMessage("\nRFSCAN "+rows.Count+" 处，选择高亮框或分数执行 RFAPPLY，RFCLEAR 清除预览。");
    }
    [CommandMethod("RFAPPLY")]
    public void ApplySelected(){Guard(delegate{
        var ids=SelectIds("选择要确认的高亮框或分数，可多选，Shift 剔除");
        var chosen=new HashSet<string>();
        using(var tx=drawing.TransactionManager.StartTransaction()){
            foreach(var id in ids){
                var key=Tag(tx.GetObject(id,OpenMode.ForRead) as Entity);
                if(key!=null)chosen.Add(key);
            }
        }
        if(chosen.Count==0)throw new Ex("未选中本工具的预览");
        var rows=Scan(null).Where(r=>chosen.Contains(r[0])).ToList();
        if(rows.Count!=chosen.Count)throw new Ex("图元或判断已变更，请先 RFSCAN 重新审核。");
        string summary=String.Join("  ",rows.GroupBy(r=>r[1]).Select(g=>g.Key+" "+g.Count()));
        if(Ask(summary+"，其中待核 "+rows.Count(r=>r[5]=="1")+" 处，确认生成对应正式层标记并保留原图元","Yes No","No")!="Yes")return;
        using(var tx=drawing.TransactionManager.StartTransaction()){
            foreach(var r in rows){
                var pl=Shape(r);pl.LayerId=Layer(tx,r[1]=="kx"?"KX":r[1],7);
                Add(tx,pl,"WBQ23",r[4]);
            }
            Clear(tx,chosen);
            tx.Commit();
        }
        ed.Regen();ed.WriteMessage("\nRFAPPLY 已写入 "+rows.Count+" 个，未自动保存 DWG。");
    });}
}
