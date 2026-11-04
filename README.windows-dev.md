# Octop Windows 独立开发环境

本仓库用于 Windows 上的 Octop 二次开发，后续再接入公司 Skills。

## 源码与工具版本

- 上游：<https://github.com/TencentCloud/Octop>
- 基线：`v1.0.2`，提交 `dd9dce470844c25d59effb50615bb3c667ea25cd`
- 本地分支：`codex/windows-dev`
- 远程名：`upstream`。尚未创建公司远程仓库，也未提交或推送本次改动。
- Python：`3.12.13`，依赖按 `uv.lock` 安装到 `.venv/`，Octop 以 editable 模式指向 `src/octop/`。
- Node.js：当前使用 `24.20.0`，前端依赖按 `dashboard/package-lock.json` 安装。
- Go：`1.25.14`，官方 SDK 校验 SHA-256 后解压到 `.tools/go/`。
- Wails：项目 `desktop/src/go.mod` 锁定 `v3.0.0-beta.13`。

## 与已安装版隔离

| 项目 | 已安装版 | 本仓库开发版 |
| --- | --- | --- |
| 后端 | `http://127.0.0.1:8088` | `http://127.0.0.1:8089` |
| 开发前端 | 不使用本仓库 | `http://127.0.0.1:5174` |
| Python | 已安装版便携解释器 | `.venv/Scripts/python.exe` |
| 数据、配置、数据库、模型配置 | 用户原有 `.octop/` | 本仓库 `.dev-data/` |
| 进程内用户主目录 | 原用户主目录 | 本仓库 `.dev-home/` |
| 首次初始化口令 | 原用户目录中的文件 | 默认不要求，可显式启用 |
| 日志和开发进程记录 | 已安装版管理 | `.dev-state/` |

启动脚本只给子进程设置环境变量，不更改用户或系统级环境变量，不复制现有账号、密码、API Key、会话或 Skills。
开发数据、口令、日志、虚拟环境和下载的工具均被 Git 忽略。不要直接执行未隔离的 `octop run`、`make dev` 或原生桌面 EXE；请使用下面的开发入口。

## 凯旋创智品牌定制

公司名称为「凯旋创智」，产品名称为「财税管家」。本次保持上游主题、配色和主要布局，统一登录、初始化、邀请注册、侧栏、移动页头、网页标题、PWA 与 Windows 桌面外壳的品牌展示。

- 前端品牌常量：`dashboard/src/config/brand.ts`。
- 共用展示组件：`dashboard/src/components/ProductBrand/`。
- 公司完整 Logo：`dashboard/public/branding/company-logo.jpg`，保留用户提供的原图。
- 应用图标：`dashboard/public/branding/app-icon.png`，由原图提取地球标识；Windows 外壳使用 `desktop/src/assets/brand-icon.png`。
- 无需初始化账号的品牌预览：<http://127.0.0.1:5174/branding-preview.html>。该入口只供 Vite 开发预览，不是生产构建入口，也不连接账号或业务数据。

Windows 外壳源码已同步产品名、公司名和图标。此处只构建独立开发版，不覆盖 `C:\Program Files\Octop` 中的已安装程序。

确认的产品范围和品牌资产来源见 `PRODUCT.md`。

应用内章鱼形象已统一为同一份蓝色地球 Logo：`assets/mascot.ts` 覆盖各页面共享空状态，聊天欢迎、思考中、远程连接等待和内置渠道图标直接读取 `BRAND.icon`。原表情切换入口已移除；业务操作与状态文字保留。旧品牌图片不再加入离线预缓存。

可在 <http://127.0.0.1:5174/branding-preview.html?view=states> 查看真实共享组件的应用内标识预览。此次补充修改的 33 项渠道、思考计时、页头、侧栏及启动主题回归测试通过，ESLint 和前端生产构建通过；浅深主题及小屏显示证据位于 `.impeccable/review/globe-replacement/`。没有重新运行全量测试。

