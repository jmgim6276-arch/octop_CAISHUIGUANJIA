---
name: "财税管家 · 软件账号控制台"
description: "CompanyAccounts 当前实现的局部设计记录；继承共享品牌与控件。"
colors:
  account-rose-light: "#b83a50"
  account-rose-dark: "#f08b9a"
  account-danger-light: "#b42336"
  account-danger-dark: "#ffa6a3"
  placeholder-light: "#626976"
  helper-light: "#4b5563"
  helper-dark: "#aeb3bf"
  surface-light: "#ffffff"
  surface-dark: "#141414"
  layout-light: "#f5f6f8"
  layout-dark: "#0e0e0e"
  text-light: "#111827"
  text-dark: "rgba(255, 255, 255, 0.9)"
  secondary-dark: "rgba(255, 255, 255, 0.6)"
  border-light: "#e5e7eb"
  border-dark: "rgba(255, 255, 255, 0.08)"
  hover-light: "#f7f8fa"
  hover-dark: "#1a1a1a"
typography:
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", "Noto Sans SC", sans-serif'
  title:
    fontSize: "24px"
    fontWeight: 600
    lineHeight: 1.4
  title-mobile:
    fontSize: "22px"
  account-name:
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.5
  row-name:
    fontSize: "15px"
  facts:
    fontSize: "14px"
    lineHeight: 1.6
  metadata:
    fontSize: "13px"
    lineHeight: 1.7
  control:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Noto Sans', sans-serif, 'Apple Color Emoji', 'Segoe UI Emoji', 'Segoe UI Symbol', 'Noto Color Emoji'"
    fontSize: "14px"
    lineHeight: 1.5714285714285714
rounded:
  control: "10px"
  panel: "12px"
  selection: "8px"
  tag: "6px"
spacing:
  compact: "8px"
  small: "12px"
  medium: "16px"
  row: "20px"
  section: "24px"
  detail-inline: "28px"
  page-inline: "32px"
components:
  button-primary:
    backgroundColor: "{colors.account-rose-light}"
    textColor: "{colors.surface-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 15px"
    typography: "{typography.control}"
  button-primary-dark:
    backgroundColor: "{colors.account-rose-dark}"
    textColor: "{colors.text-light}"
    rounded: "{rounded.control}"
    height: "32px"
  button-default:
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 15px"
    typography: "{typography.control}"
  button-danger:
    textColor: "{colors.account-danger-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 15px"
  input:
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 11px"
    typography: "{typography.control}"
  workspace:
    backgroundColor: "{colors.surface-light}"
    rounded: "{rounded.panel}"
  account-row:
    padding: "16px 12px"
  member-row:
    padding: "20px 0"
  tag:
    rounded: "{rounded.tag}"
  navigation:
    typography: "{typography.control}"
    padding: "12px 0"
---

# Design System: 财税管家 · 软件账号控制台

## Overview

**Creative North Star: "可读的业务台账"**

软件账号控制台继承共享设计的中性工作区、玫瑰色强调、系统字体和 Ant Design 控件。凯旋创智、财税管家及现有蓝色地球承担品牌识别；此处记录已实现的局部规则，不替换[共享设计记录](../../../../DESIGN.md)。

界面以客户列表、授权事实和成员/设备条目建立阅读层级。浅边界与间距组织重复信息；颜色辅助选中态、主操作和状态文字。桌面并列浏览，移动端在列表与完整详情间切换。

依据为 [页面](index.tsx)、[局部样式](index.module.less)、[抽屉表单](AccountForms.tsx)、[共享主题](../../styles/theme-vars.css)、[应用主题](../../App.tsx)、[移动判断](../../hooks/useIsMobile.ts)和 [中文文案](../../locales/zh.json)。方向与验收范围见[表面记录](../../../../.impeccable/surfaces/route-company-accounts.md)；组件预览和扩展值见[局部侧车](.impeccable/design.json)。管理员已存在“软件账号 / 内容更新”顶层页签；内容编辑器不属于本文件范围。

