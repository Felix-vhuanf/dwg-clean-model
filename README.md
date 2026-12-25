# DWG 一键清图与审核后建模 v3.2

用于 Windows 上的 AutoCAD 和 3ds Max。先从原始 DWG 生成审核底图，在 CAD 中核对通信器件、建筑轮廓和馈线，再根据另存的审核图建模。

## 从源码运行

1. 安装 64 位 Python 3.14（含 Tk），运行 `python -m pip install -r requirements.txt`。离线电脑可使用预先准备的本地依赖。
2. 在本机调整 `设置.json` 里的 AutoCAD 2019、3ds Max 2024 和器件库路径。直接运行 MaxScript 时，同时检查 `DWG一键建模_优化.ms` 中的 `WBQ_DEV_DIR`。请勿把本机路径、项目名称或图层映射提交到仓库。
3. 在安装了 AutoCAD 2019 和 .NET Framework 的 Windows 电脑上，进入源码目录，在 PowerShell 运行 `.\编译桥接.ps1` 生成 `Bridge.dll`。脚本读取 `设置.json` 中的 AutoCAD 路径。
4. 执行 `python -m unittest discover -q` 运行合成数据测试。在 AutoCAD 中使用 `NETLOAD` 加载刚编译的 `Bridge.dll` 可启用示教命令。

## 工作流程

- `01_仅生成审核底图.bat` 生成新的待审核图。
- 在 CAD 保存审核结果。仅将人工认可的馈线移入正式 KX 层。`RFTEACH` 管理示教输入，`RFSCAN` 搜索，`RFAPPLY` 批量确认。
- `可选_检查审核图.bat` 检查已保存的图纸。`02_审核后建模.bat` 读取审核图并启动建模。

参阅 [使用说明](使用说明.md)、[CAD 示教与审核](CAD示教与审核.md) 和 [架构与验证](架构与验证.md)。

本仓库只维护源码、内置识别规则、合成测试和文档。项目图纸、个人示教库、识别记录、三维器件库和编译文件均留在本机。`器件特征.json` 为程序随附的通用规则，用户确认的学习记录单独保存在本机 SQLite 数据库中。