本阶段验证（2026-11-02）：52 项品牌、登录与主题相关测试通过；变更文件 ESLint、前端生产构建、Windows `go test ./...` 与 `go build` 通过。完整前端测试仍有失败；在未改动的上游基线中已复现多项相同失败，其余存在运行时序差异，因此未宣称全量验收通过。没有后端业务代码改动，本阶段未重跑完整后端套件。

浅色、深色及小屏品牌展示已检查。`.dev-state/branding-review/` 中移动品牌预览 PNG 的实际尺寸为 375×957，初始化手机页为 390×844。完整已登录界面、原生窗口/图标、PWA 安装和计算后的对比度尚未视觉验收。该阶段记录的小屏副标题换行和步骤条问题，已由下文首次使用流程改造修正。

## 日常启动

在本仓库打开 PowerShell，运行：

```powershell
.\dev.cmd start
.\dev.cmd status
```

访问 <http://127.0.0.1:5174/>。首次运行自动使用本地 SQLite，直接创建开发专用管理员，再选择模型。默认不要求初始化口令，不显示数据库配置；已有数据库保持不变。开发账号独立于已安装版，不要在聊天、代码或日志中粘贴密码和模型密钥。

配置公司阿里云模型：

```powershell
.\dev.cmd company-model
```

在本机终端隐藏输入普通百炼按量 API Key，选择地域和向用户开放的模型。命令会同步并验证清单，不强制指定默认模型。已有账号的实例重启后自动加入公司模型，保留当前模型；新安装用户可以直接选择公司模型，或保留自行配置其他服务商的入口。原有初始化口令模式仍可通过 `OCTOP_REQUIRE_SETUP_PASSWORD=true` 显式启用；开发启动脚本固定使用简化流程。

接口地址、共享 Key 限制和运营边界见 [阿里云公司模型接入](docs/company-models.md)。Key 不随前端或安装包分发；完整多用户发行应连接公司统一后端。

公司模型选择的界面演示：<http://127.0.0.1:5174/branding-preview.html?view=models>。演示复用真实选择组件，但不发起模型请求，也不代表真实 Key 已配置。

### 首次使用流程改造验证（2026-11-02）

- 相关后端测试 88 项、i18n 测试 82 项、前端流程/登录/主题测试 16 项通过。
- 全部 `src/tests` Ruff 检查、1,243 个文件格式检查、598 个源码文件 mypy、变更前端 ESLint、TypeScript 与生产构建通过。
- 新增公司模型接口已出现在 OpenAPI 文档中；开发实例已重启，`8088` 已安装版继续正常响应。
- 已有开发管理员及数据库保留；首次安装页面使用另一个临时数据目录检查，没有为测试重置实际账号或创建新管理员。
- 当次流程改造验证时尚未录入真实阿里云 Key，开发实例模型服务商列表为空。后续用户配置 Token Plan 后，已确认 `glm-5.2` 可调用；其他模型及共享配额仍需分别验证。
- 页面证据在 `.impeccable/review/onboarding/`；前两轮后，用户批准再增加一轮修复与复验，390px 步骤条已等分并完整位于卡片内容区内，独立复核结论为 `ship`（仅覆盖已评分修复）。桌面布局及公司模型浅深色、小屏未见新增可见回归。全仓库测试及原生安装包未在本阶段验收。
- 临时测试实例 `8090` 已关闭，正常开发实例 `8089/5174` 保持运行。

后续连通性修复：提供商测试曾误用列表第一项已关闭的 `qwen3.6-plus`，复现 `403 AccessDenied.Unpurchased`；显式使用已启用的 `glm-5.2` 成功。现改为默认优先测试已启用模型，保留显式模型选择。相关测试 80 passed、3 skipped，Ruff 与 mypy 通过；开发服务重启后页面测试显示连接成功（3,528ms），没有改动 Key、勾选项或已安装版。

后端健康检查：<http://127.0.0.1:8089/api/health>。
后端 API 文档：<http://127.0.0.1:8089/api/docs>。

### 新建专家的默认文件位置

新建专家使用本地完整环境或本地文件系统时，无需选择目录。服务会在当前 Windows 用户的下载文件夹下自动创建 `.kxcz/<专家 ID>/`。本机路径为：