**Key Characteristics:**

- 中性底面与局部玫瑰色控件。
- 紧凑的系统排字、可换行的名称和动作。
- 一个滚动根容器中的列表与详情。
- 原生控件状态、可读说明与明确的授权文字。

## Colors

### Primary

**局部玫瑰色** `account-rose-*` 由页面嵌套 ConfigProvider 设置。浅色主按钮使用白字，深色主按钮使用 `text-light`。此覆盖按明暗主题应用，不以当前调色板是否为 rose 为条件。悬停、激活、链接等未覆盖的控件 token 继续继承应用主题，不能把其他页面的局部色阶套到这里。

**危险操作色** `account-danger-*` 用于停用及撤销等 Ant Design danger 控件。使用中标签在局部样式中有专门的浅/深绿色文字、底色和描边；已到期、已停用、成员身份及撤销状态同时保留文字。

### Neutral

`surface-*`、`layout-*`、`text-*`、`border-*`、`hover-*` 对应共享 CSS 变量，承担页面、双栏容器和重复条目的层级。Ant Design 深色控件另继承应用的深蓝灰底面；它与自定义容器的深灰底面并存。

`helper-light` / `helper-dark` 是表单辅助说明的局部 `colorTextDescription`。输入占位文字在浅色使用 `placeholder-light`，深色使用 `helper-dark`。普通元数据继续使用共享次级文字，深色对应 `secondary-dark`。

选中客户的淡色底引用共享 `--fn-primary-bg`，键盘焦点引用 `--fn-color-brand`，不在页面另造同名品牌变量。侧车八级色阶仅为合成预览，不是新增生产 token。

**The Scoped Accent Rule.** 账号控件覆盖留在本页面；自定义底面、选中底色和焦点继续引用共享 CSS 变量。

## Typography

正文沿用 `body` 系统字体栈，控件沿用 `control` 栈，没有新增字体文件。标题、客户名称、事实和元数据构成紧凑层级，没有展示大字角色。

- **Title**：`title` 用于页面标题，移动端缩为 `title-mobile`。
- **Account name**：`account-name` 用于当前客户详情，`row-name` 用于客户列表名称。
- **Facts / Metadata**：事实使用 `facts`，说明和计数以 `metadata` 为主；成员名称同为（14px），行高（1.6）。时区使用更小的（12px）次级文字。
- **Controls**：桌面常规控件沿用（14px）；移动应用主题改为（15px）。页面数字使用等宽数字特性，不替换为等宽字体。

## Layout

页面自身以 `height: 100%`、`min-height: 0`、`overflow-y: auto` 承担滚动。顶栏与主内容都在这个滚动根内，不是固定顶栏或各栏独立滚动。主内容居中，最大宽（1440px），桌面内边距（28px 32px）；顶栏内边距（16px 32px）。

桌面工作区使用 `minmax(280px, 1fr) minmax(0, 2fr)` 双栏，最小高度（540px）。列表内边距（20px），详情内边距（24px 28px）；事实网格为（140px）标签列加弹性值列，间隔（16px）。搜索占满筛选区首行，状态选择与刷新按钮在次行。说明最大宽（55ch），页脚最大宽（75ch）。

移动断点为（767px）上限，与 `useIsMobile` 的小于（768px）一致。主内容内边距变为（20px 12px）；工作区单栏、最小高度（350px）。未选中时显示列表，选中后显示详情和返回按钮。事实字段上下排列，成员/设备条目与动作组换行，名称允许断词。页面按钮最小高度（40px），页签最小高度（44px）。

保持页面一个纵向滚动根，让移动端完整成员与设备内容能够连续到达。

## Elevation & Depth

