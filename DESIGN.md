---
name: "财税管家"
description: "延续凯旋创智现有主题的专业业务工作台；共享壳层、客户管理、公司内容及程序更新的已实现视觉规则。"
colors:
  brand-rose-light: "#E85D75"
  brand-rose-hover-light: "#D14A62"
  brand-rose-dark: "#F08B9A"
  brand-rose-hover-dark: "#F5A8B4"
  customers-rose-light: "#B83A50"
  customers-rose-hover-light: "#9F2D43"
  customers-rose-active-light: "#8B263B"
  customers-placeholder-light: "#626976"
  customers-placeholder-dark: "#AEB3BF"
  customers-danger-light: "#B42336"
  customers-danger-hover-light: "#932037"
  customers-danger-active-light: "#7A1B2E"
  customers-danger-dark: "#FFA6A3"
  customers-danger-hover-dark: "#FFCECB"
  fn-bg-container-light: "#ffffff"
  fn-bg-layout-light: "#f5f6f8"
  fn-bg-secondary-light: "#f7f8fa"
  fn-text-primary-light: "#111827"
  fn-text-secondary-light: "#4b5563"
  fn-border-primary-light: "#e5e7eb"
  fn-border-secondary-light: "#f3f4f6"
  antd-input-border-light: "#d9d9d9"
  fn-bg-container-dark: "#141414"
  fn-bg-elevated-dark: "#1e1e1e"
  fn-bg-layout-dark: "#0e0e0e"
  fn-text-primary-dark: "rgba(255, 255, 255, 0.9)"
  fn-text-secondary-dark: "rgba(255, 255, 255, 0.6)"
  fn-border-secondary-dark: "rgba(255, 255, 255, 0.05)"
  antd-container-dark: "#0f1117"
  antd-elevated-dark: "#1a1c28"
typography:
  title:
    fontSize: "20px"
    fontWeight: 600
    lineHeight: "28px"
  customer-name:
    fontSize: "16px"
    fontWeight: 600
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", "Noto Sans SC", sans-serif'
  control:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Noto Sans', sans-serif, 'Apple Color Emoji', 'Segoe UI Emoji', 'Segoe UI Symbol', 'Noto Color Emoji'"
    fontSize: "14px"
    lineHeight: 1.5714285714285714
  control-mobile:
    fontSize: "15px"
    lineHeight: 1.5333333333333334
  label:
    fontSize: "13px"
  evidence:
    lineHeight: 1.8
rounded:
  fn-radius-sm: "5px"
  fn-radius-md: "8px"
  fn-radius-lg: "12px"
  control: "10px"
  control-small: "6px"
spacing:
  compact: "8px"
  small: "12px"
  medium: "16px"
  row: "20px"
  section: "24px"
  page-inline: "32px"
components:
  button-primary-customers:
    backgroundColor: "{colors.customers-rose-light}"
    textColor: "{colors.fn-bg-container-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 15px"
    typography: "{typography.control}"
  button-primary-customers-hover:
    backgroundColor: "{colors.customers-rose-hover-light}"
  button-primary-customers-active:
    backgroundColor: "{colors.customers-rose-active-light}"
  button-primary-customers-dark:
    backgroundColor: "{colors.brand-rose-dark}"
    textColor: "{colors.antd-elevated-dark}"
    rounded: "{rounded.control}"
    height: "32px"
  button-default:
    backgroundColor: "{colors.fn-bg-container-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 15px"
    typography: "{typography.control}"
  input-customers:
    backgroundColor: "{colors.fn-bg-container-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "4px 11px"
    typography: "{typography.control}"
  navigation-item:
    rounded: "{rounded.fn-radius-md}"
    height: "40px"
    padding: "0 12px"
  tag:
    rounded: "{rounded.control-small}"
  page-content:
    backgroundColor: "{colors.fn-bg-container-light}"
    rounded: "{rounded.fn-radius-md}"
    padding: "24px"
  customer-row:
    padding: "20px 0"
---

# Design System: 财税管家

## Overview

**Creative North Star: "可读的业务台账"**

界面延续现有的中性工作区、玫瑰色强调、系统字体和 Ant Design 控件。视觉的任务是让顾问辨认客户、阅读资料、理解状态并执行操作；公司与产品身份由凯旋创智、财税管家及既有蓝色地球标识承担。

