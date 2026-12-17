# 成员转移后自动回收公司模型 Key

此功能默认关闭，仅适用于公司账号后台、SQLite 和普通百炼北京业务空间。无需变更桌面版或数据库结构。回池只变更公司内部的分配关系，阿里云侧不删除、不停用、不重置累计用量。新公司的 Key、赠额、试用时间及转移流程均不变。

## 运营开通

1. 登录[百炼控制台](https://bailian.console.aliyun.com/)，进入公司 Key 所在的北京业务空间。在「运维管理 → 模型日志 → 日志投递配置」按向导授权日志服务角色、开通 SLS、创建日志库。只开审计日志投递，关闭推理日志。已有投递沿用原库，不修改百炼创建的索引。记录地域、业务空间 ID、Project、审计 Logstore、实际保留天数和连续投递起点。建议保留至少 30 天，任务最低要求 3 天。日志写入、查询、存储可能计费。[百炼说明](https://help.aliyun.com/zh/model-studio/model-log)
2. 在 [RAM 控制台](https://ram.console.aliyun.com/) 创建自定义策略。复制[只读策略模板](../deploy/company-accounts/sls-audit-read-policy.json)，将 ACCOUNT_UID 换为阿里云主账号 UID，PROJECT_NAME 与 AUDIT_LOGSTORE 换为上一步两个名称。只授权专用身份对该库执行 [log:GetLogStoreLogs](https://help.aliyun.com/zh/sls/developer-reference/api-sls-2020-12-30-getlogsv2)。无需 SLS 管理、写入、短信或百炼管理权限。读取权限覆盖整个指定日志库，务必只选审计库。
3. 优先使用由服务器安全下发、自动轮换的 RAM 角色临时凭证。没有角色接入时，可创建仅编程访问的独立 RAM 用户，绑定上述策略。服务器私密环境文件 /etc/kxcz-accounts/sls.env 由 root 持有、权限 0600，配置 ALIBABA_CLOUD_ACCESS_KEY_ID 与 ALIBABA_CLOUD_ACCESS_KEY_SECRET，临时身份另配 ALIBABA_CLOUD_SECURITY_TOKEN。不要使用主账号 AccessKey、短信凭证或百炼模型 Key。不要将密钥、日志原文或客户数据发到聊天或写进仓库。
4. 先用授权测试客户的一次短期凭证调用，对照百炼与 SLS 的请求 ID、业务空间 ID、母 Key ID 和总 Token。再检查带 X-DashScope-Custom-Data 的测试调用是否保留 extras.custom_data。若短期凭证无法归属母 Key、缺字段、查不到已知调用或投递曾中断，保持关闭。不要把空查询当成零用量。历史缺口无法靠开启投递自动补齐。

## 登记与试运行

每个身份独立登记。仅登记始终保存在公司后台且仅签发短期凭证的 Key。曾发给客户、泄露过、被其他服务使用或来源不明的母 Key 不可加入。每枚 Key 先在无在途调用时核对一次云端累计数，确定连续投递覆盖的起始秒 since 和这秒之前的累计总 Token 数 tokens。仅当确认是全新未用 Key 时才可填 0。旧客户已发生的用量不能清零。以下为占位配置，部署时写入服务器受保护的 /etc/kxcz-accounts/key-recycle.json。

```json
{
  "project": "replace-project",
  "logstore": "replace-audit-logstore",
  "workspace": "ws-replace",
  "retention_days": 30,
  "keys": {
    "REPLACE_KEY_ID": {"since": 1, "tokens": 0, "managed_only": false}
  }
}
```

用真实非敏感 ID 替换 REPLACE_KEY_ID，在来源和起始数确认后设置 managed_only 为 true。变更日志源、保留期或起算点时要先停任务并重新核对。配置不含密钥。配置 true 只选中该 Key，是否允许写库由启动参数另行控制。

1. 在服务器独立运行环境中安装与账号后台匹配的应用及可选依赖 aliyun-log-python-sdk==0.9.57，避免改变在线进程的依赖。核对 systemd 模板中的 Python 路径、服务账号及真实 SQLite 路径。严禁对客户端库执行。先按服务器备份规范做好备份。
2. 由已加载上述私密环境的运行环境执行只读检查。此命令不打开业务库、不调用模型，不代表可直接启用。对照已知测试请求和累计数，确认有日志且归属正确。

```sh
/opt/kxcz-accounts/recycle-venv/bin/python -m octop.infra.company_accounts.key_recycling --config /etc/kxcz-accounts/key-recycle.json
```

3. 先在隔离账库使用专用测试 Key 走完转移、回池、下一次分配并核对两代用量。经批准后仅登记第一枚受控试点 Key，安装 [service](../deploy/company-accounts/kxcz-key-recycle.service) 和 [timer](../deploy/company-accounts/kxcz-key-recycle.timer) 模板。仅 service 携带 --apply 并要求 authority 模式。每两分钟运行一轮，不并发启动副本。配置监控接收服务失败及 status=held 告警。在日志投递被停用、日志库被更换或保留期缩短前，先停止定时器。SLS 查询完整只代表查询本身完成，无法证明历史上没有漏投。投递中断时须暂停，按最后可信数据重建起始读数。

## 规则与异常处理

- 邀请未接受、仅接受未完成、仍有其他成员、已返回原公司、旧 Key 已禁用、人工隔离或已处置均不自动解绑。完成转移或退出并归档的空户停止签发新凭证，原绑定保留在待退役状态。隔离至少 30 分钟，并等待全部旧凭证到期再加 60 秒。签发悬而未决或过期时间未知时保留原绑定。
- 每日将至少已结束 24 小时的日志区间分两次查询，结果一致且间隔至少 5 分钟才向前推进累计数。按 request_id 去重，缺用量、冲突、查询不完整、无法分页或超出保存期均阻止推进。只处理审计元数据，持久化累计数、摘要及核对凭据，不保存原始日志。
- 确认审计可查、无异常调用后复用当前目录的模型校验。每个启用模型做 3 次合成请求，含工具调用及回传，产生少量按量费用。一次绑定只自动发起一轮，失败不循环扣费。等待所有验证记录归入同一 Key，验证短期凭证到期并加余量，两次用量快照间隔至少 5 分钟且一致。验证凭据限 15 分钟。顺利时通常在转移后约 42–46 分钟完成，受轮询、目录规模和投递延迟影响。
- 事务内再次核对客户、成员、绑定、凭证、模型目录与 Key 状态。关闭历史绑定并记录旧客户最终累计数，自动验证的用量只加入下一次分配的起算数。查 audit_log 的 company.model.key.auto_recycle 可核对两笔数。不会据此给客户新增试用、自动续费或重置阿里云配额。
- 查询故障由后续定时任务重查。校验中断、归属不符、过期、用量倒退等情况不会自动放行。在服务日志中按 key_id、status 与 reason 处理，仍可用原后台人工退役、验证和复用流程。若要暂停，停止 timer 及 service，核对是否已有成功回池并重新分配的记录，不自动撤销新客户绑定。发生泄露时应立即停用云端母 Key，按安全事件处置。