```text
C:\Users\10255\Downloads\.kxcz\<专家 ID>\
```

每位专家单独存放文件；技能、提示词等内部文件写入该工作区内的 `.kxcz/`。写入权限探测文件使用 `.kxcz-root-probe-*` 名称。已有专家的已保存位置和 `.octop` 内部目录继续兼容，不移动旧文件，也不改变已安装版的位置。

Windows 下载位置通过 [Known Folder API](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shgetknownfolderpath) 读取，支持系统重定向的下载文件夹，不依赖开发环境的隔离 HOME。测试设置 `OCTOP_WORKSPACES_DIR` 到临时目录，避免测试文件进入实际下载目录。远程和组合后端仍按原配置工作。

本次验证（2026-11-02）：工作区、权限探测、专家管理和真实运行组件的创建集成测试共 231 passed、12 skipped；技能包、技能转移、备份及文件 API 兼容测试 48 passed、2 skipped；i18n 82 passed；前端自动位置相关测试 3 passed。真实运行组件测试确认新建、上传技能写入 `.kxcz/skills/` 和从模板新建时挂载技能包可用，未调用真实模型。Ruff、1,246 文件格式检查、599 源码文件 mypy、变更前端 ESLint、TypeScript 和生产构建通过。桌面与 390px 小屏两轮复核完成，最后已评分修复结论为 `ship`；证据位于 `.impeccable/review/workspace-default/round-2/`。本次未运行全仓库测试及原生安装包验收。

### 公司发行版的统一命名

用户随后确认，目录改名覆盖整个公司发行版。新安装及新生成文件采用以下规则：

