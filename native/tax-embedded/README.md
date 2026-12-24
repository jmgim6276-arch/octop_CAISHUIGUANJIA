# 税参谋内嵌版

从商业仓库根目录运行以下命令。构建使用 Windows 版 Qt 5.9 和 MinGW 5.3 32 位工具链，源码版本须为 build.ps1 校验的税参谋 2.0.0.1219 提交。stage.py 将构建所需的文件复制到独立目录，在副本中接入管家会话和归档入口。独立版的源文件保持不变。

```powershell
& ./native/tax-embedded/build.ps1 -Jobs 2
& ./native/tax-embedded/build.ps1 -Jobs 2 -Check
& ./.venv/Scripts/python.exe -B native/tax-embedded/check.py
```

同一目录内的目标请顺序构建。正式目标默认输出到 `.dev-state/tax-embedded.exe`。指定 `-BuildRoot` 可隔离中间文件与输出，`-Output` 单独覆盖输出路径。测试目标 `tax-embedded-check.exe` 不随产品分发，仅接受本机回环地址。check.py 使用合成账号及只读工资条状态服务，运行股权结构样例，验证原生账号页、可发送与不可发送状态、自动归档、去重和会话隔离，不发送工资条。

## 小窗口与合同模板回归

在独立 PowerShell 会话中使用已暂存的 1219 资源。以下命令把测试程序及社保参数副本放在专用目录。测试窗口使用屏幕外的 Windows 宿主，建议在测试桌面运行。

```powershell
$out = Join-Path $PWD '.dev-state/viewport-qa'
$program = Join-Path $PWD '.dev-state/tax-embedded-bundle/program'
& ./native/tax-embedded/build.ps1 -BuildRoot $out -ViewportCheck
$env:PATH = "$HOME/Qt/5.9/mingw53_32/bin;$HOME/Qt/Tools/mingw530_32/bin;$program;$env:PATH"
$env:QT_PLUGIN_PATH = "$HOME/Qt/5.9/mingw53_32/plugins"
$env:SYY_LIBRARY_PATH = "$program/library"
Copy-Item -LiteralPath "$program/social-contribution" -Destination $out -Recurse -Force
foreach ($dpi in 96,120,144,192) {
    $env:TAX_VIEWPORT_TEST_DPI = "$dpi"
    $process = Start-Process -FilePath "$out/tax-viewport-check.exe" -WorkingDirectory $out -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput "$out/check-$dpi.log"
    if ($process.ExitCode) { throw "Viewport check failed at $dpi DPI" }
}
```

仅该测试目标允许模拟 DPI。它核验五个主入口、报告中心、我的、四个计算器的各标签页、社保和税务参数窗口。合同测试使用离线清单，检查普通资料 1358 条、可填写模板 9 份、权限拒绝、取消和虚构 DOCX 副本回读。模板按内置文件名和摘要验证，填写沿用原版编辑器，其他隐藏项保持隐藏。正式程序不接受测试指令。

安装或暂存完整桌面组件并同步校验摘要后，执行以下命令检查实际窗口嵌入、私有归档目录、云会话拒绝及到期、缩放和关闭。

```powershell
& ./.venv/Scripts/python.exe -B native/tax-embedded/verify.py
```

## 会话和报告

- 管家通过匿名管道发送首次启动参数及后续云会话。账号、设备和云服务地址首次绑定后保持不变。续期不重置本地模块权限。撤销或到期时，原生工资条请求会被取消。本地资料仍受管家进程和会话约束。
- 云端使用短期访问令牌。内嵌程序不读取独立版密码或刷新凭据，不负责登录、续期和退出云端会话。
- 客户与归档目录在启动时绑定。变更客户须重新启动嵌入进程。报告先原子写入独立附件，再写同名 JSON 回执，最后通过标准输出通知管家。管家负责校验、入库、重试和清理。
- 财税体检、发票分析、综合报告与智能算税只交付报告产物。原始发票、空白模板和工资条邮件不作为报告归档。税号取自通过一致性校验的进项购买方或销项销售方，缺失或冲突时留空。
