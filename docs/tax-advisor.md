# 财税管家内的税参谋 2.0

## 入口和数据

在「税参谋」中直接操作智能算税、财税体检和发票分析。年薪规划和原来的客户报告链接继续可用。右上角「打开完整税参谋」启动随包安装的原版 Windows 程序。文库、合同、票据批量处理、原版报告导出及工资条等沿用原版界面和授权。完整窗口单独登录，仍使用税参谋在当前 Windows 用户下的账号状态及设置。原版账户、历史报告、客户及文件不自动迁入管家。不要在共享 Windows 登录下将原版窗口交给其他人。

管家页面使用当前登录用户的个人客户档案。试算不写入档案。用户选择客户并点击归档时，服务端重新计算并写入只属于该用户的报告快照。报表和发票还会核对报表主体与客户名称或别名。体检支持同期间一份或两份 XLS、XLSX 或文本 PDF。发票支持进项、销项或两者，输入为 XLS 或 XLSX。每份上限 30 MiB。源文件只在本机分析期间暂存。原始 Qt 引擎可能在程序目录生成 syylog 诊断日志，禁止随安装包分发。

报告中心保留历史年薪和新增的三类本地报告。用户选择专家后可编辑摘要并生成对话草稿，仍需自己发送。财务总监、税务咨询与税审、风险自查、筹划、合同涉税审查、会计准则、一人公司、咨询方案等私有专家可使用三个工具。

- tax_advisor_scenarios 返回场景或参数定义。
- tax_advisor_calculate 调用同一算税引擎，确认后运行。
- tax_advisor_review 按行业等参数在本机进行体检和发票分析，或读取当前客户的报告目录和指定摘要。要求本人执行模式、逐次批准。只读本专家工作区「税参谋」目录下的指定文件。不要将原始报表发给模型。

## 构建 Windows x64 商业包

需要税参谋私仓 tax_consult.app-available 的独立、干净检出，固定提交 8ef6731ec02398dae3fda15bdb3791197ed91491，包含根文件、app 和 tests。原程序资源使用 2.0.0.1208 官方安装根目录中的签名清单和对应 program 目录。两个 helper 使用与原程序相同的 Qt 5.9.0 和 MinGW 5.3 32 位工具链。Windows x64 可运行这些组件。

在商业工作树根目录中运行以下 PowerShell 命令。独立源码可放在 Git 忽略的 .dev-state/tax-source 下。可通过两个脚本的 -Source 指向其他检出位置。

~~~powershell
& .\native\tax-advisor\build.ps1
& .\native\tax-analysis\build.ps1
$env:KXCZ_TAX_ADVISOR_SOURCE = "$env:LOCALAPPDATA\Programs\Caishui\Test\2.0.0.1208"
$env:KXCZ_TAX_ADVISOR_CLI = (Resolve-Path .dev-state\tax-advisor-cli.exe).Path
$env:KXCZ_TAX_ANALYSIS_EXE = (Resolve-Path .dev-state\tax-analysis.exe).Path
uv run --frozen --no-sync python scripts/windows/build_tax_advisor.py --source $env:KXCZ_TAX_ADVISOR_SOURCE --cli $env:KXCZ_TAX_ADVISOR_CLI --analysis $env:KXCZ_TAX_ANALYSIS_EXE --output .dev-state/tax-advisor
uv run --frozen --no-sync python native/tax-advisor/verify.py --cli .dev-state/tax-advisor/program/tax-advisor-cli.exe
~~~

本机开发目录应先为空。正式组包须在同一环境保留三个变量，并使用已有的公司 Windows x64 打包流程。组包只复制原版清单内的程序和资源，另附两个 helper 及摘要，排除用户状态、安装器、更新器和本地日志。未提供这些变量的基础构建不含组件。复用已有便携 ZIP 时也需要验证清单。不要将独立产品源码、二进制、资料库或账号文件提交至财税管家。

## 验收

用原程序 tests/u4-financial-fixture.py 和 tests/u4-invoice-fixtures.py 创建匿名样例，财报参数选制造业、一般纳税人、小微企业、城区。核对财务指标及风险得分、发票金额和税额。期间不符、主体不符、跨账号、未确认和文件缺失时不得保存报告。验证报告与客户关联、专家摘要、下载及原版窗口登录。完整窗口内的联网业务、邮件、账号切换和原版文件导出需要在获准的测试账号下另行验证。