| 用途 | 名称或默认位置 |
| --- | --- |
| 全局安装环境、配置及数据 | `%USERPROFILE%\.kxcz\`，可通过兼容变量 `OCTOP_HOME` 指定其他位置 |
| 专家文件 | 真实下载文件夹下 `.kxcz\<专家 ID>\` |
| 专家内部数据 | 工作区内 `.kxcz\`，含技能、清单、头像、会话及鉴权文件 |
| 数据库、日志、初始化提示 | `kxcz.db`、`logs/kxcz.log`、`kxcz-login.txt` |
| CLI | `kxcz`；保留内部 `octop` 兼容入口 |
| Windows 程序及安装包 | `KXCZ.exe`、`KXCZ-desktop-windows-<架构>-<版本>.exe`，显示名称为“财税管家” |
| 便携包 | `KXCZ-portable-<平台>-<版本>.zip`，启动器默认数据目录为解压目录内 `.kxcz/` |

权限探测、更新暂存、浏览器状态以及连接器指纹文件也已更新前缀。Python 包、SDK、环境变量和协议字段保留兼容名称；旧格式只作兼容读取，不作为新安装的默认目录。构建脚本使用本仓库生成的 wheel；CLI 安装脚本默认使用本仓库源码，或由运营人员指定 `-Package <公司 wheel 路径或地址>`（PowerShell/CMD）或 `--package`（Unix）。不再默认静默安装原版 PyPI 应用。

当前开发数据明确覆盖默认路径，继续隔离在 `.dev-data/`，数据库已改为 `.dev-data/kxcz.db`。两个现有开发专家已迁至 `C:\Users\10255\Downloads\.kxcz\<专家 ID>\`，迁移时逐文件校验内容，保留 1 个账号、2 个专家、1 个服务商、2 个会话及已有密钥记录。迁移前的恢复副本及报告保存在 `.dev-state/before-kxcz-20261102-161649/`，不会进入发行包。`8088` 上的原安装版未改动。

正式分发须用这份源码重新生成公司安装包；上游已经发布的 Octop 安装包不会自动改变。本轮已验证 Windows 桌面测试与编译、前端生产构建和 Python wheel 生成，尚未制作或运行完整 NSIS 安装包，也没有签名或发布。

最终验证：`uv run pytest tests/unit tests/integration -m 'not live' -n 4 --dist loadscope -q` 为 **4853 passed、225 skipped**（Windows，Git Bash 在检查子进程 PATH 中）；相关前端 95 项通过。Ruff、1,248 文件格式检查、599 源码文件 mypy、变更前端 ESLint（0 error、5 个原有 Hook 警告）、TypeScript、生产构建、Windows Go 测试及桌面编译通过。wheel 包含新版前端和 `kxcz` 入口，未包含开发数据库、个人配置或恢复备份。完整前端 lint 仍有变更范围外的既有错误，未宣称其通过。日志位于 `.dev-state/kxcz-*`。

停止开发进程：

```powershell
.\dev.cmd stop
```

脚本只停止自己记录且命令行属于本仓库的进程树，不停止 `8088` 上的已安装版。
前端修改由 Vite 热更新；修改 Python 后端后，用 `stop`、`start` 重启开发实例。
开发服务不会随系统登录自动启动。

## 开发版 CLI

CLI 同样经过独立环境配置：

```powershell
.\dev.cmd cli user list
.\dev.cmd cli user passwd <开发账号>
```

密码使用交互式输入，不通过命令参数保存。

## 安装或恢复开发依赖

本机需要 Git、uv、Node.js 24，以及 PowerShell。运行：

```powershell
.\setup-dev.cmd
```

该命令安装锁定依赖、检查本仓库 Go SDK，并设置仓库级 Git 配置。它不会安装 Windows 系统服务，也不会更新已安装版 Octop。
Go 模块仅在本仓库的构建进程中使用 `goproxy.cn`，Go 的模块校验保持启用；缓存位于 `.tools/`。

## 校验与提交

```powershell
.\dev.cmd check
```

该命令依次执行 Ruff 检查、格式检查、mypy、两进程的全部非 live 后端测试、原生桌面测试与编译，以及前端 TypeScript 检查和生产构建。完整后端套件有 5,056 项，运行时间较长。
所有检查子进程使用开发数据目录与独立用户主目录，避免测试触及日常实例。

仓库的 Windows 提交钩子位于 `scripts/windows/hooks/`，执行与上游 `make all` 对应的格式化、后端检查及测试，并构建前端；保留格式化后的已暂存文件。
这样无需在 Windows 全局安装 GNU make，也不会绕过上游质量检查。除非用户明确要求，不自动提交或推送代码。

## 原生桌面壳

先启动前后端，再运行：

```powershell
.\dev.cmd desktop
```

桌面壳通过 `OCTOP_DESKTOP_URL` 连接 `5174` 上的开发前端，使用开发数据目录。
当前任务配置本地源码开发和原生编译环境；NSIS 安装包制作、代码签名、自动更新、macOS 构建属于后续发行工作，参考 `desktop/README.md`。

## 代码入口

- `dashboard/src/`：React 前端源码。
- `src/octop/api/`：API 适配层。
- `src/octop/infra/`：业务与运行基础设施。
- `desktop/src/`：Wails 桌面壳。
- `src/octop/dashboard/`：自动生成的前端产物，修改前端时应编辑 `dashboard/src/`。

公司 Skills 尚未接入，也没有从当前安装版复制私人工作区。

## 本次验证记录

- 源码 editable 导入、独立 Python、独立用户主目录和 SQLite 路径验证通过。
- 后端 `8089`、前端 `5174`、API 代理与 API 文档可访问。
- 停止开发进程后，已安装版 `8088` 继续运行；开发实例已重新启动。
- 后端 Ruff、1,240 个文件的格式检查和 597 个源码文件的 mypy 检查通过。
- 路径与初始化口令测试：18 passed、1 skipped。
- 前端 TypeScript 检查与生产构建通过。
- Windows 原生桌面 `go test ./...` 与 `go build` 通过。
- 全部 5,056 项后端测试曾启动，因耗时较长中止，未宣称全量通过。后续可运行 `dev.cmd check` 完整验收。

为通过 Windows 原生桌面测试，本分支包含两处小修复：删除 `filedrop_test.go` 中的重复变量声明；端口占用判断在 Windows 使用 `WSAEADDRINUSE`，Unix 维持 `EADDRINUSE`。对应的真实监听端口测试已通过。以上改动只在此源码仓库中。
