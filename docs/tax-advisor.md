# 财税管家内的税参谋 2.0

## 入口和数据

在带有新版组件的 Windows 财税管家客户端进入「税参谋」，默认显示「完整税参谋」。使用管家登录，无需再次输入税参谋账号。上方「客户与专家」保留管家客户档案、专家解读、年薪规划和历史报告。两种视图之间切换会保留原生工作区。离开税参谋页面、刷新或退出登录会结束该工作区，未保存的表单会丢失。网页浏览器及外部服务器模式只提供管家视图。

内嵌版基于税参谋 2.0.0.1219 候选源码。它沿用原生智能算税、财税体检、票据处理、文库、合同下载、报告中心及本机导出界面。原生窗口以 Windows 子窗口形式附着到管家主窗口。选文件、打印等操作可显示系统对话框。独立版的安装、账户记忆、更新服务及历史资料保持原样。

## 一次登录与云端工资条

管家用户登录一次即可进入税参谋。已绑定并开通权益的用户可在「我的」查看税参谋账号，在「票据处理」使用云端工资条。发送前仍需用户在原页检查收件人并主动确认。账号管理、改密和解绑保留在各自的管理端。内嵌版不会读取独立版的凭据。纯本地账号、云端未配置或未绑定时，界面显示原因，本地工作和归档仍然可用。

### 服务端配置

1. 在税参谋私有账号服务 caishui-suiyue 安装本轮账号服务代码。依照该仓说明执行数据库迁移，配置 SYY_GUANJIA_SSO_KEY_HEX。它是两台服务专用的 32 字节随机密钥，以 64 位十六进制保存。正式站点使用 HTTPS。工资条的投递适配器、发件授权和设备限额继续由税参谋管理。
2. 在管家公司后台的服务账号专属目录配置一个只读 JSON 文件。origin 字段填写税参谋账号服务的 HTTPS 根地址，不加 /api 或查询串。secret 字段为同一密钥的十六进制文本。通过 KXCZ_TAX_ADVISOR_SSO_FILE 指向该文件。不得放入桌面构建、源仓、截图、日志或前端配置。缺失配置时后台拒绝换取云端权限。
3. 在管家公司账号后台选定成员并复制「税参谋绑定编号」。税参谋超级管理员在 /admin/accounts/guanjiabinding/ 选择已有的 CustomerAccess。绑定标识由管家公司账号的 account_id、一个英文冒号及该人的 member_id 顺序拼接，两个 ID 均为大写 ULID。核对公司、成员与账号的真实归属后再绑定。姓名、邮箱、手机和客户档案编号都不能代替该标识。成员转入另一公司后须重新核对绑定。停用时先撤销绑定。
4. 先用隔离账号验证，再启用真实账号。检查 /api/company-auth/tax-advisor 能通过公司设备凭证访问、/api/v2/sso/exchange 仅接受已签名的短时断言、/api/v2/payroll-mail/status 返回正确权益。禁止将请求或响应正文写入访问日志。回退时先停用管家后台配置与绑定，再回退程序，保留客户档案和历史记录。

换取权限时，公司后台重新核对在线会话、成员、公司、设备及订阅。断言最长有效 60 秒，只能使用一次。税参谋检查预绑定、独立权益及设备数量，签发最长 15 分钟且受两端到期时间限制的短期凭证。仅授权账号读取与工资条。桌面后端重新校验窗口归属，通过匿名管道更新原生页，不把短期凭证交给浏览器。正常关闭时尝试撤销，离线或异常终止时凭证到期失效。有效期内由当前管家会话续期，没有独立刷新凭证。

## 报告自动归档

「完整税参谋」默认按报告主体匹配当前登录用户的客户档案。可在顶栏先选客户，适用于没有公司信息的算税报告。变更归档客户会重新打开工作区，请先保存原表单。仅当识别号、企业全称或档案别名能一致确定客户时自动关联。缺少主体且未选客户、同名、标识不一致或原客户失效时，报告出现在「客户与专家 → 报告中心 → 全部客户」的待确认列表。核对后选择客户确认，明确冲突需先修正档案。可从报告中心下载原件。

只收取本轮已生成的结果文件，不批量扫描用户目录或迁入独立版历史资料。原生组件先向本人专属的暂存目录写入文件和收据，再通知管家。单份文件上限 64 MiB。同一归档内容重复通知不会产生重复记录。写入客户库失败时保留收据，下次打开原生工作区会重试。若文件超限或暂存失败，请保管本机原件。导入模板、工资条邮件与原始上传文件不作为报告归档。

## 会话和窗口

桌面主进程只向自行启动的本机后端传递宿主 PID、主窗口句柄和临时密钥。仅匹配本机管家来源的顶层 WebView 可获得宿主密钥。每次挂载、改变显示区域、心跳和关闭都经过管家用户认证、回环和宿主校验。请求只携带视图编号、序号和相对位置，客户端不能指定任意窗口、可执行文件、授权模块或用户身份。后端只通过匿名管道授予当前用户本地模块使用权，原生进程检查宿主 HWND 和 PID，管道中断或心跳过期时退出。没有独立启动入口。

## 客户与专家

「客户与专家」的智能算税、财税体检和发票分析选中客户后，在用户确认计算或分析时自动保存报告。匿名试算不写入档案。报表和发票还会核对报表主体与客户名称或别名。年薪规划沿用原有归档规则。体检支持同期间一份或两份 XLS、XLSX 或文本 PDF。发票支持进项、销项或两者，输入为 XLS 或 XLSX。每份上限 30 MiB。源文件只在本机分析期间暂存。原始 Qt 引擎可能在程序目录生成 syylog 诊断日志，禁止随安装包分发。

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

使用独立测试入口可在本机检查账号页、工资条状态、计算、自动归档事件和过期处理。这个入口仅允许回环地址，不能打入正式安装包。

~~~powershell
& .\native\tax-embedded\build.ps1 -Check
uv run --frozen --no-sync python native/tax-embedded/check.py
uv run --frozen --no-sync pytest tests/unit/test_tax_advisor_cloud.py tests/unit/test_native_report_archive.py tests/unit/test_tax_advisor.py
~~~

在真实 Wails 客户端打开税参谋，检查主程序和子窗口归属、登录次数、切换客户视图、缩放、关闭和重新登录。核对没有原版登录框、独立主窗口或其他用户遗留表单。确认普通浏览器和远程请求无法控制本地窗口。使用 tests/u4-financial-fixture.py 和 tests/u4-invoice-fixtures.py 生成匿名样例，核对解析、报告归档、下载、权限与专家确认。正式发版前还需独立完成原版历史回归和安装器验收。