工作区以中性底面、细边框和列表分隔线建立层次，没有逐条客户、成员或设备的卡片阴影。抽屉、确认弹层与按钮保留 Ant Design 的实际深度和状态反馈；共享深色弹层阴影由应用主题提供，未在本页面另设阴影系统。

**The Quiet Ledger Rule.** 重复客户、成员和设备条目使用留白与轻分隔线组织，覆盖内容的抽屉和确认弹层保留控件深度。

客户行背景以（160ms ease-out）过渡。减少动态效果时去掉该过渡，并停用页面加载骨架伪元素的动画；没有额外入场编舞。扩展值保存在局部侧车。

## Shapes

工作区使用 `panel` 圆角，选中客户行使用 `selection` 圆角；未选中客户行以直角和底部分隔线排列。按钮与输入沿用应用 `control` 圆角，标签使用组件生成的 `tag` 圆角。图标沿用 Lucide SVG 与既有蓝色地球资产；没有新增发布用位图。

## Components

### Buttons

紧凑、文字明确的 Ant Design 主按钮、默认按钮与 danger 按钮。为已注册账号开通权限和保存期限是主操作，返回、刷新与密码操作沿用默认按钮。停用/启用与设备撤销使用确认弹层；忙碌或名额已满时以真实禁用状态呈现。键盘焦点有外置描边。

### Chips

状态与身份采用 Ant Design Tag。使用中状态保留局部绿色样式；所有状态均有文字，不能只用颜色区分使用中、到期、停用或撤销。

试用接续（2026-11-10）：列表与详情沿用同一 Tag，增加“试用中 / 试用到期”文字，筛选器同时保留正式授权的使用中、到期和停用。详情事实区新增“授权类型”，明确区分试用与正式授权；状态仍保留可读文字。

### Cards / Containers

一个圆角工作区容纳列表与详情，桌面用竖线分栏，移动端只显示当前层级。成员和设备用留白及轻分隔线连续排列。无选中项、无客户、无搜索结果和无设备分别使用真实的 Empty 文案。

### Inputs / Fields

搜索与状态筛选使用 Ant Design Input/Select。开通、续期、添加成员、重置密码和修改密码使用纵向标签表单；抽屉宽（480px），最大宽限制为当前视口。底部保留取消/保存，忙碌时限制关闭。到期时间显示服务器时区；密码规则、确认密码及错误反馈保留可读文字，提交错误使用 `role="alert"`。

试用账号的授权入口和抽屉标题明确为“开通正式权限”，只向管理员显示。抽屉只读展示主账号登录名，只需填写服务器时区的截止时间；不要求客户名称、联系方式或密码。顶部说明设置正式期限并保存的结果，取消不转正。保存试用账号时显式提交 `activate: true`，正式账号使用“设置有效期 / 续期”；「保存并开通使用」同时启用账号。控制台不再提供代建客户入口，用户自行注册的页面保持现状。

**The Explicit Activation Rule.** 试用转正式必须由管理员进入“开通正式权限”，设置正式截止时间并保存；普通主账号和成员不获得该操作。

### Navigation

管理员顶层保留“软件账号 / 内容更新”页签。账号详情使用“成员账号 / 登录设备”页签，设备入口按管理权限显示；窄屏详情有显式返回。客户行使用原生 button 和 `aria-pressed` 标识当前选择。

### Loading and authorization facts

首次加载复用工作区双栏骨架，移动端只展示列表骨架；设备列表有独立骨架。加载容器提供 `role="status"`、可读名称和 `aria-busy="true"`。错误提供可见提示与重试或刷新入口。

授权说明保持当前产品事实：每客户一个主账号、最多三个成员，共用软件有效期；启动必须联网验证，不提供离线宽限；运行中新请求最多复用（60秒）的验证结果。界面不暗示账号分组会共享聊天、文件、客户档案或公司模型额度。

