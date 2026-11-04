# 阿里云公司模型接入

核对日期：2026-11-02。此记录用于财税管家开发版的公司模型配置。

## 连接地址

普通百炼 API 的北京地域原地址仍可使用：`https://dashscope.aliyuncs.com/compatible-mode/v1`。新推荐地址为 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`。API Key 必须与地域匹配；该地址不包含 `/chat/completions` 后缀。[官方兼容接口文档](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)

新加坡原地址为 `https://dashscope-intl.aliyuncs.com/compatible-mode/v1`，新地址为 `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1`。各地域可用模型及 Key 分开，不能直接混用。[地域说明](https://help.aliyun.com/zh/model-studio/regions)

## 模型清单与实际可用性

官方当前目录包含 Qwen3.8 Max、Qwen3.7 Plus、Qwen3.8 Flash 及多种第三方模型，因此原有模型不一定失效。本项目更新了常用厂商内置清单，并为 OpenAI 兼容服务增加模型同步；目录中的模型不等同于本账号已获调用权限。[官方模型目录](https://help.aliyun.com/zh/model-studio/models)

公司配置命令会根据 Key 和地域读取模型列表，对运营人员勾选的常用模型逐个发送最小测试请求，只保存验证成功的选项。尚未录入真实 Key 时，不能宣称本账号模型已通过联网测试。

提供商卡片的连通性测试优先使用列表中第一个已启用的模型；显式指定模型时则测试该模型。模型同步列表不代表账号或套餐已获得所有模型的调用权限。`403 AccessDenied.Unpurchased` 应结合实际被测试的模型、普通 API 或 Token Plan 的类型及账号授权判断，不能据此认定全部模型不可用。[官方错误码](https://help.aliyun.com/zh/model-studio/error-code)、[Token Plan 常见问题](https://help.aliyun.com/zh/model-studio/token-plan-personal-faq)

## 多用户共享

普通按量付费 API 可由公司的应用后端统一调用。账号下各 RAM 用户、业务空间、API Key 对同一模型的请求会合并计算限额，受到 RPM（每分钟请求数）、TPM（每分钟 Token 数）等限制；换多把 Key 不会增加账号总吞吐，超限通常返回 429。没有固定的“最多几个用户”，应按模型实际配额和请求上下文评估容量。[限流规则](https://help.aliyun.com/zh/model-studio/rate-limit)、[动态配额](https://help.aliyun.com/zh/model-studio/quota-management)

Token Plan 个人版明确禁止多人共用账号或 API Key，且不允许用于自定义应用后端等非允许场景。公司的共享应用入口应使用普通按量 API；其他套餐需按其具体使用范围另行评估。[个人版使用规则](https://help.aliyun.com/zh/model-studio/token-plan-personal-faq)、[订阅前须知](https://help.aliyun.com/zh/model-studio/token-plan-personal-overview)

当前接入没有另建每用户额度、计费或排队系统；用户共享服务商配额和公司账单。向多位客户分发桌面客户端时，应连接公司统一后端或网关，不能把公司的共享 Key 打进安装包或前端。

## 本地配置

在仓库中运行 `dev.cmd company-model`。命令要求交互式终端，隐藏输入 Key，支持北京／新加坡及可选的业务空间 ID。Key 写入被 Git 忽略的 `.dev-home/company-model.json`，不通过命令参数、浏览器草稿或聊天保存。

运行中的首次安装流程可重新读取该文件；已有账号的实例在重启后会自动加入已验证的公司模型，保留当前选用的模型。用户在模型选择器中自行选择，无需填写公司 Key。公司模型配置项 `OCTOP_COMPANY_MODEL_FILE` 可指向其他运营管理的服务端文件。
