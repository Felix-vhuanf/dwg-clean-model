-- DWG一键建模 · 清图数据版。运行前先用配套清图工具，选择 .wbq。
global WBQ_COLOR_KX   = (color 92 216 199)    -- 馈线：青绿
global WBQ_COLOR_DM   = (color 157 157 241)   -- 地面：淡紫
global WBQ_COLOR_WALL = (color 241 157 228)   -- 墙体(JZ-QT/-1/-2)：粉色
global WBQ_KX_Z       = 6000.0  -- 馈线 Z 高度 mm
global WBQ_KX_THICK   = 25.4    -- 馈线粗细 mm（渲染/视口可见）
global WBQ_KX_SIDES   = 12      -- 馈线截面边数

-- ---- 通信设备布放 ----
global WBQ_DEV_DIR     = @"C:/DWG/Devices/"   -- 干净器件库（每个文件一个器件）
global WBQ_KX_DROP_OVER = 0.0          -- 下弯末端再压入天线顶面多少 mm
global WBQ_DEV_Z_HIGH  = 6000.0        -- 功分器/耦合器/RRU 的 Z
global WBQ_DEV_Z_ANT   = 5500.0        -- 天线 Z
global WBQ_DEV_NEWLAYER = "通信设备"    -- 兜底图层
-- 每种器件布放到哪个图层 + 命名前缀 + 旋转补偿角（度）
-- 底图符号朝向与器件模型默认朝向不一致时，用第 3 项补一个角度
global WBQ_DEV_LAYERS = #( \
	#("天线.max",              "tx", "TX", 0.0), \
	#("板状天线.max",          "tx", "ANT-", 0.0), \
	#("耦合器.max",            "oh", "OH", 90.0), \
	#("功分器.max",            "gf", "GF", 90.0), \
	#("监测主机(方向向上).max", "rru", "RRU", 0.0), \
	#("监测主机(方向向下).max", "rru", "RRU", 0.0), \
	#("放弱电井.max",          "jd", "JD", 0.0) \
)

fn wbqEnsureLayer nm = (
	local l = undefined
	try ( l = LayerManager.getLayerFromName nm ) catch ()
	if l == undefined do (
		try ( l = LayerManager.newLayerFromName nm ) catch ()
	)
	l
)

fn wbqPutToLayer nd nm = (
	local l = wbqEnsureLayer nm
	if l != undefined and nd != undefined do ( try ( l.addNode nd ) catch () )
	l
)

fn wbqDevLayerOf file = (
	local r = WBQ_DEV_NEWLAYER
	for e in WBQ_DEV_LAYERS do ( if e[1] == file do r = e[2] )
	r
)
fn wbqDevPrefixOf file = (
	local r = "DEV"
	for e in WBQ_DEV_LAYERS do ( if e[1] == file do r = e[3] )
	r
)
fn wbqDevRotOf file = (
	local r = 0.0
	for e in WBQ_DEV_LAYERS do ( if e[1] == file do r = e[4] )
	r
)
fn wbqLog s outFile = ( try ( format "%\n" s to:outFile ; flush outFile ) catch () )
fn wbqLayerDevFile seg = (
	if seg == "tx" then "天线.max" \
	else if seg == "dxtx" then "板状天线.max" \
	else if seg == "oh" then "耦合器.max" \
	else if seg == "gf" then "功分器.max" \
	else if seg == "rru" then "监测主机(方向向上).max" \
	else if seg == "jd" then "放弱电井.max" \
	else ""
)
fn wbqDevInnerName file = (
	local r = ""
	if (findString file "功分器") != undefined then r = "GF-1"
	else if (findString file "耦合器") != undefined then r = "OH-1"
	else if (findString file "监测主机") != undefined then r = "RRU"
	else if (findString file "板状天线") != undefined then r = "ZRS-306"
	else if (findString file "天线") != undefined then r = "ZRS-TXQ-001D"
	else if (findString file "弱电井") != undefined then r = "KX-ZD"
	r
)