桌面界面由侧边导航、固定标题区和内部滚动的内容面板组成。内容以文字层级、间距、浅分隔线和少量状态标签组织。移动端保留相同的信息关系，缩减边距，让动作和元数据换行。

本文件为代码扫描记录，覆盖共享壳层及已完成的客户管理扩展，不代表所有历史页面已统一或完成可访问性验收。依据为 `dashboard/src/styles/{theme-vars.css,themePalettes.ts,layout.css}`、`App.tsx`、`layouts/{PageShell,Sidebar}`、`pages/Customers/`，以及 `.impeccable/review/customers-20261106/` 中的六张桌面/移动截图。产品身份约束见 `PRODUCT.md`；客户页面的任务顺序保留在 `.impeccable/surfaces/route-customers.md`。

公司内容管理的增补依据为 `dashboard/src/pages/CompanyContent/` 及 `CompanyAccounts` 中的管理员“内容更新”入口。它继承[软件账号控制台的局部主题与壳层](dashboard/src/pages/CompanyAccounts/DESIGN.md)，在既有世界内增加平面列表、编辑器和发布预览；具体任务顺序与截图边界见[内容管理表面记录](.impeccable/surfaces/dashboard-src-pages-companycontent.md)。该记录只描述本次界面扩展，不代表客户端安装、线上部署或全平台发布验收。

客户端内容更新沿用 SkillPackages 的标题动作与 Ant Design 抽屉。其[表面记录](.impeccable/surfaces/dashboard-src-pages-skillpackages-contentupdatedrawer.md)保存组件行为、局部按钮覆盖和两轮模拟数据截图的边界；本次视觉结论仅覆盖安装耗时提示与文字对比度两项修正，应用/API 安装验证另行记录。

客户端启动提醒与登录等待沿用共享主题变量及现有登录布局；[启动反馈表面记录](.impeccable/surfaces/dashboard-src-components-companycontentupdateprompt.md)保存两项新增反馈的代码依据、首轮 `ship` 结论与六张中文浅色组件截图。该结论不覆盖真实 MainLayout 集成、账号、验证码或安装流程，也不扩展既有内容管理与更新抽屉的评审范围。

专家技能复制沿用既有 Ant Design Modal 与信息 Alert，按技能包来源说明更新关系；[复制说明表面记录](.impeccable/surfaces/dashboard-src-pages-agent-skills-components-skillpackagestab.md)保存公司更新与个人修改的文案分支、四张有效模拟截图及两轮评审后的 `ship` 结论。该记录不扩展此前表面的评审范围或预算。

公司程序更新继续使用账号控制台、平面发布台账和既有设置入口；[程序更新表面记录](.impeccable/surfaces/dashboard-src-pages-companyprogram-index-tsx.md)保存上传、试点、正式发布、确认撤回及客户端后台下载和手动重启的实现。最终 `ship` 只覆盖正式版本状态安全、局部重启按钮对比度和预览主题上下文三项修正，共使用两轮复核；六张模拟数据截图不证明实际安装、性能或生产发布。

