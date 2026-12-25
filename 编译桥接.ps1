$ErrorActionPreference='Stop'
$settings=Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot '设置.json') | ConvertFrom-Json
$cad=Split-Path -Parent $settings.AutoCAD
$fw=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$source=Join-Path $PSScriptRoot 'Bridge.cs'
$out=Join-Path $PSScriptRoot 'Bridge.dll'
& "$fw\csc.exe" /nologo /utf8output /codepage:65001 /target:library /platform:x64 "/r:$cad\acdbmgd.dll" "/r:$cad\accoremgd.dll" "/r:$cad\acmgd.dll" "/r:$fw\WPF\WindowsBase.dll" "/r:$fw\WPF\PresentationCore.dll" "/out:$out" $source (Join-Path $PSScriptRoot "Teach.cs")
if($LASTEXITCODE -ne 0){throw 'Bridge.dll 编译失败'}