fn wbqPlaceExact cand lf = (
    local placed=0, skippedLegend=0, skippedDup=0, skippedNoMap=0
	-- 4) 每种器件 merge 一次做模板
	local tmplFiles = #()
	local tmplNodes = #()
	local tmplTM = #()
	local seqs = #()
	local preNames = #()
	local preCounts = #()
	for c in cand do (
		local file = c[3]
		local idx = 0
		for i = 1 to tmplFiles.count do ( if tmplFiles[i] == file do idx = i )
		if idx == 0 do (
			local full = WBQ_DEV_DIR + file
			if (doesFileExist full) then (
				local prior = objects as array
				local ok = false
				try ( ok = mergeMaxFile full #autoRenameDups quiet:true ) catch ( wbqLog ("DEV merge ERR " + file + ": " + (getCurrentException() as string)) lf )
				local tn = undefined
				local want = wbqDevInnerName file
				local added = for o in objects where (findItem prior o)==0 collect o
                for o in added where o.name==want do tn=o
                if tn==undefined and added.count==1 do tn=added[1]
                if tn==undefined do throw ("没有找到器件模板 "+file)
                for o in added where o!=tn do delete o
                tn.isHidden=false
                append tmplFiles file
				append tmplNodes tn
				local tmv = matrix3 1
				try ( tmv = tn.transform ) catch ()
				append tmplTM tmv
				append seqs 0
				wbqLog ("DEV template [" + file + "] node=" + ((if tn != undefined then tn.name else "NONE")) + " merged=" + (ok as string)) lf
			) else (
				wbqLog ("DEV missing file: " + full) lf
			)
		)
	)

	-- 5) 逐个布放
	local lay = undefined
	try (
		lay = LayerManager.getLayerFromName WBQ_DEV_NEWLAYER
		if lay == undefined do lay = LayerManager.newLayerFromName WBQ_DEV_NEWLAYER
	) catch ()
	local placedList = #()
	for c in cand do (
		local file = c[3]
		local idx = 0
		for i = 1 to tmplFiles.count do ( if tmplFiles[i] == file do idx = i )
		if idx > 0 and tmplNodes[idx] != undefined do (
			seqs[idx] += 1
			local tm = tmplNodes[idx]
			local zz = if c[4] == "ant" then WBQ_DEV_Z_ANT else WBQ_DEV_Z_HIGH
			local cp = undefined
			try ( cp = copy tm ) catch ( wbqLog ("DEV copy ERR: " + (getCurrentException() as string)) lf )
			if cp != undefined do (
				-- 方向与底图一致：保留器件库模型自身朝向，再叠加 CAD 块的 Z 旋转
				local ang = 0.0
				if c.count >= 7 do ang = c[7]
				ang += (wbqDevRotOf file)
				cp.pos = [c[1], c[2], zz]
                if (distance cp.pos [c[1],c[2],zz])>0.1 do throw ("器件位置异常 "+file)
				if (abs ang) > 0.0001 do (
					in coordsys local rotate cp (angleaxis ang z_axis)
				)
				-- 按前缀统一编号（TX01/TX02… OH01… GF01…）
				local pre = wbqDevPrefixOf file
				local pi = 0
				for i2 = 1 to preNames.count do ( if preNames[i2] == pre do pi = i2 )
				if pi == 0 do ( append preNames pre ; append preCounts 0 ; pi = preNames.count )
				preCounts[pi] += 1
				local seqNo = preCounts[pi]
				try ( cp.name = pre + (formattedPrint seqNo format:"02d") ) catch ()
				-- 按器件类型放进对应图层（tx / oh / gf / rru / jd）
				local layName = wbqDevLayerOf file
				local l2 = undefined
				try (
					l2 = LayerManager.getLayerFromName layName
					if l2 == undefined do l2 = LayerManager.newLayerFromName layName
					l2.addNode cp
				) catch ()
				try ( wbqLog ("  placed " + cp.name + " pos=[" + (cp.pos.x as string) + "," + (cp.pos.y as string) + "," + (cp.pos.z as string) + "] rotZ=" + (ang as string)) lf ) catch ()
				placed += 1
				append placedList cp
			)
		)
	)

	-- 6) 删除模板与原始 CAD 器件符号
	for tm in tmplNodes do ( if tm != undefined do ( try ( delete tm ) catch () ) )
	

	local layStat = ""
    local printed=#()
	for e in WBQ_DEV_LAYERS do (
		local cnt2 = 0
		for cp in placedList do (
			local ln2 = ""
			try ( ln2 = cp.layer.name ) catch ()
			if ln2 == e[2] do cnt2 += 1
		)
		if cnt2 > 0 and (findItem printed e[2])==0 do layStat += (" " + e[2] + "=" + (cnt2 as string))
        appendIfUnique printed e[2]
	)
	wbqLog ("DEV placed=" + (placed as string) + " types=" + (tmplFiles.count as string) + " byLayer:" + layStat) lf
	#(placed, skippedLegend, skippedDup, skippedNoMap, placedList)
)

