using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using Ex=System.Exception;

public partial class WbqBridge {
    StreamWriter sw;
    Transaction tr;
    int seq=0, count=0;
    bool hasData;
    string dir;
    static string Clean(string s){return s.Replace('\t',' ').Replace('\r',' ').Replace('\n',' ');}
    void Label(Entity entity,Matrix3d m,int parent,string layer){
        var a=entity as DBText;
        var b=entity as MText;
        if(a==null && b==null)return;
        var def=a as AttributeDefinition;
        if(def!=null && !def.Constant)return;
        var ar=a as AttributeReference;
        if(ar!=null && ar.Invisible)return;
        try{
            var t=Clean(a!=null?a.TextString:b.Text);
            if(String.IsNullOrWhiteSpace(t))return;
            var q=(a!=null?a.Position:b.Location).TransformBy(m);
            double rot=a!=null?a.Rotation:b.Rotation;
            var v=new Vector3d(Math.Cos(rot),Math.Sin(rot),0).TransformBy(m);
            var ht=(a!=null?a.Height:b.TextHeight)*v.Length;
            sw.WriteLine("T\t{0}\t{1}\t{2:R}\t{3:R}\t{4:R}\t{5:R}\t{6}",parent,layer,q.X,q.Y,ht,Math.Atan2(v.Y,v.X),t);
        }catch(Ex err){sw.WriteLine("WARN\t"+layer+"\t"+Clean(err.Message));}
    }
    void Walk(ObjectId block, Matrix3d m,string inherit,int parent,int depth,int blockColor=7,int inheritedLayer=7,string root=null){
        if(depth>30)throw new InvalidDataException("Block recursion limit");
        var table=(BlockTableRecord)tr.GetObject(block,OpenMode.ForRead);
        if(table.IsFromExternalReference){sw.WriteLine("WARN\tXREF\t"+Clean(table.Name));return;}
        foreach(ObjectId id in table){
            if(++count>2000000)throw new InvalidDataException("Too many entities. Select a smaller plan");
            var e=tr.GetObject(id,OpenMode.ForRead) as Entity;
            if(e==null || !e.Visible)continue;
            string owner=root??e.Handle.ToString();
            string layer=Clean(e.Layer=="0"?inherit:e.Layer);
            var lt=(LayerTableRecord)tr.GetObject(e.LayerId,OpenMode.ForRead);
            if(lt.IsOff || lt.IsFrozen){sw.WriteLine("OFF\t"+layer);continue;}
            int layerColor=e.Layer=="0" && parent!=0 ? inheritedLayer : lt.Color.ColorIndex;
            int color=e.ColorIndex==256 ? layerColor : e.ColorIndex==0 ? blockColor : e.ColorIndex;
            var b=e as BlockReference;
            if(b!=null){
                var def=(BlockTableRecord)tr.GetObject(b.IsDynamicBlock?b.DynamicBlockTableRecord:b.BlockTableRecord,OpenMode.ForRead);
                int n=++seq;
                var p=b.Position.TransformBy(m);
                var mx=m*b.BlockTransform;
                var v=Vector3d.XAxis.TransformBy(mx);
                sw.WriteLine("B\t{0}\t{1}\t{2}\t{3}\t{4:R}\t{5:R}\t{6:R}",parent,layer,n,Clean(def.Name),p.X,p.Y,Math.Atan2(v.Y,v.X)*180/Math.PI);
                foreach(ObjectId aid in b.AttributeCollection){
                    var att=tr.GetObject(aid,OpenMode.ForRead) as AttributeReference;
                    if(att!=null && att.Visible)Label(att,m,n,att.Layer=="0"?layer:Clean(att.Layer));
                }
                Walk(b.BlockTableRecord,mx,layer,n,depth+1,color,layerColor,owner);
                continue;
            }
            try{
                var c=e as Curve;
                if(e is DBPoint){
                    var point=((DBPoint)e).Position.TransformBy(m);
                    sw.WriteLine("P\t{0}\t{1}\t{2:R}\t{3:R}",parent,layer,point.X,point.Y);
                }else if(e is DBText || e is MText){Label(e,m,parent,layer);}
                else if(e is Hatch){
                    var ext=e.GeometricExtents; ext.TransformBy(m);
                    sw.WriteLine("H\t{0}\t{1}\t{2:R}\t{3:R}\t{4:R}\t{5:R}",parent,layer,ext.MinPoint.X,ext.MinPoint.Y,ext.MaxPoint.X,ext.MaxPoint.Y);
                } else if(c!=null && !(c is Ray) && !(c is Xline)){
                    var pts=new List<Point3d>();
                    double start=c.StartParam,end=c.EndParam;
                    int steps=(c is Polyline || c is Polyline2d || c is Polyline3d)?(int)Math.Ceiling(end-start):((c is Line)?1:16);
                    if(steps<=0||steps>100000)throw new InvalidDataException("invalid vertex count");
                    Point3d a=c.StartPoint.TransformBy(m);
                    pts.Add(a);
                    for(int j=0;j<steps;j++){
                        double l=start+(end-start)*j/steps,r=start+(end-start)*(j+1)/steps;
                        var z=c.GetPointAtParameter(r).TransformBy(m);
                        if(c is Line || c is Polyline3d)pts.Add(z);
                        else Sample(c,m,l,r,pts[pts.Count-1],z,pts,0);
                    }
                    string extra="";
                    var keyName=layer.ToUpperInvariant();
                    if(hasData && (keyName=="STAIR" || keyName=="ESCALATOR" || keyName=="LT_LANDING" || keyName=="OH" || keyName=="GF" || keyName=="TX" || keyName=="DXTX" || keyName=="RRU" || keyName=="JD" || keyName=="KX")){
                        using(var xd=e.GetXDataForApplication("WBQ23")){
                            if(xd!=null)foreach(TypedValue item in xd)if(item.TypeCode==1000)extra+=(string)item.Value;
                        }
                    }
                    sw.WriteLine("C\t{0}\t{1}\t{2}\t{3}",parent,layer,c.Closed?1:0,String.Join(" ",pts.Select(q=>q.X.ToString("R")+" "+q.Y.ToString("R")))+"\t"+extra+"\t"+color+"\t"+Clean(e.Linetype=="ByLayer"?((LinetypeTableRecord)tr.GetObject(lt.LinetypeObjectId,OpenMode.ForRead)).Name:e.Linetype)+"\t"+(int)(e.LineWeight==LineWeight.ByLayer?lt.LineWeight:e.LineWeight)+"\t"+owner);
                }else sw.WriteLine("SKIP\t"+layer+"\t"+e.GetType().Name);
            }catch(Ex err){
                string note=e.GetType().Name+" "+color;
                try{
                    var line=e as Line;
                    if(line!=null){
                        var aa=line.StartPoint.TransformBy(m);
                        var bb=line.EndPoint.TransformBy(m);
                        note+=" len="+aa.DistanceTo(bb).ToString("0.###");
                        if(aa.DistanceTo(bb)>0.001){
                            sw.WriteLine("C\t{0}\t{1}\t0\t{2:R} {3:R} {4:R} {5:R}\t\t{6}",parent,layer,aa.X,aa.Y,bb.X,bb.Y,color+"\t\t\t"+owner);
                            continue;
                        }
                    }
                }catch(Ex){}
                sw.WriteLine("WARN\t"+layer+"\t"+Clean(err.Message)+"\t"+note);
            }
        }
    }
    void Sample(Curve c,Matrix3d m,double l,double r,Point3d a,Point3d b,List<Point3d> pts,int depth){
        double mid=(l+r)/2;
        var p=c.GetPointAtParameter(mid).TransformBy(m);
        if(depth<11 && p.DistanceTo(a+(b-a)*0.5)>1.0){
            Sample(c,m,l,mid,a,p,pts,depth+1);
            Sample(c,m,mid,r,p,b,pts,depth+1);
        }else pts.Add(b);
    }
    void WriteDwg(){
        bool patch=Environment.GetEnvironmentVariable("WBQMODE")=="floor";
        using(var db=new Database(!patch,true)){
            if(patch){
                db.ReadDwgFile(Path.Combine(dir,"source.dwg"),FileOpenMode.OpenForReadAndAllShare,true,"");
                db.CloseInput(true);
            }
            db.Insunits=UnitsValue.Millimeters;
            using(var tx=db.TransactionManager.StartTransaction()){
                var lt=(LayerTable)tx.GetObject(db.LayerTableId,OpenMode.ForWrite);
                var space=(BlockTableRecord)tx.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
                if(patch){
                    if(!lt.Has("dm") || lt.Has("RV_DM_PREV"))throw new Ex("Check dm / RV_DM_PREV");
                    var backup=new LayerTableRecord(){Name="RV_DM_PREV",IsOff=true};
                    lt.Add(backup);tx.AddNewlyCreatedDBObject(backup,true);
                    foreach(ObjectId id in space){
                        var ent=(Entity)tx.GetObject(id,OpenMode.ForRead);
                        if(ent.LayerId!=lt["dm"])continue;
                        if(!(ent is Curve))throw new Ex("Unexpected dm entity");
                        ent.UpgradeOpen();ent.LayerId=backup.ObjectId;
                    }
                }
                var apps=(RegAppTable)tx.GetObject(db.RegAppTableId,OpenMode.ForWrite);
                if(!apps.Has("WBQ23")){
                    var app=new RegAppTableRecord(){Name="WBQ23"};
                    apps.Add(app);tx.AddNewlyCreatedDBObject(app,true);
                }
                foreach(string key in new[]{"RF_SOURCE","KX","tx","dxtx","oh","gf","rru","jd","dm","STAIR","ESCALATOR","ELEVATOR","COLUMN"}){
                    if(lt.Has(key))continue;
                    var rec=new LayerTableRecord(){Name=key};
                    short color=(short)(key=="gf"||key=="oh"||key=="tx"||key=="dxtx"?7:key=="COLUMN"?6:key=="KX"?1:key=="dm"?4:key=="STAIR"?3:key=="ESCALATOR"?140:key=="ELEVATOR"?5:1);
                    rec.Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,color);
                    lt.Add(rec);tx.AddNewlyCreatedDBObject(rec,true);
                }
                foreach(string line in File.ReadLines(Path.Combine(dir,"clean.dat"))){
                    var fields=line.Split('|');
                    var f=fields[0].Split(' ');
                    string layer=f[0];
                    if(layer=="@OFF"){
                        foreach(string key in f.Skip(1)){
                            if(!key.StartsWith("RV_") || !lt.Has(key))continue;
                            ((LayerTableRecord)tx.GetObject(lt[key],OpenMode.ForWrite)).IsOff=true;
                        }
                        continue;
                    }
                    if(!lt.Has(layer)){
                        var rec=new LayerTableRecord(){Name=layer};
                        short color=(short)(layer=="RV_PORT"?7:layer=="RV_PIN"?4:layer=="RV_KX_BRANCH"?3:layer=="RV_KX_ROUTE"?140:layer=="RV_UNLINKED"?1:layer=="RV_KX_SUGGEST"?6:layer=="RV_GAP"?30:layer=="RV_KX_ORIG"?6:layer=="RV_LINK"||layer=="RV_CHECK"?1:layer=="RV_OTHER"?8:layer=="RV_TRAY"?30:layer=="RV_DEV"?40:layer.StartsWith("RV_")?2:layer=="ELEVATOR"?5:layer=="ESCALATOR"?140:layer=="WALL"||layer=="WALL_PROFILE"?7:layer=="COLUMN"?6:layer=="dm"?4:layer=="STAIR"?3:layer=="KX"?2:1);
                        rec.Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,color);
                        lt.Add(rec);tx.AddNewlyCreatedDBObject(rec,true);
                    }
                    if(f[1]=="P"){
                        var point=new DBPoint(new Point3d(double.Parse(f[2]),double.Parse(f[3]),0));
                        point.LayerId=lt[layer];
                        space.AppendEntity(point);tx.AddNewlyCreatedDBObject(point,true);
                        continue;
                    }
                    if(f[1]=="T"){
                        var txt=new DBText();
                        txt.SetDatabaseDefaults(db);
                        txt.LayerId=lt[layer];
                        txt.Position=new Point3d(double.Parse(f[2]),double.Parse(f[3]),0);
                        txt.Height=Math.Max(0.01,double.Parse(f[4]));
                        txt.Rotation=double.Parse(f[5]);
                        txt.TextString=System.Text.Encoding.UTF8.GetString(Convert.FromBase64String(f[6]));
                        space.AppendEntity(txt);tx.AddNewlyCreatedDBObject(txt,true);
                        continue;
                    }
                    var pl=new Polyline();
                    pl.SetDatabaseDefaults(db);
                    pl.LayerId=lt[layer];
                    for(int k=2;k<f.Length;k+=2)pl.AddVertexAt(pl.NumberOfVertices,new Point2d(double.Parse(f[k]),double.Parse(f[k+1])),0,0,0);
                    pl.Closed=f[1]=="1";
                    space.AppendEntity(pl);tx.AddNewlyCreatedDBObject(pl,true);
                    if(fields.Length==2){
                        var payload=fields[1];
                        using(var xd=new ResultBuffer(new TypedValue(1001,"WBQ23"))){
                            for(int j=0;j<payload.Length;j+=200)
                                xd.Add(new TypedValue(1000,payload.Substring(j,Math.Min(200,payload.Length-j))));
                            pl.XData=xd;
                        }
                    }
                }
                tx.Commit();
            }
            db.UpdateExt(true);
            db.SaveAs(Path.Combine(dir,"clean.dwg"),DwgVersion.Current);
        }
    }
    [CommandMethod("WBQCLEAN")]
    public void Run(){
        dir=Environment.GetEnvironmentVariable("WBQOUT");
        if(String.IsNullOrEmpty(dir))return;
        var old=CultureInfo.CurrentCulture;
        try{
            System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
            if(Environment.GetEnvironmentVariable("WBQMODE")=="write" || Environment.GetEnvironmentVariable("WBQMODE")=="floor") WriteDwg();
            else {
                var db=HostApplicationServices.WorkingDatabase;
                using(sw=new StreamWriter(Path.Combine(dir,"raw.tsv"),false,new System.Text.UTF8Encoding(false)))
                using(tr=db.TransactionManager.StartTransaction()){
                    hasData=((RegAppTable)tr.GetObject(db.RegAppTableId,OpenMode.ForRead)).Has("WBQ23");
                    sw.WriteLine("UNIT\t"+db.Insunits);
                    Walk(SymbolUtilityServices.GetBlockModelSpaceId(db),Matrix3d.Identity,"0",0,0);
                    tr.Commit();
                    sw.WriteLine("END\t"+count);
                }
            }
        }catch(Ex err){File.WriteAllText(Path.Combine(dir,"error.txt"),err.ToString());}
        finally{System.Threading.Thread.CurrentThread.CurrentCulture=old;}
    }
}
