-- 只在 run.py 单独启动的新实例中执行。既有交互场景不触发重置或退出。
(
    local env=dotNetClass "System.Environment"
    local path=env.GetEnvironmentVariable "WBQ_PLAN"
    local launched=env.GetEnvironmentVariable "WBQ_DESKTOP"
    if launched=="1" and path!=undefined and objects.count==0 do (
        local lf=createFile ((getFilenamePath path)+"模型回读.txt") encoding:#utf8
        try (
            local scriptDir=getFilenamePath (getSourceFileName())
            fileIn (scriptDir+"DWG一键建模_优化.ms")
            local outFile=(getFilenamePath path)+(getFilenameFile path)+"_建模.max"
            local expected=for o in objects collect #(o.name,o.pos)
            if not (doesFileExist outFile) do throw "未生成原生文件，请查看建模日志。"
            if expected.count<4 do throw "模型对象数量异常"
            if not (loadMaxFile outFile quiet:true) do throw "文件重开失败"
            if expected.count!=objects.count do throw "对象数量不一致"
            for pair in expected do (
                local node=getNodeByName pair[1] exact:true
                if node==undefined do throw ("缺少对象 "+pair[1])
                if (distance node.pos pair[2])>0.1 do throw ("位置变化 "+node.name)
                format "%   %   %   %\n" node.name node.layer.name node.pos (nodeGetBoundingBox node (matrix3 1)) to:lf
            )
            local slab=getNodeByName "JZ-DM" exact:true
            local bounds=nodeGetBoundingBox slab (matrix3 1)
            local h=bounds[2].z-bounds[1].z
            local m=snapshotAsMesh slab
            local areaSum=0.0
            for i=1 to m.numfaces do (
                local tri=getFace m i
                local a=getVert m (tri.x as integer)
                local b=getVert m (tri.y as integer)
                local c=getVert m (tri.z as integer)
                if a.z>=bounds[2].z-0.001 and b.z>=bounds[2].z-0.001 and c.z>=bounds[2].z-0.001 do (
                    areaSum+=((cross (b-a) (c-a)).z / 2000000.0)
                )
            )
            local kx=getNodeByName "KX" exact:true
            local paths=if kx==undefined then 0 else (numSplines kx)
            format "FLOOR % % %\n" areaSum h paths to:lf
            format "PASS %\n" objects.count to:lf
        ) catch (format "ERROR %\n" (getCurrentException()) to:lf)
        close lf
        quitMax #noPrompt
    )
)
