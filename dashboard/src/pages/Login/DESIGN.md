---
name: "财税管家 · 登录与试用注册"
description: "沿用现有认证卡片的局部设计记录；客户自行注册后返回登录。"
colors:
  layout-light: "#f5f6f8"
  layout-dark: "#0e0e0e"
  surface-light: "#ffffff"
  surface-dark: "#1e1e1e"
  text-light: "#111827"
  text-dark: "rgba(255, 255, 255, 0.9)"
  secondary-light: "#4b5563"
  secondary-dark: "rgba(255, 255, 255, 0.6)"
  border-light: "#e5e7eb"
  border-dark: "rgba(255, 255, 255, 0.08)"
typography:
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", "Noto Sans SC", sans-serif'
  product-name:
    fontSize: "24px"
    fontWeight: 650
    lineHeight: "32px"
  title:
    fontSize: "20px"
    fontWeight: 600
  helper:
    fontSize: "13px"
  control:
    fontSize: "16px"
  primary-label:
    fontWeight: 500
rounded:
  control: "10px"
  panel: "16px"
spacing:
  compact: "8px"
  related: "14px"
  stack: "20px"
  inset-inline: "32px"
components:
  button-primary:
    rounded: "{rounded.control}"
    height: "44px"
    width: "100%"
    typography: "{typography.primary-label}"
  input:
    rounded: "{rounded.control}"
    typography: "{typography.control}"
  auth-panel:
    backgroundColor: "{colors.surface-light}"
    rounded: "{rounded.panel}"
    width: "100%"
    padding: "48px 32px 40px"
  auth-panel-dark:
    backgroundColor: "{colors.surface-dark}"
    rounded: "{rounded.panel}"
---

# Design System: 财税管家 · 登录与试用注册

## Overview

**Creative North Star: "熟悉的品牌入口"**

登录与注册共用现有认证卡片、凯旋创智完整字标、蓝色地球和财税管家名称。中性底面、系统字体和 Ant Design 控件延续[共享设计](../../../../DESIGN.md)，注册作为现有入口的任务扩展，不另建视觉体系。

单列表单先说明试用期限和自备模型，再提供账号、密码、验证与提交。注册完成返回登录，以成功提示说明 24 小时软件试用已开始并要求使用新账号登录；账号信息与动作保持连续可读。

依据为[页面](index.tsx)、[注册局部样式](registration.module.less)、[品牌组件](../../components/ProductBrand/index.tsx)、[共享变量](../../styles/theme-vars.css)、[应用主题](../../App.tsx)和[中文文案](../../locales/zh.json)。组件静态预览、扩展值及本次复核清单见[局部侧车](.impeccable/design.json)。后台正式开通沿用[软件账号控制台记录](../CompanyAccounts/DESIGN.md)。

**Key Characteristics:**

- 现有蓝色地球字标与中性认证卡片。
- 浅深主题沿用共享变量和 Ant Design 状态。
- 注册字段占位文字清晰，说明先于提交。
- 注册内容溢出时可连续滚动到提交和返回登录。

## Colors

### Primary

按钮、链接、悬停和焦点继承当前应用调色板；默认 rose 由共享主题提供。登录页没有公司账号控制台的局部主色覆盖，不把控制台的深玫瑰色写入此入口。

### Neutral

`layout-*`、`surface-*`、`text-*` 和 `border-*` 记录共享布局、抬升底面、主文字及边界的浅深值。输入控件继续采用应用的 Ant Design 底面，深色控件底面与认证卡片的深灰底面并存。

`secondary-*` 同时用于注册说明、密码说明与四个注册字段的占位文字。注册样式在两种主题下将 `input::placeholder` 绑定 `--fn-text-secondary`，并保持完全不透明；覆盖只作用于注册模式。

**The Scoped Readability Rule.** 注册字段的占位文字使用共享次级文字色；局部覆盖同时处理浅深主题，不改变登录模式和其他页面的占位样式。

侧车八级色阶为合成预览，不是生产调色板。

## Typography

正文沿用共享 `body` 字体栈；Ant Design 控件保留应用控件字体，没有新增字体。产品名使用 `product-name`，任务标题使用 `title`，密码说明使用 `helper`，大号输入沿用 `control`。试用说明行高为（1.6），返回登录链接行高为（1.5），允许换行。

移动端大号控件继续继承应用主题的（17px）字号，不另建注册专用排字断点。

## Layout

