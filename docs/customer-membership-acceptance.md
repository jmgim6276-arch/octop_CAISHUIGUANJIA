# 客户归属与 Key 管理验收记录

本记录对应 `codex/customer-membership-key-lifecycle`，不代表正式部署或客户发行。
需求依据：[已确认设计](customer-membership-key-design.html)。过程记录：[实现状态](customer-membership-implementation.json)。

| 验收范围 | 当前证据 | 结论与边界 |
| --- | --- | --- |
| 邀请、来源、转入、退出及移交 | `test_company_membership.py`、`test_company_membership_http.py`、`test_company_accounts.py` | 数据库及 HTTP 回归覆盖手机号匹配、重复邀请、不重复赠额、原期限恢复、角色及来源限制；本机客户端登录、邀请表单切换及成员页面已检查；完整交互变更流程仍属发行前验收 |
| 并发及 Key 生命周期 | `test_company_model_repo.py`、`test_postgresql_company_models.py` | PostgreSQL 隔离库 6 项通过；含取消与恢复竞争、签发中断、复用竞争和用量历史隔离；无真实上游停用操作 |
| 本人资料与任务身份 | `test_company_model_client.py`、`test_company_personal_export.py`、`test_personal_export_files.py`、`test_personal_export_remote.py`、`test_agent_manager.py` | 验证实际文件内容、身份映射、个人模型及会话保留；云端文件使用真实接口类型的替身验证，未连接真实云存储 |
| Linux | 冻结完整运行 5643 passed / 49 skipped；后续差异运行 117、42、25、154 passed | 最新运行逻辑有 Linux 差异验证；不是同一版本的一次完整运行，最后一组有 1 skipped |
| Windows | `dev.cmd check` 第 4 次运行 exit0；5458 passed / 246 skipped / 9 warnings | Ruff、格式、Mypy665、Go 测试及构建、前端生产构建均通过；第 3 次两个失败项未再出现 |
| 前端 | 303 文件 / 1526 测试通过；后续邀请、导出差异测试和候选生产构建通过 | 不能代替桌面及手机页面交互验收 |
| 候选包 | 最终 r2 包内 2351 应用文件、47372 暂存文件及内嵌载荷校验通过 | 1.0.4 为本地验收候选；未正式发放 |
| 旧版升级 | 旧包初始化的 schema25 完整配置，使用候选原生程序启动后升级至 schema27 | 用户偏好、专家、会话、文件 SHA-256、个人模型配置保留；原本机服务启动时间未变；不是客户电脑的系统级覆盖安装 |
| 邀请下载安装包 | 本机 8098 实际 HTTP 下载 432769636 字节，与候选包 SHA-256 相同 | HTTP 200、no-store、邀请状态不变；未执行下载文件，未向生产发放 |

最终候选安装包 SHA-256：
`125b26e6cdeabb1585082e92d0b70b242fb0400ebcb94ee61e3ddaa26d4a905a`。
本机证据位于 `.dev-state/membership-installer-r2/`、`.dev-state/mm2/u2/result.json`、
`.dev-state/membership-ui/real-installer-download-result.json`、`.dev-state/membership-windows-ship-4.log`。
这些本机日志不随仓库发布；相关回归测试随代码提交。

## 页面验收（2026-11-19）

用户批准的第 3 轮补验已完成。后台使用虚构客户分配 qa-0，客户→Key→客户双向定位和绑定历史显示正确，赠额未变。独立客户端 8099 经已批准滑块登录 demo-owner，查看邀请列表、个人邀请及公司创建账号表单切换、成员角色与操作入口、登录方式。

独立截图复核：已展示的桌面及 390px 手机区域无阻断性溢出或重叠。证据为 `.dev-state/membership-ui/r3-*.png`；桌面成员列表、部分表单按钮、手机 LDAP 内容等滚动位置未完整截图。第 2 轮空白手机截图不算通过证据。第三方渠道仍待配置，未调用真实模型或短信。

## 发行前剩余验收

- 受控账号完成邀请接受、转入、退出、移交、本人手机号重置及旧客户端会话完整交互矩阵；已有数据库/HTTP 回归不能代替完整安装客户端验收。
- 实际配置的云存储与代表性客户电脑上的系统级安装、覆盖升级及权限验收。
- 未展示滚动区域及剩余流程状态的视觉覆盖；继续补拍需获得额外轮次批准。
- 独立开发 PR 的代码审查；本记录不宣称已具备正式发放条件。

生产部署、合并、安装包发放和客户电脑验收均未执行。第三方登录渠道未接入时显示待接入，不声明可用。

提交钩子的后续运行曾在临时便携 Python 测试目录改名处出现 WinError5（5457 passed / 246 skipped / 1 failed）。同一目录随后无需改权限即可改名，独立重复 12 次通过。测试夹具仅对 Windows WinError5 增加最多 3 秒的原操作重试，不改产品权限、不复制替代迁移、不删除导入断言；针对性测试通过，完整提交钩子结果以实际提交是否成功及日志为准。