-- 只在审核数据指定的唯一 KX 端点下弯。旧数据缺少端点时不做空间猜测。
fn wbqKxDrops kx placedList cand lf = (
    local added=0
    if kx==undefined do return 0
    for i=1 to placedList.count where cand[i][6]!=undefined do (
        local obj=placedList[i]
        local p=cand[i][6]
        local bb=nodeGetBoundingBox obj (matrix3 1)
        local cx=(bb[1].x+bb[2].x)/2.0
        local cy=(bb[1].y+bb[2].y)/2.0
        local tip=[cx,cy,bb[2].z-WBQ_KX_DROP_OVER]
        local elbow=[cx,cy,WBQ_KX_Z]
        local si=addNewSpline kx
        addKnot kx si #corner #line p
        if (distance p elbow)>0.5 do addKnot kx si #corner #line elbow
        if (distance elbow tip)>0.01 do addKnot kx si #corner #line tip
        if (numKnots kx si)<2 do throw ("下弯长度为零 "+obj.name)
        added+=1
    )
    if added>0 do updateShape kx
    format "KX drops added=% totalSplines=%\n" added (numSplines kx) to:lf
    added
)

fn wbqReadRow stream = (
    if eof stream do throw "数据提前结束"
    filterString (readLine stream) " \t\r\n"
)
fn wbqVec stream = (
    local r = wbqReadRow stream
    [(r[1] as float),(r[2] as float),(r[3] as float)]
)
fn wbqImportMesh fs hdr lf = (
    local nm = hdr[2]
    local nv = hdr[3] as integer
    local nf = hdr[4] as integer
    if nv < 3 or nf < 1 or nv > 3000000 or nf > 6000000 do throw "网格尺寸异常"
    local vs = for j=1 to nv collect (wbqVec fs)
    local ff = for j=1 to nf collect (wbqVec fs)
    local obj = mesh vertices:vs faces:ff
    obj.name = nm
    local lay = if (matchPattern nm pattern:"JZ-QT*") then "JZ-QT" else nm
    wbqPutToLayer obj lay
    obj.wirecolor = if nm=="JZ-DM" then WBQ_COLOR_DM else if nm=="JZ-FT-RAIL" or nm=="JZ-LT-RAIL" then (color 74 89 112) else if nm=="JZ-FT-SIDE" then (color 171 215 227) else if nm=="JZ-LT" then (color 112 154 242) else if nm=="JZ-FT" then (color 96 186 205) else if nm=="JZ-DT" then (color 183 153 237) else WBQ_COLOR_WALL
    for k=1 to nf do setFaceSmoothGroup obj k 0
    update obj
    convertToPoly obj
    if (polyOp.getNumFaces obj) < 1 do throw ("空网格 " + nm)
    local bb = nodeGetBoundingBox obj (matrix3 1)
    format "%  verts=% tri=%  min=% max=%\n" nm nv nf bb[1] bb[2] to:lf
    flush lf
    obj
)
fn wbqAssemble fs lf batchMode = (
    local headRow = wbqReadRow fs
    if headRow[1] != "WBQ2" do throw "不是有效的清图数据"
    if headRow[2]=="1" do (
        if batchMode do throw "0 层推测结果仅供复核，已停止自动出模。"
        if not (queryBox "没有专用墙层，这是推测结果。已检查预览并继续生成草稿？") do throw "已取消"
    )
    local countDev = headRow[3] as integer
    WBQ_DEV_DIR = readLine fs
    units.SystemType = #millimeters
    units.SystemScale = 1.0
    units.DisplayType = #metric
    units.MetricType = #millimeters
    local cand = #()
    local kx = undefined
    local finished = false
    while not finished do (
        local row = wbqReadRow fs
        case row[1] of (
            "M": (wbqImportMesh fs row lf)
            "D": (
                local file = wbqLayerDevFile row[2]
                if file=="" do throw "未知设备类型"
                local kind = if row[2]=="tx" or row[2]=="dxtx" then "ant" else "high"
                local dropPoint=undefined
                if row.count>=8 do if row[6]=="DROP" do (
                    if kind!="ant" do throw "只有天线可以下弯"
                    dropPoint=[(row[7] as float),(row[8] as float),WBQ_KX_Z]
                )
                append cand #((row[3] as float),(row[4] as float),file,kind,row[2],dropPoint,(row[5] as float))
            )
            "K": (
                if kx==undefined do kx=SplineShape name:"KX"
                local si = addNewSpline kx
                for i=1 to (row[2] as integer) do (
                    local xy = wbqReadRow fs
                    addKnot kx si #corner #line [(xy[1] as float),(xy[2] as float),WBQ_KX_Z]
                )
            )
            "END": (finished=true)
            default: (throw "无法识别的记录")
        )
    )
    for nm in #("JZ-QT","JZ-QT-1","JZ-QT-2","JZ-DM") do (
        if (getNodeByName nm exact:true)==undefined do throw ("缺少 " + nm)
    )
    if kx!=undefined do (
        updateShape kx
        kx.renderable=true
        kx.displayRenderMesh=true
        kx.thickness=WBQ_KX_THICK
        kx.sides=WBQ_KX_SIDES
        kx.wirecolor=WBQ_COLOR_KX
        wbqPutToLayer kx "JZ-KX"
        format "KX splines=%\n" (numSplines kx) to:lf
    )
    local res=wbqPlaceExact cand lf
    if res[1]!=countDev do throw "器件布放数量不一致，请核对器件库和日志。"
    if kx!=undefined and countDev>0 do wbqKxDrops kx res[5] cand lf
    try (max zoomext sel all) catch ()
    true
)
fn wbqMain = (
    local path = (dotNetClass "System.Environment").GetEnvironmentVariable "WBQ_PLAN"
    local batchMode = (path!=undefined and path!="")
    if not batchMode do path=getOpenFileName caption:"选择 02 审核后建模输出的 .wbq 文件" types:"清图数据 (*.wbq)|*.wbq|"
    if path==undefined do return false
    local base = (getFilenamePath path)+(getFilenameFile path)+"_建模"
    local idx=1
    local tag=base
    while doesFileExist (tag+".fbx") or doesFileExist (tag+".max") or doesFileExist (tag+".log") do (
        idx+=1
        tag=base+"_"+(idx as string)
    )
    local lf = createFile (tag+".log") encoding:#utf8
    local fs=undefined
    local result=false
    local msg=""
    try (
        if objects.count!=0 do throw "请在空场景中运行。当前场景已保留。"
        fs=openFile path mode:"rt" encoding:#utf8
        if fs==undefined do throw "无法读取建模数据"
        with undo off with redraw off (wbqAssemble fs lf batchMode)
        local saved=false
        try (saved = saveMaxFile (tag+".max") quiet:true) catch (wbqLog (getCurrentException() as string) lf)
        if saved==true and doesFileExist (tag+".max") then (
            msg="已保存 "+tag+".max"
        ) else (
            wbqLog "Max 原生保存失败，转存 FBX" lf
            local feeder=getNodeByName "KX" exact:true
            if feeder!=undefined do convertToMesh feeder
            local ok=exportFile (tag+".fbx") #noPrompt using:FBXEXP
            if not (doesFileExist (tag+".fbx")) do throw "保存 MAX 和 FBX 都失败"
            msg="原生 MAX 未保存，已导出 "+tag+".fbx"
        )
        result=true
    ) catch (
        msg="未保存模型  "+(getCurrentException() as string)
    )
    if fs!=undefined do close fs
    wbqLog msg lf
    close lf
    if not batchMode do messageBox msg title:"一键建模"
    result
)
wbqMain()