客户自行注册由[登录与试用注册入口](../Login/DESIGN.md)承担：服务器固定给予（24小时）软件试用，注册后返回登录并提示 24 小时软件试用已开始，不自动登录。新账号为普通主账号，四个名额共用软件期限；模型继续由客户自行配置。旧账号保持现有授权，不追溯改成试用。此处只记录界面传达的授权边界，详细业务与运行说明仍以现役产品文档为准。

## Do's and Don'ts

### Do:

- **Do** 继承凯旋创智、财税管家、蓝色地球与共享 Ant Design 控件。
- **Do** 保持局部说明文字可读，并同时检查浅色和深色状态。
- **Do** 让长名称、动作组和完整成员列表在移动端连续阅读。
- **Do** 保留加载语义、减少动态效果与状态文字。
- **Do** 用授权类型、状态文字和“开通正式权限”明确区分试用与正式授权。

### Don't:

- **Don't** 将账号局部控件覆盖写入共享调色板。
- **Don't** 为重复成员或设备条目添加独立装饰卡片。
- **Don't** 用离线宽限、模型额度或资料共享的说法替代当前授权事实。
- **Don't** 把修改期限、普通主账号权限或注册成功表述为自动转正式。

记录边界：复用 `.impeccable/review/company-accounts-r1/` 的当前构建截图，覆盖桌面（1440×1200、1280×1200）、浅/深色、移动列表/完整详情/表单及加载。R1 无效捕获后重拍，R2 完整评审后修复，R3 经用户批准复核；最终仅确认说明对比度、加载/动态效果语义及产品事实三项修复已解决，`ship` 结论只限该修复清单，不扩大为全站或全产品验收。虚构验收数据、截图顶部验收工具和内容更新编辑器未固化为设计规范。

试用接续记录边界（2026-11-10）：另复用 `.dev-state/registration-trial-20261110/ui/` 初轮八张有效图，其中 `trial-account-desktop.png`、`trial-account-mobile.png`、`activate-desktop.png`、`activate-mobile-top.png`、`activate-mobile-actions.png` 记录试用账号与正式开通的既有外观，不重构原页面。用户额外批准两轮后的 r4 七张有效图只复核注册入口；最终 finish reviewer 五部分返回 `disposition: ship`，只将注册四字段浅深/桌面/（390px）占位文字及（720px）高桌面注册动作可达性两项标记 `resolved`，不把旧控制台验收或新开通流程扩大为本次修复结论。完整文件清单与无效图排除见[注册局部侧车](../Login/.impeccable/design.json)。夹具主题按钮、虚构资料、缺 public 时的空白 logo 和误名重复图不属于设计规范；没有新增位图，也未据此声称真实提交、发布或部署通过。

## 2026-11-12 后台开通流程调整

沿用原主题与两栏账号选择界面。运营管理员按已注册主账号的登录名识别客户，首屏提供操作说明与登录名搜索，不再提供代建客户按钮。授权抽屉只展示主账号登录名并填写有效期，明确「保存并开通使用」将启用账号。普通客户直接进入单栏「我的软件账号」，只展示所属授权与成员，并说明公司管理员身份与客户身份的区别。按用户最新要求，注册页保持现状，本次只修改后台模式；验证码与试用期限规则不变。

本次仅核对上述新增流程；原有两轮及用户批准轮次的记录保留，不将旧结论扩大为本次验收。本轮控制台一次批量截图覆盖桌面（1280px）、移动端（390px）、中间宽度深色（820px）、授权抽屉及普通客户视图。finish reviewer 返回 `disposition: ship`；一处旧流程文档冲突已修正，无需新增截图。七张证据保留于本机 `.dev-state/approval-ui/`，仅验证此后台界面范围，不代表正式服务器授权操作、注册页或全站验收。注册页改动及其截图已按用户更正撤回。共享视觉额度共用两轮：后台七张图来自第一轮，第二轮只复核随后撤回的注册文案；撤回不退还额度，不再自动追加截图。
