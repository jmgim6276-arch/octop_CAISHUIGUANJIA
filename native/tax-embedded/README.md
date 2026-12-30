# 税参谋内嵌版

正式基线为税参谋 2.0.0.1220，源码提交 `ba24bf33dd6db5b72026f1fadde2075c522b769a`。使用 Windows Qt 5.9、MinGW 5.3 32 位工具链。原版源码保持只读，stage.py 仅在构建目录的副本中接入管家会话、内容、归档和窗口适配。测试程序与交付程序分开链接。

## 构建

在商业仓库根目录的独立 PowerShell 会话运行。$source 指向上述提交的干净源码，$program 指向 **已验签并校验的 1220 官方资源**，按本机实际位置设置。不要混用旧版的 Qt 运行库、文库、表格解析器或脚本。一个构建目录内的目标顺序执行。

```powershell
$source = Join-Path $PWD '.dev-state/tax-current-1220'
$program = Join-Path $env:KXCZ_TAX_ADVISOR_SOURCE 'versions/stable-1220/program'
$out = Join-Path $PWD '.dev-state/native-1220'
$build = @{ Source=$source; BuildRoot=$out; Jobs=1 }
& ./native/tax-embedded/build.ps1 @build -WorkspaceCheck
& ./native/tax-embedded/build.ps1 @build -Check
& ./native/tax-embedded/build.ps1 @build -ViewportCheck
& ./native/tax-embedded/build.ps1 @build
```

`-BuildRoot` 隔离中间文件与输出，`-Output` 可指定其他输出文件。正式目标为 `tax-embedded.exe`，由管家会话启动。测试入口均不进入正式目标。

## 账号与内容

“我的”保留原版反馈、计数、客服、文件选择和版本操作。账号管理、检查更新、刷新状态与退出确认只向管家发送白名单动作。管家负责登录、续期和退出，内嵌端不持有独立密码、刷新凭证或跨会话授权。

- 原有 `cloud.access_token` 只供原账号和工资条上下文使用。
- 可选 `cloud.workspace` 内的 `content_token` 与 `feedback_token` 分别用于同源资料读取和意见提交。`expires_at` 为 Unix 秒。未授权按随包资料运行，反馈保留在当前编辑框。
- 下载核对清单、路径、大小、摘要及格式。新资料在未操作的工作区自动载入。已有输入时，从“我的”确认应用，先保存要保留的结果。撤权或会话结束后不再复用云端快照。
- 合同下载按原版清单展示发布的合同。清单包含合同记录时，撤回或过期的条目不会被本地模板替代。没有合同记录且允许使用随包资料时，只把通过业务定义和文件摘要校验的九份模板列入「原版模板 → 原版合同与报表模板」及全部资料，填写后可另存工作副本。不会直接交给系统编辑器或导出随包原件。
- 底栏显示「当前版本 2.0」。悬浮或复制可查看税参谋完整版本，检查更新由财税管家处理。
- 计算结果按管家传入的客户标识和私有归档目录交付，保持原件保护与去重。输入文件、空白模板及邮件预览不归档。

## 本机验收

仅用合成数据与回环服务。使用独立测试桌面以隔离文件选择、窗口和测试配置。

```powershell
$env:PATH = "$program;$env:PATH"
$env:QT_PLUGIN_PATH = $program
$env:SYY_LIBRARY_PATH = "$program/library"
foreach ($item in 'social-contribution','account-images','deduction-items','minimum-wage','pension-data','templates','pdfium.dll','excel-parser.exe') {
    Copy-Item -LiteralPath "$program/$item" -Destination $out -Recurse -Force
}
& ./.venv/Scripts/python.exe -B native/tax-embedded/check.py --exe "$out/tax-embedded-check.exe"
& ./.venv/Scripts/python.exe -B native/tax-embedded/workspacecheck.py --exe "$out/tax-embedded-workspace-check.exe"
foreach ($dpi in 96,120,144,192) {
    $env:TAX_VIEWPORT_TEST_DPI = "$dpi"
    $process = Start-Process -FilePath "$out/tax-viewport-check.exe" -WorkingDirectory $out -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput "$out/check-$dpi.log"
    if ($process.ExitCode) { throw "Viewport check failed at $dpi DPI" }
}
```

`check.py` 检查工资条权限、原生报告归档、去重和会话隔离，不发送工资条。`workspacecheck.py` 检查授权分离、草稿、提交结果和内容拒绝情况。窗口目标先确认与 1220 独立版一致的「我的」首屏，再检查切回管家不重置页面、宿主最大化和还原时按内嵌区域的逻辑尺寸缩放，以及小窗口按钮可达性、弹窗、中文打开与保存、9 份合同模板和切换分类时的搜索清空。144 DPI 或未指定 DPI 时还检查主模块子页面。需要留存合成页面截图时，仅在专用测试目录设置 `TAX_VIEWPORT_CAPTURE=1`。

完整组件按管家打包脚本暂存后运行 `./.venv/Scripts/python.exe -B native/tax-embedded/verify.py`，验证正式程序的原生父窗口、会话拒绝和过期、缩放、隐藏及关闭。

## 客户与归档

账号、设备和云端来源首次确认后保持不变。续签不扩大本地模块权限。撤销或到期时会取消工资条请求。客户和归档目录在启动时绑定，切换客户要重新启动内嵌进程。报告先原子写入独立附件，再写同名 JSON 回执，经标准输出通知管家校验、入库和重试。税号来自已通过一致性校验的进项购买方或销项销售方，缺失或冲突时留空。
