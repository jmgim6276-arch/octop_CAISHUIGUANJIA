# 财税管家 Windows 独立开发环境

这是凯旋创智基于 Octop 的独立开发仓库。本文是启动、隔离和开发状态的现役入口；产品约定见 [PRODUCT.md](PRODUCT.md)，模型交付设计见 [公司模型接入](docs/company-models.md)。

2026-11-12 当前状态：正式账号服务已部署程序更新后台，代码提交 `6f2a253d`，并保留自行注册、24 小时试用、按主账号登录名开通及仅总管理员进入网页后台的规则。运营入口为 <https://csgj.uf-tree.com/company-accounts>；程序包可试点、正式发布或撤回。模型仍由客户自行配置。Windows 1.0.3 权限修复测试包已交付本机目录，未签名，客户原报错电脑及全新电脑的现场结果仍需独立记录。后台部署不等于已向所有客户发放安装包；正式产物、备份与验收边界见 [软件账号服务](docs/software-accounts.md#程序更新后台部署凭证2026-11-12)。下文旧日期记录不代表当前线上版本。

2026-11-09 最新交付：客户自行配置模型；公司管理软件账号，每个付费客户 1 个主账号加最多 3 个独立成员，共用软件有效期，每次启动必须联网验证。独立公司账号服务及客户登录桥接已实现；阿里云宝塔账号后台 <https://csgj.uf-tree.com/company-accounts> 已部署并通过公网 TLS/登录检查，Linux 29 项定向验收通过。当前开发版保持 `local` 模式及原有专家/数据，未切换为公司登录；正式客户安装包、完整 Linux CI 与发布门禁仍待完成。使用及验证见 [软件账号服务](docs/software-accounts.md)。公司模型网关、共享模型额度和年费赠送模型额度退出当前范围；下文旧基线中的相关待办以本段为准。

## 当前源码、运行与发布状态（2026-11-09）

2026-11-10 接续：用户授权后，正式账号服务已切换到已验收的 `e23cdf17`，并发布首个正式内容 `2026.11.11`（20 包、66 技能、17 专家）。正式地址、公钥和签名内容的客户端输入已核对；`0096bdf5` 候选的 Windows 品牌、版本属性、包文件、首次启动及独立用户级安装卸载通过，但真实空白客户端登录暴露公开翻译接口被初始化门禁拦截的问题，该候选已标记不供分发。本轮补齐首次公司登录的公开翻译接口，后续完整门禁及重建结果另行记录。公司暂无代码签名证书，签名和正式客户安装器仍待完成。完整 Linux 检查、正式切换和安装器验证统一见 [内容服务部署验证](docs/content-deployment-validation.md)。下表保留 11 月 9 日的历史交付快照，不覆盖本段最新状态。

同日技能内置接续：`4e835bb5` 已通过原 Windows 门禁（Python 5,225 通过、229 跳过），其正式输入候选首次公司登录、20 个包、17 位专家和本机内容版本核对通过。但该签名内容中的通用助手只声明 1 项技能；模型未配置时技能列表又依赖运行中的专家，页面会显示空列表。用户要求先内置全部技能，本次客户端将 `kxcz-general-assistant` 自动装入签名版本中的全部公司技能（当前 66 项），专业专家保留原组合；既有客户在下一次成功登录时补齐一次，个人修改、删除和禁用仍保留。安装列表可在没有模型时读取，业务对话仍需客户配置模型。本次源码和重新构建的验收以独立记录为准，旧候选不代表该新要求已完成。

本节是跨任务交接的状态入口；各功能文档保留其具体操作和历史验收。提交、远端 CI、独立部署与客户安装包分别核对，不能互相代替。

