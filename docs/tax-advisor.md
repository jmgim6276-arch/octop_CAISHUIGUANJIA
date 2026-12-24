# 财税管家内的税参谋 2.0

## 入口和数据

在带有新版组件的 Windows 财税管家客户端进入「税参谋」，默认显示「完整税参谋」。使用管家登录，无需再次输入税参谋账号。上方「客户与专家」保留管家客户档案、专家解读、年薪规划和历史报告。两种视图之间切换会保留原生工作区。离开税参谋页面、刷新或退出登录会结束该工作区，未保存的表单会丢失。网页浏览器及外部服务器模式只提供管家视图。

内嵌版基于税参谋 2.0.0.1219 候选源码。它沿用原生智能算税、财税体检、票据处理、文库、合同下载、报告中心及本机导出界面。原生窗口以 Windows 子窗口形式附着到管家主窗口。选文件、打印等操作可显示系统对话框。独立版的安装、账户记忆、更新服务及历史资料保持原样，原生工作区文件不会自动写入管家客户档案。原版账号管理、云端工资条发送等服务要求原系统的云端授权，当前没有两端会话交换接口。内嵌版不读取独立版令牌，也不将管家凭据提交给这些服务。

## 会话和窗口

桌面主进程只向自行启动的本机后端传递宿主 PID、主窗口句柄和临时密钥。仅匹配本机管家来源的顶层 WebView 可获得宿主密钥。每次挂载、改变显示区域、心跳和关闭都经过管家用户认证、回环和宿主校验。请求只携带视图编号、序号和相对位置，客户端不能指定任意窗口、可执行文件、授权模块或用户身份。后端只通过匿名管道授予当前用户本地模块使用权，原生进程检查宿主 HWND 和 PID，管道中断或心跳过期时退出。没有独立启动入口。

## 客户与专家

管家页面使用当前登录用户的个人客户档案。试算不写入档案。用户选择客户并点击归档时，服务端重新计算并写入只属于该用户的报告快照。报表和发票还会核对报表主体与客户名称或别名。体检支持同期间一份或两份 XLS、XLSX 或文本 PDF。发票支持进项、销项或两者，输入为 XLS 或 XLSX。每份上限 30 MiB。源文件只在本机分析期间暂存。原始 Qt 引擎可能在程序目录生成 syylog 诊断日志，禁止随安装包分发。

报告中心保留历史年薪和新增的三类本地报告。用户选择专家后可编辑摘要并生成对话草稿，仍需自己发送。财务总监、税务咨询与税审、风险自查、筹划、合同涉税审查、会计准则、一人公司、咨询方案等私有专家可使用三个工具。

- tax_advisor_scenarios 返回场景或参数定义。
- tax_advisor_calculate 调用同一算税引擎，确认后运行。
- tax_advisor_review 按行业等参数在本机进行体检和发票分析，或读取当前客户的报告目录和指定摘要。要求本人执行模式、逐次批准。只读本专家工作区「税参谋」目录下的指定文件。不要将原始报表发给模型。

## 构建 Windows x64 商业包

税参谋私仓 tax_consult.app-available 固定为 ecef32cac72400e46f24c85cf405b12fd9231444，即 checkpoint/20261219-word-account-1219。请将干净检出放在 .dev-state/tax-current，包含根文件、app、tests、scripts、packaging、pdf-parser、excel-parser。只从原 2.0.0.1208 已校验安装清单复用基础依赖及未变更的素材，禁止打入旧启动界面、旧解析器和账号文件。新界面与两个助手使用 Qt 5.9 / MinGW 5.3 32 位编译。新版工作进程和运行库需要 Windows x64。

~~~powershell
& .\native\tax-advisor\build.ps1
& .\native\tax-analysis\build.ps1
& .\native\tax-analysis\build-excel.ps1
& .\native\tax-embedded\build.ps1
~~~

准备新版运行库和素材目录 .dev-state/tax-embedded-overlay。首次构建使用 -Fetch 获取锁定依赖。Excel 构建需要 Rust GNU 工具链及 MinGW 8.1 64 位。组包时使用全部五个变量。

~~~powershell
$env:KXCZ_TAX_ADVISOR_SOURCE = "$env:LOCALAPPDATA\Programs\Caishui\Test\2.0.0.1208"
& .\native\tax-embedded\build-word.ps1 -BaseInstallation $env:KXCZ_TAX_ADVISOR_SOURCE -Fetch
$env:KXCZ_TAX_ADVISOR_CLI = (Resolve-Path .dev-state\tax-advisor-cli.exe).Path
$env:KXCZ_TAX_ANALYSIS_EXE = (Resolve-Path .dev-state\tax-analysis.exe).Path
$env:KXCZ_TAX_EMBEDDED_EXE = (Resolve-Path .dev-state\tax-embedded.exe).Path
$env:KXCZ_TAX_ADVISOR_OVERLAY = (Resolve-Path .dev-state\tax-embedded-overlay).Path
uv run --frozen --no-sync python scripts/windows/build_tax_advisor.py --source $env:KXCZ_TAX_ADVISOR_SOURCE --cli $env:KXCZ_TAX_ADVISOR_CLI --analysis $env:KXCZ_TAX_ANALYSIS_EXE --embedded $env:KXCZ_TAX_EMBEDDED_EXE --overlay $env:KXCZ_TAX_ADVISOR_OVERLAY --output .dev-state/tax-embedded-bundle
uv run --frozen --no-sync python native/tax-advisor/verify.py --cli .dev-state/tax-embedded-bundle/program/tax-advisor-cli.exe --source .dev-state/tax-current
uv run --frozen --no-sync python native/tax-embedded/verify.py
~~~

开发输出目录应不存在。使用同一环境运行公司 Windows x64 打包流程，正式包的组件目录为 tax-advisor。未配置五个变量的基础构建不含该组件。禁止提交独立产品源码、二进制、资料库或账号文件。

## 验收

在真实 Wails 客户端打开税参谋，检查主程序和子窗口归属、登录次数、切换客户视图、缩放、关闭和重新登录。核对没有原版登录框、独立主窗口或其他用户遗留表单。确认普通浏览器和远程请求无法控制本地窗口。使用 tests/u4-financial-fixture.py 和 tests/u4-invoice-fixtures.py 生成匿名样例，核对解析、报告归档、下载、权限与专家确认。正式发版前还需独立完成原版历史回归和安装器验收。