认证卡片居中，宽度随视口收缩、最大宽（424px）。内边距见 `auth-panel`，内容纵向间距使用 `stack`；品牌内部间距使用 `related`。页面外围留白至少为上下（24px）、左右（16px），并兼容设备安全区。

注册模式根容器使用 `height: 100dvh`、`overflow-y: auto` 和 `align-items: safe center`。内容较短时居中，内容超过可用高度时从安全起点连续滚动，使品牌、字段、验证、提交和返回登录都能到达。此调整只属于注册模式；原登录布局保留。

**The Reachable Actions Rule.** 注册表单溢出时保留整段纵向滚动，不把提交或返回登录放在不可到达的视口外。

## Elevation & Depth

认证卡片以细边框和柔和阴影（`0 8px 32px rgba(0,0,0,0.08)`）从布局底面分离。卡片不按字段拆分；输入、警告和验证状态保留 Ant Design 与既有验证组件的反馈。背景切换沿用共享 `--fn-transition`。

## Shapes

卡片使用 `panel` 圆角；按钮与输入沿用 `control` 圆角。品牌使用现有 `ProductBrand` 的 auth 变体：完整公司图在白底窗口中展示，原始图片不改写；此处没有新增发布用位图。

## Components

### Buttons

主按钮全宽，文字为“注册并开始试用”，高度见 `button-primary`。注册配置未就绪、验证未完成、用户名为空、密码不足最低长度或两次密码不一致时禁用；提交时展示忙碌状态。返回登录使用可换行的文字链接，忙碌时禁用。悬停、焦点和错误状态继承现有控件。

### Cards / Containers

单个认证卡片同时容纳品牌、标题、试用说明、字段、验证与动作。注册成功在登录模式展示 `role="status"` 成功提示，说明 24 小时软件试用已开始；配置错误使用 `role="alert"`。静态侧车片段只展示外观，不执行注册或验证。

### Inputs / Fields

注册依次为用户名、密码、确认密码、联系电话或邮箱（选填）。密码规则说明保留在首个密码字段之后；确认密码不一致时显示错误状态与可读提示。各字段有可访问名称，密码使用新密码自动填充语义；可选联系资料不阻止注册。

### Navigation

公司账号模式提供注册/登录切换。注册成功保留服务器返回的用户名、清空密码和联系资料，返回登录并提示 24 小时软件试用已开始，不自动登录。原有登录的记住登录、忘记密码及已配置的第三方入口仍由现有逻辑控制。

### Trial and activation facts

注册说明只描述软件使用权：服务器固定给予（24小时）试用，模型由客户自行配置。新注册账号是普通主账号，最多与三名成员共用软件有效期；普通主账号没有管理员正式开通操作。管理员在公司账号后台明确设置正式截止时间并保存，既有账号不被重新标记为试用。

## Do's and Don'ts

### Do:

- **Do** 复用公司完整字标、蓝色地球、现有主题与 Ant Design 控件。
- **Do** 同时保持浅深主题中四个注册字段的占位文字可读。
- **Do** 让注册内容在窄屏和较短桌面中连续滚动到完整动作区。
- **Do** 说明 24 小时软件试用已开始并明确要求使用新账号登录。

### Don't:

- **Don't** 把注册局部占位色或滚动处理扩大为全站覆盖。
- **Don't** 将试用描述为模型额度、自动正式开通或注册后自动登录。
- **Don't** 把验收主题按钮、虚构资料或无效截图固化为产品设计。

记录边界（2026-11-10）：复用 `.dev-state/registration-trial-20261110/ui/` 中既有证据，不开启新截图或检测轮次。初轮八张有效图覆盖注册、试用账号与正式开通桌面/移动视图，原 finding 为注册占位文字不足；用户另外批准两轮，最终复核使用 r4 七张有效图。浅色移动 r4 仅有动作区证据，其余按 top/actions 分段记录，不声称每张为完整页面。固定构建缺少 public 导致的空白 logo 已补齐，浅色桌面、深色桌面和深色（390px）top 图可见品牌。排除 r2 旧代码图、r3 空 logo 图及误名重复的 `register-mobile-r4-light-top.png`。

最终 finish reviewer 的五部分返回为 `disposition: ship`，仅两项 `resolved`：浅深主题桌面及（390px）四字段占位文字可读；注册局部滚动使（720px）高桌面的提交及返回登录可达。此结论只限两项修复，不代表全站、真实注册提交、发布门禁或部署验收；成功/失败状态的描述来自当前代码，未将其冒充为本轮视觉复核结论。未固化夹具右上主题按钮、虚构资料及无效图，无新增位图资产。