公司模型管理继承同一账号控制台主题、系统字体及 Ant Design 控件；[公司模型表面记录](.impeccable/surfaces/route-company-accounts.md#company-model-panels-2026-11-17)记录 Key 池、模型目录与客户赠额面板。两轮视觉复核的 `ship` 仅确认“已有赠额但未分配 Key”修复，不代表整个表面、注册、成员、聊天、后台或安装验收。

**Key Characteristics:**

- 中性底色与玫瑰色交互强调。
- 系统字体与清晰、紧凑的业务层级。
- 固定壳层、内部滚动和轻分隔内容。
- 沿用 Ant Design 表单、标签、页签与抽屉。
- 客户管理的对比度修正保持在页面作用域。
- 公司内容管理复用控制台主题，桌面并列选择与编辑，移动端按当前层级单栏显示。

## Colors

共享壳层以中性灰白或深灰为底；玫瑰色表达品牌与交互，状态颜色保留业务含义。前言中的值是规范，以下描述说明作用域。

### Primary

- **品牌玫瑰色**：`brand-rose-*` 是默认 rose 调色板在 `themePalettes.ts` 中的浅色、深色及悬停色。其他既有调色板与用户自定义色仍由原主题系统解析。
- **客户管理深玫瑰色**：`customers-rose-*` 仅用于客户页面在浅色 rose 模式下的主按钮、链接与页签等 Ant Design 主色状态。深色 rose 模式继承全局明亮玫瑰色背景，主按钮文字使用 `antd-elevated-dark`。

### Neutral

- **纸白与浅灰工作区**：`fn-bg-container-light` 用于内容面，`fn-bg-layout-light` 用于外围，`fn-bg-secondary-light` 用于次级底面。
- **墨色与次级灰**：`fn-text-primary-*` 和 `fn-text-secondary-*` 用于自定义内容的正文与元数据。`fn-border-*` 用于壳层边界和重复条目的分隔。
- **深灰壳层**：`fn-bg-container-dark`、`fn-bg-elevated-dark`、`fn-bg-layout-dark` 属于 CSS 自定义属性体系。Ant Design 深色控件则由 `App.tsx` 使用 `antd-container-dark` 和 `antd-elevated-dark`；两组来源并存。
- **客户管理占位文字**：`customers-placeholder-*` 是该页面嵌套主题中的浅色与深色输入占位文字，不能从全局低对比占位色反推。
- **控件描边**：`antd-input-border-light` 是已安装 Ant Design 根据应用主题生成的浅色控件边框；自定义条目的分隔仍使用 `fn-border-secondary-*`。

客户管理的错误与危险操作使用 `customers-danger-*`；深色激活态与默认危险色相同。警告、归档状态及跟进状态继续使用 Ant Design 的语义组件和文字，不构成额外品牌色。

侧车文件中的八级色阶为预览合成值，不是应用新增的颜色 token；前言与上述源码继续提供实际实现值。

**The Scoped Accent Rule.** 客户管理的深玫瑰色与占位文字修正由嵌套 ConfigProvider 承担；共享壳层与其他页面继续使用既有主题解析。

公司内容管理继承 `CompanyAccounts` 的嵌套 ConfigProvider：主色、危险色、占位文字和表单说明的明暗值沿用该控制台局部设计记录，未新增调色板。内容选中底色、自定义边框与元数据仍引用共享 `--fn-primary-bg`、`--fn-border-primary` 和 `--fn-text-secondary`；不要将其误记为客户页面的条件式 rose 覆盖。

程序发布台账继承同一账号控制台主题；客户端重启安装按钮使用组件作用域内的浅色深玫瑰色配白字、深色浅玫瑰色配深字。默认与悬停配色的实际值保留在程序更新表面记录和侧车片段，主色系统不因该按钮扩展。

## Typography

**Body Font:** `body` 记录 `layout.css` 的系统字体栈。**Control Font:** `control` 记录 Ant Design 的系统字体栈；应用没有引入新的字体文件。中文由可用系统字体回退。

文字以业务阅读为主，没有独立的展示大字角色。页面标题、客户名称、控件和说明之间通过适度的字号与字重差异建立层级。

### Hierarchy

- **Title**：`title` 用于 PageShell 的固定页面标题。
- **Customer name**：`customer-name` 用于客户列表的文字链接，允许长名称换行。
- **Body / Control**：普通内容沿用系统排字；Ant Design 控件在桌面使用 `control`，移动端使用 `control-mobile`。移动主题还设置较大的次级字号和控件高度。
- **Label**：`label` 用于 PageShell 的次级说明；颜色使用控件的次级文字角色。
- **Evidence**：`evidence` 用于资料摘录和概况长文本，最大行宽为（75ch）；摘录继承正文而非代码字体，并保留原换行。

**The Reading Hierarchy Rule.** 用页面标题、客户名称、正文和元数据表达层级；长资料通过行距与行宽保持可读，不增加装饰性展示标题。

公司内容管理沿用控制台的标题、当前条目和元数据层级。源码编辑使用系统等宽栈 `ui-monospace, Consolas, monospace`；它只服务可编辑资源正文，名称、说明及发布记录继续使用系统正文字体。没有新增字体文件或展示字型。

## Layout

共享 PageShell 在桌面使用横向外边距（32px）、顶部外边距（24px）和内容内边距（24px）。标题区与内容区之间留（24px）。标题固定，内容面板承担滚动；底部安全区根据内容是否固定放在相应滚动区域。

移动判断为视口宽度小于（768px），对应 CSS 的（767px）上限。PageShell 的外边距、顶部和内容内边距均缩到（12px）。多按钮页面可显式启用 `stackActionsOnMobile`，将动作放在标题下面；客户管理已启用，其他页面不会自动改变。

共享间距以（8px）、（12px）、（16px）、（24px）为主。客户管理列表与资料条目使用（20px）上下留白，按钮组间隔（8px），工具栏间隔（12px）。搜索框最大宽度（320px）。在（600px）及以下，客户行与跟进行改为纵向排列；动作和来源标题可换行，长内容允许断词。

桌面侧边栏可展开或收起；移动端通过顶部菜单打开覆盖式导航。内容页保持可用宽度，宽表格在其自身容器滚动。页签继续由 Ant Design 处理窄屏溢出。

公司内容管理位于独立账号控制台的滚动主容器中，不使用 PageShell 固定标题。桌面内容工作区按 `minmax(250px, 1fr) minmax(0, 2fr)` 分成列表和编辑区；列表内边距（20px）、编辑区内边距（24px），以一条竖线分隔。列表限制高度并在内部滚动。移动断点仍为（767px）：只显示列表或当前编辑器，编辑器提供返回按钮；列表取消高度限制，编辑区内边距缩为（20px 16px），动作与草稿字段换行。源码框在窄屏继续保留可读的编辑高度，不能随父布局压成单行。

客户端启动提醒使用可换行的横向布局，消息区域允许长版本号断行，图标不压缩，动作组在剩余宽度不足时另起一行。该组件按内容宽度自然换行，没有新增全局断点；登录等待段落置于提交按钮下方，随现有表单宽度排版。

程序更新的上传表单位于版本台账之前，复用内容管理的纵向标签与可换行字段组。台账行上下留白（24px）、信息与动作间隔（20px），版本信息允许长内容断行，动作间隔（8px）并自然换行；窄屏沿用（767px）断点。客户端面板最大宽度（760px），用（16px）间距排列当前版本、下载状态、说明与动作，正文行高（1.7），更新说明保留原换行；操作组使用可换行的 Space。

公司模型的局部表单采用等宽双栏、列间距（20px），在（640px）及以下变为单栏；该断点只属于模型面板，不替换控制台的移动断点。表单容器内边距为（20px），窄屏为（16px），使用共享容器底色、细边框与（12px）圆角；Key、模型及版本记录保持平面分隔，行内动作自然换行。

## Elevation & Depth

客户台账主体是平的：内容面与外围底色区分层次，重复条目依靠轻分隔线组织，没有逐条卡片阴影。共享系统仍定义低到高的柔和阴影，Ant Design 的按钮、弹层和抽屉保留各自的默认或应用主题阴影；这不是全局禁用阴影的系统。

### Shadow Vocabulary

- **共享微弱阴影**（`--fn-shadow-xs`）：浅色为 `0 1px 2px rgba(0, 0, 0, 0.04)`，用于轻微表面分离；深色由同名变量切换。
- **共享卡片阴影**（`--fn-card-shadow-normal`）：由主题变量提供，用于既有卡片；客户列表条目不使用它。
- **Ant Design 深色弹层**：`App.tsx` 配置基础阴影 `0px 4px 6px 0px rgba(0, 0, 0, 0.3)`，次级阴影 `0px 12px 24px -16px rgba(0, 0, 0, 0.2), 0px 8px 40px 0px rgba(0, 0, 0, 0.3)`。

**The Quiet Ledger Rule.** 客户与来源的重复条目用间距和分隔线分组；把弹层深度留给实际覆盖内容的控件。

状态切换沿用 `--fn-transition-fast` 与 `--fn-transition`。客户页面使用原生页签与抽屉过渡，没有页面入场编舞。阴影、过渡及断点的扩展值记录在 `.impeccable/design.json`。

公司内容列表、发布记录和设备回执同样以轻边框与留白组织。选中行使用淡色底，发布预览保留 Ant Design Modal 的覆盖层深度。内容行背景过渡为（160ms ease-out）；减少动态效果时停用，加载骨架的动画限制继承账号控制台。

## Shapes

采用柔和圆角矩形。共享 `fn-radius-*` 提供小、中、大圆角，PageShell 内容与侧边导航使用中圆角。Ant Design 的基础圆角由 `App.tsx` 单独设置为 `control`，小尺寸控件及标签由组件算法得到 `control-small`，不要把这些值误当成一个统一半径。

分隔线是轻量结构，不承担强调作用。客户条目没有独立圆角容器；标签、输入框和按钮保留控件自身的边界与形状。图标使用现有 Lucide SVG 系统。

## Components

### Buttons

动作清晰、尺寸紧凑，沿用 Ant Design 的主按钮、默认按钮、链接和 danger 变体。桌面常规高度（32px），移动端常规高度（36px）；小按钮由组件算法处理。主按钮使用页面当前主题，轻操作使用描边或链接，危险操作保留危险色和确认流程。悬停、激活与键盘焦点由组件样式提供。

### Chips

客户标签与归档状态使用 Ant Design Tag 的轻底色、细边框和小圆角。状态可以有语义色，但同时有可读文字；普通标签不模拟主操作按钮。

### Cards / Containers

共享 PageShell 提供一个中性内容面，采用 `page-content` 的圆角与内边距，移动端内边距缩小。客户行、来源行和跟进行直接排列在内容面内；共享系统其他页面的卡片继续使用现有卡片变量。

### Inputs / Fields

搜索、选择、文本和多行字段使用 Ant Design。浅色输入面为白色、边界为控件描边；悬停与焦点跟随当前主色。客户页面使用专门的占位文字和错误色。创建与编辑采用纵向标签的 Form，抽屉标题区保留保存动作；必填与校验由现有表单反馈呈现。

### Navigation

共享侧边导航的条目为带 SVG 图标的圆角行，默认中性文字，悬停使用侧栏悬停底色，当前项使用主题色文字与淡色底。移动端通过覆盖式侧栏显示。页面内部使用 Ant Design Tabs，当前页签以主色文字和底线标识。

### Customer ledger and source evidence

客户台账将名称链接、类型/行业/标签、资料和跟进数量与查看动作组成单行，窄屏改为纵向。资料条目使用图标、文件名或对话名、状态标签、原文摘录与动作组；长摘录可以展开，原始对话与原件有相应跳转或预览入口。AI 总结、来源引用和人工备注分别呈现，不能靠颜色暗示它们具有相同证据地位。

### Company model administration

模型面板沿用控制台的页签、纵向标签表单、状态标签、确认弹层、错误/成功 Alert 与加载 Skeleton。标题为（24px / 600），局部窄屏缩为（22px）；次级说明行高（1.7）、最大行宽（75ch），长标识允许断行。Key 池、模型目录与版本历史行的上下留白为（20px），不增加逐行阴影；编辑器的模型分组采用 fieldset 与 legend。赠额输入占满所在列，数值是人工设置的总赠额，不能呈现为实时余额。具体状态、保存保护和截图覆盖见表面记录；控制台现有按钮、焦点与主题算法继续提供交互状态。

### Company content selection and editor

内容条目是带名称与两行说明的原生按钮，以 `aria-pressed` 标识选择；选中底面和键盘焦点沿用控制台主题。一个带圆角的工作区容纳列表与编辑器，条目本身保持平面分隔。基本信息使用纵向标签表单；说明与资源通过文件选择器进入多行源码框，支持纵向调整大小。保存状态以文字和 `role="status"` 呈现，保存/放弃动作在编辑区底部分组；未保存或忙碌时禁用会切换当前编辑上下文的入口。

### Company content feedback and release preview

加载、空内容、无搜索结果及错误分别复用 Skeleton、Empty 和 Alert。错误优先使用已翻译的业务错误码；无可用翻译时呈现与加载、读取文件、保存或发布动作匹配的本地化说明。加载失败保留重试，禁止把传输诊断原文用作操作指引。

发布预览用折叠文件清单展示新增、修改与移除项，版本说明有可见的必填标签和填写提示，并关联 `aria-required` / `aria-describedby`。说明为空时发布按钮禁用；发布中限制关闭。发布记录与客户回执使用平面分隔行、文字状态及服务器时区的时间。该组件记录不扩展为客户端安装或内容分发完成的证明。

### Client content update drawer

客户端更新复用 Ant Design Drawer、Typography、Space 和语义 Alert。安装前的说明与安装中的提示都明确告知可能需要几分钟，并要求保持软件运行；下载大小使用默认文字前景，保留作为安装决策依据的可读性。安装主按钮的对比度修正仅由包围该按钮的 ConfigProvider 承担，不扩展为全局主色；局部数值及版本、回执、重试状态见表面记录。此组件没有新增字体、图像或展示层级。

指定旧版本恢复作为抽屉内的次级操作：先加载历史、选择版本并阅读说明，再勾选包含原版本、目标版本和本机全部账号范围的确认。错误指引应明确对应可以清除错误的操作；恢复失败使用“重新加载旧版本”，随后重新确认。危险操作的文字对比度通过仅包围恢复按钮的深浅主题 ConfigProvider 修正，沿用原控件结构；具体颜色和两轮组件复核边界留在表面记录，不扩展为全局错误色。

### Client startup update reminder

启动提醒是正文色文字、共享抬高底面和底部分隔线组成的内联通知。消息使用 `role="status"` 与 `aria-live="polite"`；更新图标作为装饰，不代替文字。前往技能包的下划线链接和有可访问名称的关闭按钮保留至少（44px）高度，关闭按钮宽度也为（44px）；悬停使用次级底色，键盘焦点使用正文色轮廓。提醒提供查看更新与本次关闭两个动作，安装由既有更新入口另行确认；版本与会话规则留在表面记录中。

### Company login pending feedback

公司客户端登录等待沿用原登录卡片、品牌和按钮加载状态，在按钮下增加次级正文色、（14px）字号、（1.6）行高的实时状态段落。文案说明正在验证账号并准备工作区、首次使用可能需要几分钟、应保持窗口打开及完成后自动进入，不显示推算百分比。等待期间禁止重复提交和修改当前凭据；失败后保留输入并恢复重试。这里只固化新增反馈，不将原登录页的其他视觉细节作为本轮新标准。

### Skill copy guidance

专家技能复制弹窗在技能选择列表前保留带图标的信息 Alert。`created_by === "company-content"` 时，中英文说明明确：安装公司内容更新后，未修改的技能副本随之更新，已修改的技能保留个人版本；其他来源继续显示原独立快照说明。文案按来源区分更新条件，沿用既有样式、选择控件和复制动作，没有新增视觉 token 或图像资产。

### Company program release and client update

管理员上传安装包、版本与必填更新说明后，版本以文字、语义 Tag、平台、说明和动作组成平面台账。试点客户选择和发送动作只属于测试版本；正式版本只保留经 Popconfirm 确认的撤回动作。正式发布也需确认。上传与状态切换时保留现有忙碌和禁用反馈，不增加独立装饰卡片。

公司客户端设置显示当前版本、按服务返回字节数计算的下载进度、校验状态、准备就绪的版本与说明。准备就绪后由用户保存工作、结束任务并手动重启安装；仍有任务或终端时显示错误并保留再次操作入口。工作区顶部的 Ant Design 信息 Alert 只引导前往软件更新设置。重启按钮的文字与填色修正限于 `CompanyProgramUpdate`；尺寸、圆角、加载、禁用与键盘焦点继续继承现有 Ant Design 控件。该扩展沿用系统字体和品牌资产，模型配置保持冻结。

## Do's and Don'ts

### Do:

- **Do** 延用共享壳层、主题解析和 Ant Design 控件。
- **Do** 保留凯旋创智、财税管家及用户确认的蓝色地球品牌资产。
- **Do** 在客户页面维持局部主题修正，并验证浅色和深色下的文字状态。
- **Do** 让长名称、来源摘录与动作组在窄屏换行。
- **Do** 用标签文字、表单反馈和确认动作表达业务状态。
- **Do** 在内容编辑中保留多行阅读、移动返回、保存状态及明确的必填说明。
- **Do** 让内容错误提示匹配失败动作，并提供当前页面已有的恢复入口。
- **Do** 在客户端安装前与安装中保留耗时说明，并让下载大小保持正文级可读性。

### 财税工作台

沿用客户管理页的客户选择器和明细分隔线。桌面并排显示参数与测算结果，窄屏按填写顺序单列展示。金额输入占满所在列，结果金额右对齐并保留两位小数。商机管理统一从专家页进入，对话中分别列明销售、复核与履约事项。

### Don't:

- **Don't** 把客户页面的局部颜色覆盖写入全局调色板。
- **Don't** 为这次客户管理扩展替换字体、品牌标识或主要壳层布局。
- **Don't** 把重复客户或来源条目改成每条都有阴影的独立卡片。
- **Don't** 把全局低对比占位色当作新表单的可读性标准。
- **Don't** 把内容列表、发布记录或设备回执变成逐条带阴影的装饰卡片。
- **Don't** 把技术错误原文或未说明原因的禁用动作作为内容管理的新交互规范。

未固化项：既有全局低对比占位色、导航分组的小型标签排字和其他历史页面的一次性装饰不作为新表面的规范；本轮截图是验收证据，不是发布用图像资产，也没有新增发布用位图。