| 事实面 | 当前证据与边界 |
| --- | --- |
| 公司源码 | 公司分支 `codex/windows-dev` 的内容交付提交为 `663e2fef7896ca8ba80d65c6ec1a50ac1b845028`，已推送至 [PR #1](https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA/pull/1)，目标 `develop`，OPEN，未合并。包含签名发布、内容跟随更新、备份、随包首次安装及客户端反馈；后续复制说明修正另有记录。 |
| 冻结快照检查 | `663e2fef` 通过原 Windows 提交钩子：Python 5161 passed、226 skipped、9 条依赖警告；Ruff、格式、Mypy（636 个源文件）、Go 测试/编译、TypeScript/Vite/PWA 构建通过。从该提交树独立导出后另跑 119 项内容交付专项通过，避免借用未提交的 Linux 适配。启动反馈与更新抽屉另有 10 项前端测试通过，不表示全量前端套件通过。 |
| 共享工作区 | 仍有账号 Linux 路径修复及客户模块相关未提交变更，保留给对应任务；公司内容跟随更新与随包安装已进入 `663e2fef`。工作树门禁、独立提交树专项和部署候选分别记录，不能将结果继承给之后所有修改。 |
| 当前本机 | 本次只读复核：`8088/8089` 健康接口、`5174/experts` 与 API 代理均 HTTP 200；开发后端仍运行 17 位专家，原安装版保持独立。本次未重启服务、迁移数据或重新进行模型业务测试。 |
| 公司账号后台 | <https://csgj.uf-tree.com/company-accounts> 页面及健康接口 HTTP 200，健康响应为 `authority`，未登录 `/api/auth/me` 返回 401。已部署冻结 wheel 候选 `20261109-eca34ea02e35`，不是 PR HEAD 的直接部署；Linux 29 项定向及安装文件哈希凭证见 [软件账号服务](docs/software-accounts.md)。 |
| 公司内容与客户发行 | 三个独立应用安装及真实便携测试 ZIP 的首次登录、17 位专家和 7624 个工作区文件核对通过。ZIP 仅连接本机 QA，不可分发客户，且早于新增客户端提示；公司内容更新尚未部署，正式信任公钥、重新打包、桌面安装器、签名、全新 Windows 用户与真实设备试点仍待完成。具体状态见 [公司内容更新](docs/company-content-updates.md)。 |
| 远端门禁 | `663e2fef` 的 [Actions 检查](https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA/actions/runs/42626990328/job/129193184922) 因 GitHub 账户付款或 Actions 支出额度限制未启动，执行步骤数为 0，不能写成代码测试失败或 CI 通过。旧 Linux 路径失败已由独立候选在目标 Linux 修复并通过定向测试；修复尚未进入本业务快照，完整 Linux CI 仍待重跑。 |

早期业务快照的逐文件审计位于忽略目录 `.dev-state/publish-20261109/publication.json`，知识收尾盘点位于 `.dev-state/neat-20261109/`。内容交付的最新提交、独立导出树及云端未启动证据位于 `.dev-state/content-platform-20261109/content-delivery-commit-verified.json`、`staged-candidate-tests.log` 和 `content-delivery-ci.json`。这些回执不进入客户安装包。

## 启动、首次登录与程序更新（2026-11-12）

同日客户现场接续：旧运行环境的首次登录在验证 `company-content-client/cache/releases/2026.11.11/source` 时出现 `PermissionError: [WinError 5]`。本机普通权限读取管理员安装的公共版本同样失败。Windows 的 `tempfile.mkdtemp()` 会创建受保护的 `0700` ACL，暂存内容移动后仍携带该权限；管理员安装时的 OWNER RIGHTS 不保证普通用户可读。内容暂存现改为在目标存储内用独占随机目录继承父目录权限，POSIX 保留原私有临时目录语义，不额外授予任何主体权限。真实 Windows ACL 回归先失败、修正后通过，内容存储与预安装 7 项测试通过。先前 `guard-r4` 安装包不应继续分发；重新打包和客户现场复验分别记录，不能用本机原有用户可登录代替普通用户的首次登录验收。此问题与 NSIS 无法覆盖运行中的 `KXCZ.exe` 分开排查，不要求客户长期以管理员身份运行软件。

本轮按用户确认实现 Windows 安装时准备运行环境、公司内容复用和后台发放程序更新。**公司默认模型接入暂缓**，没有变更已有模型服务、Key 或个人模型配置。Windows 安装验收结果如下；程序更新后台已于同日经用户授权部署到正式账号服务，部署与公网验收凭证见 [软件账号服务](docs/software-accounts.md#程序更新后台部署凭证2026-11-12)。后台部署不表示已向所有客户发放新安装器。

- Windows 安装器将运行 ZIP 与原生外壳分开打包，安装时提取、准备公共公司内容并记录运行文件清单；快捷方式在准备成功后创建。日常启动复用安装目录的匹配版本，避免首次点击再解压四万多个依赖文件。构建使用 ZIP 的 SHA-256 标记，不能仅凭软件版本复用旧代码。普通用户的数据库不在安装阶段创建。
- 公司已验证技能的原文保留在公共版本目录。每个工作区保存引用、个人修改和删除标记；写入落入个人目录。需要真实文件的 Shell、搜索等操作按需物化，因此不承诺后续始终零复制。个人业务文件、用户信息、模型和聊天仍各自保存。
- 公司后台新增“安装包更新”：上传 Windows 安装器，选择试点客户、正式发布或撤回。客户端登录后检查并后台下载，支持续传，校验公司签名、大小和哈希；用户确认重启时再次验证发布状态，正在运行任务或终端时拒绝安装。程序更新和原有公司内容更新是两个独立入口。
- 原生更新器先备份 SQLite，在数据库副本上验证迁移，用独立空白目录验证候选服务；验证失败恢复上一套程序并重启。更换运行环境时，从上一版签名归档重新准备历史公共版本，保留现有专家的引用和个人修改。NSIS 的上一版、失败目录和历史公共版本暂不自动清理。卸载仅删除清单中哈希未变的运行文件，保留新增或修改过的文件以及个人数据。

本机同一套 17 位专家、66 项技能、20 个技能包的组件对照：旧逻辑约 589.5 秒，引用方式约 11.4 秒；工作区实际落盘文件从 13,324 降至 112。该实验替换了运行图启动，不是端到端登录。独立真实 HTTP 登录测试为首次约 24.0 秒、再次约 0.14 秒，核对 13,345 个逻辑文件、实际落盘 113 个文件；没有配置或调用模型，未计公网和浏览器渲染。安装版原生进程至后端健康的一次样本约 28.5 秒，属于同机已有安装环境，不能作为全新电脑承诺。

原生外壳由约 454 MB 降至约 14 MB，依赖仍包含在约 433 MB 的安装包中；节省的是启动时的读取和解压步骤，安装包体积没有同比缩小。详细性能、真实安装/更新/回退凭证与日志保存在忽略目录 `.dev-state/client-performance-20261112/`。程序候选未做 Windows 代码签名，正式交付仍须签名、全新电脑和真实客户试点。

新增更新组件专项测试通过。完整前端套件另有 7 个失败文件、12 项失败断言及 3 个加载错误；未修改的 `70eef34f` 对照复现同样失败，本轮不扩大到模型、聊天和知识库基线修复。完整 Windows 提交门禁与本地 Linux 专项结果应以本轮最终日志为准，不能继承之前快照的绿灯。后台部署前的容量和操作要求见 [软件账号服务](docs/software-accounts.md#程序安装包更新)。

程序更新请求保留到安装验收或成功回退结束。同一主目录通过 Windows 文件锁只允许一个更新器；更新时重复点击快捷方式只等待，不启动候选后端，完成后由更新器启动已验收版本。若更新进程中断并留下请求，或回退失败，继续阻止启动并提示修复安装，避免未验收程序改写真实数据库。

## 历史运行基线（2026-11-05）

以下是当日记录；当前状态以上节和功能文档为准。

- 公司仓库：<https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA>（`origin`）；原项目为 <https://github.com/TencentCloud/Octop>（`upstream`）。
- 当日本地与远端 `codex/windows-dev` 同为 `a472ec08582e40e071a22970316fdafe3d32262e`。上游来源基线为 `v1.0.2` / `dd9dce470844c25d59effb50615bb3c667ea25cd`。
- [PR #1](https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA/pull/1) 目标为公司仓库 `develop`，状态 OPEN，尚未合并。调用 `gh` 时显式指定 `--repo jmgim6276-arch/octop_CAISHUIGUANJIA`，避免默认指向上游。
- 开发实例健康检查返回正常；数据库有 1 个用户、17 位专家、18 个技能包，17 位专家运行中。`5174` 的 API 代理与 `8089` 返回同一后端状态；原版 `8088` 健康检查也正常。
- 已实现品牌与地球图标、简化初始化、`.kxcz` 默认目录、公司模型预设、公司技能修复，以及吴问专家白底地球图标。
- 专家构成为原有 2 位、公司 7 位、吴问来源 8 位。显示名称可以由用户修改，按专家 ID 和来源确认身份，不强制恢复名称或追加“吴问”后缀。
- 当时尚无公司账号服务；后续已实现独立软件账号，模型网关与共享额度退出当前范围，容量压测仍待完成。
- 公司内容的一键装入、全新客户安装验收、签名和正式发布仍待完成；本机专家数据不等于已包含在安装包。

## 技能接入进展（2026-11-06）

注销升级已合并到公司技能源并装入开发实例；新增 15 项技能，按业务绑定到已有专家，保留原技能绑定：

| 专家 | 新技能包 | 内容来源 | 本轮状态 |
| --- | --- | --- | --- |
| 财务会计专家 `0DMQE4` | 财务日常工作流 `AHQ5ZA` | `company-content/finance-skills/` | 9 项技能；逐项虚构业务场景通过 |
| 财务经营分析专家 `BRY0CP` | 抖店电商核算 `21ZRG8` | `company-content/commerce-skills/` | 1 项技能；导出文件核算、退款、供应商结算与报表通过 |
| 税务咨询专家 `40XF2D` | 江苏办税工具 `W5VTP3` | `company-content/etax-skills/` | 5 项技能；本地参数校验和开票资料核对通过，真实在线流程待验证 |

当日只读计数为 1 个用户、17 位专家、21 个技能包。注销技能仍在原包 `56567R`，升级源位于 `company-content/skill-overrides/kxcz-liquidation-tax/`。该轮未执行 Git 发布；源码现已随 `ee6c399f` 提交并进入 PR，见页首当前状态。

用户已明确将抖店、江苏电子税务局的真实账号联调延后。江苏开票目前提供资料检查和预览，自动开票未开放；税收分类、税率、身份和最终操作需人工核对。申报脚本的在线填表、确认和回执流程尚未使用真实账号验收，验证码与最终申报由用户操作。

开发安装脚本 `scripts/windows/apply_finance_skills.py` 默认只预览，使用 `--apply` 才会装入隔离开发实例；它不负责客户安装包的首次播种。公司 Node 依赖新增锁定的 `playwright-core`，引导脚本安装后验证 SQLite 原生模块、ExcelJS 和 Playwright 可用。

本轮详细回执：`.dev-state/finance-skills-integration-20261106/final-verification.json`；业务场景、安装备份、日志与报表示例保存在同目录。真实账号在线联调及客户安装包验收仍是后续工作。

## 税费性能试点（2026-11-09）

隔离开发实例的税费计算专家 `N0B503` 已启用分段计时与固定计算工具。相同 GLM-5.2 虚构普通货物样本，旧流程本轮 123.9 秒、24 次模型调用；最终流程 5 次中位数 28.4 秒，范围 19.1–45.3 秒，3–4 次模型调用，15 份成果核对通过。其余专家保持原流程，客户并发能力与费用尚未据此验收。

启用、回退、原始证据和测量边界统一见 [公司模型文档中的试点记录](docs/company-models.md#分段计时与税费固定流程试点2026-11-09)。这是开发版局部试点，尚未进入客户安装包。

后续底层排查确认：本项目使用 Deep Agents，DeerFlow 2.0 是另一套产品。GLM-5.2 已补齐思考强度选项，并修复导航把旧会话模型设置重置为自动的问题；相同完整任务 `low` 两次为 17.2/21.9 秒，金额和文件通过，仍属小样本，不修改全局默认。升级判断、关闭思考的质量限制及本轮验证状态见 [模型思考与会话设置排查](docs/company-models.md#模型思考与会话设置排查2026-11-09)。

2026-11-09 接续排查：剩余两项终端失败来自模拟服务对象缺少账号配置，已补齐并新增授权异常拒绝连接回归。完整 `dev.cmd check` 已通过（5083 passed、225 skipped，Go 与前端构建通过）；并行变更后的认证、下载、终端及性能专项也已通过，计数与验证边界见 [终端回归记录](docs/company-models.md#剩余终端回归排查2026-11-09)。

## 与已安装版隔离

### 客户管理开发验收（2026-11-06）

独立开发版新增 [客户管理](http://127.0.0.1:5174/customers)：个人客户档案、独立资料副本、沟通摘录、待归档池、跟进、回收站、后台整理和历史选择入口。SQLite/PostgreSQL schema 升至 22；备份即使排除聊天也包含客户存储区。使用及完整证据见 [客户管理文档](docs/customers.md#本轮验收2026-11-06)。

当日 Windows 完整检查 4999 passed、225 skipped，桌面编译及前端生产构建通过；最终客户专项 33 passed，相关前端 18 passed，桌面/390px 复核完成。wheel 在独立目录和空白数据下完成建档及备份恢复冒烟，不含开发数据库。真实历史由用户稍后自行选择；全量 CI、前端基线失败以及正式安装包、签名和全新安装仍是发布门禁。客户管理源码现已随 `35672ac3` 推送；冻结之后的并行修改仍保留。

| 项目 | 原已安装版 | 本仓库开发版 |
| --- | --- | --- |
| 后端 | `http://127.0.0.1:8088` | `http://127.0.0.1:8089` |
| 前端 | 原程序管理 | `http://127.0.0.1:5174` |
| Python | 原程序便携解释器 | `.venv/Scripts/python.exe` |
| 数据、配置、数据库 | 原程序原有目录 | `.dev-data/`，数据库 `kxcz.db` |
| 进程内主目录 | 原用户主目录 | `.dev-home/` |
| 日志、开发进程记录 | 原程序管理 | `.dev-state/` |

启动脚本只给子进程设置环境变量。使用本仓库 `dev.cmd`，保留 `8088` 原程序及其账号、密钥和工作区。开发数据库、私有配置、恢复备份、验收脚本和工具目录均由 Git 忽略，不能放入客户安装包。

## 日常操作

在本仓库 PowerShell 中运行：

```powershell
.\dev.cmd start
.\dev.cmd status
```

访问 <http://127.0.0.1:5174/>。首次初始化自动使用 SQLite，流程为“管理员 → 模型 → 完成”；已有数据库及当前模型保留。健康检查为 <http://127.0.0.1:8089/api/health>，API 文档为 <http://127.0.0.1:8089/api/docs>。

```powershell
.\dev.cmd company-model
.\dev.cmd cli user list
.\dev.cmd cli user passwd <开发账号>
.\dev.cmd desktop
.\dev.cmd stop
```

`company-model` 在本机终端隐藏输入普通百炼按量 API Key，验证运营人员选择的模型；细节与客户交付边界见 [公司模型接入](docs/company-models.md)。密码使用交互式输入。`desktop` 要求前后端先启动，通过 `OCTOP_DESKTOP_URL` 连接开发前端；`stop` 仅停止脚本记录且属于本仓库的进程树。

Vite 自动更新前端；Python 后端修改后重启开发实例。开发服务不会随系统登录自动启动。

## 文件、品牌与专家

- 品牌常量：`dashboard/src/config/brand.ts`；共用组件：`dashboard/src/components/ProductBrand/`。
- 原始完整 Logo：`dashboard/public/branding/company-logo.jpg`；地球图标：`dashboard/public/branding/app-icon.png`；桌面图标：`desktop/src/assets/brand-icon.png`。
- 开发预览：<http://127.0.0.1:5174/branding-preview.html>，支持 `?view=states` 和 `?view=models`。只用于展示，不代表真实模型可用，也不进入生产构建。
- 新专家文件默认存于 Windows 真实下载目录的 `.kxcz/<专家 ID>/`，内部文件在该工作区的 `.kxcz/`。测试通过 `OCTOP_WORKSPACES_DIR` 隔离。旧工作区和 `.octop` 格式按兼容逻辑读取，保留用户已有位置。
- 公司发行命名规则见 [PRODUCT.md](PRODUCT.md#distribution-namespace)。本开发环境继续使用上述隔离目录。
- 已入库的 7 位公司专家定义在 `company-content/experts/`，技能修复覆盖在 `company-content/skill-overrides/`，业务验收材料在 `company-content/acceptance/`。
- 8 位吴问专家已装入本机开发实例，`icon_name=globe-white`；原始资料、转换和安装脚本、安装回执及复测材料保存在忽略的 `.dev-state/wuwen-experts-20261104/`。源码提交包含图标支持和运行依赖，不包含完整吴问素材包或全新安装播种流程。该目录仍是后续打包的重要输入，应保留。
- 专家工作区内容通过 `BackendWorkspace` 访问。`.dev-data/kxcz.db` 是控制面数据库，不直接编辑线上业务记录来“同步文档”。

## 依赖与检查

本机使用 Python 3.12.13、Node.js 24、Git、uv、PowerShell，Go SDK 由项目脚本安装在 `.tools/`，具体版本以锁文件和脚本为准。

```powershell
.\setup-dev.cmd
.\dev.cmd check
```

`setup-dev.cmd` 使用锁定依赖和 `company-skills` extra，并以 `--inexact` 保留已有额外依赖；安装公司技能 Node 依赖、前端依赖和 Go 工具，配置 `core.hooksPath=scripts/windows/hooks`。不安装系统服务。避免另用不含相应 extra 的精确同步移除已部署技能依赖。

`dev.cmd check` 执行 Ruff、格式检查、mypy、两进程全部非 live 后端测试、Windows Go 测试和编译、前端 TypeScript 与构建。提交钩子再加格式化，保留已暂存文件的格式化结果；不能为绕过失败而关闭钩子。完整前端 lint/test 并不包含在这条 Windows 检查命令内，需要按变更范围另行运行。

## 验证与发布边界

| 证据 | 状态与限制 |
| --- | --- |
| 2026-11-04 本机完整检查 | 后端 4917 passed、225 skipped；Ruff、mypy、Go 测试/编译、前端构建通过。日志 `.dev-state/wuwen-experts-20261104/repository-check.log` 与 `commit-check.log`；是历史检查，最新冻结业务快照结果见页首。 |
| 2026-11-05 当前运行态 | `8088/8089` 健康检查、`5174` 专家页 HTML 与 API 代理均 HTTP 200；结合只读数据库计数确认开发实例。不是登录交互或全部业务功能的新验收。 |
| 2026-11-06 技能接入检查 | 本轮全量 Windows 检查后端 4943 passed、225 skipped，Ruff、mypy、Go 测试/编译和前端构建通过；最终技能变更另完成 104 项 Python + 22 项 Node 定向测试、11 个应用内虚构业务场景及源文件/安装文件一致性检查。全量日志位于 `.dev-state/finance-skills-integration-20261106/liquidation/repository-check.log`；不代表真实账号在线办税验收。 |
| PR CI（2026-11-05 记录） | Windows 检查通过；Linux [Python 3.12 检查](https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA/actions/runs/41826090107/job/126561068349) 有 1 failed、5107 passed、34 skipped。失败为 `test_scoped_workspace_can_load_shared_package_without_host_access`。2026-11-09 已在目标 Linux 复现并修复，29 项定向验收通过；完整远端 CI 尚未重跑，见 [软件账号服务](docs/software-accounts.md)。 |
| 桌面构建 CI | [构建运行](https://github.com/jmgim6276-arch/octop_CAISHUIGUANJIA/actions/runs/41826089989) 的 Windows/macOS 构建通过；Release 附件和 COS 上传跳过。构建成功不能代替客户安装、签名和正式发布验收。 |
| 真实模型 CI | 本次 “Live tests” 作业 35 项全部 skipped、5142 项 deselected；作业绿灯不证明真实模型、存储或连接器可用。 |
| 业务及视觉验收 | 公司技能和吴问接入的历史记录在相应 `company-content/acceptance/`、`.dev-state/`、`.impeccable/review/`；缺资料时的 partial 不等于安装失败，也不等于完整财税业务验收。 |

已知警告：历史检查存在第三方依赖弃用提示、前端大 chunk/Browserslist 提示；完整前端 lint 曾有既有问题，未由上述构建证明已消除。Linux CI 失败是发布待办，不能并入普通 warning。

2026-11-05 知识收尾回执及路径盘点在 `.dev-state/neat-20261105/`；2026-11-09 源码提交和本次知识收尾分别见页首回执。仍有其他任务并行开发，正式安装包、发布门禁和工作区清场单独记录。

## 代码入口

`dashboard/src/` 是 React 源码，`src/octop/api/` 是 API 适配层，`src/octop/infra/` 是业务基础设施，`desktop/src/` 是 Wails 桌面壳。`src/octop/dashboard/` 是生成产物。通用架构见 [docs/architecture.md](docs/architecture.md)，规则见 [AGENTS.md](AGENTS.md)，桌面构建见 [desktop/README.md](desktop/README.md)。
