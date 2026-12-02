---
name: kxcz-tax-risk-check-variant-7c257f63
description: 企业税务风险自查 Skill。当用户提出以下需求时触发：税务风险检测、税务风险分析、税务自查、税务合规检查、税务健康检查、企业税务风险、税负率分析、增值税风险、所得税风险、个人所得税合规、印花税合规、关联交易税务、现金流利润背离、发票合规、税务诊断、帮我查公司税务风险、税务问题排查、tax
  risk、tax compliance、企业微信税务通知、税务风险推送、定期税务巡检。
display_name: 税务风险自查（资料版本 2）
metadata:
  kxcz:
    category: tax-risk
    source_name: tax-risk-check
    source_content_sha256: 7c257f630ca89680266ab7cb9001536793c56f647d342bc1a6771d9cea7a57b4
    catalog_version: 2026.11.02
---

# 企业税务风险自查 Skill

## 目的

为企业提供系统性税务风险自查服务，覆盖增值税、企业所得税、个人所得税、印花税等主要税种，输出风险评分与整改建议，并可通过企业微信群机器人自动推送报告。

---

## 核心资源

- **知识库**：`references/tax_risk_knowledge.md` — 涵盖各税种风险指标、预警阈值、风险评分标准
- **企微集成**：`references/wecom_integration.md` — 企业微信机器人配置、消息格式、文件发送
- **执行脚本**：`scripts/tax_risk_check.py` — 完整的风险评估引擎 + 报告生成 + 企业微信推送

---

## 自查流程（SOP）

### Phase 1：信息采集

收集以下关键财务指标（用户未提供的跳过，脚本支持部分输入）：

| 指标 | 说明 | 对应参数 |
|------|------|---------|
| 增值税税负率 | 本期应纳税 / 含税收入 | `--vat-rate` |
| 进项增长率 | 进项税额同比变化 | `--input-growth` |
| 收入增长率 | 销售收入同比变化 | `--revenue-growth` |
| 红字发票占比 | 红字发票 / 全部发票 | `--red-invoice-ratio` |
| 利润率 | 利润总额 / 营业收入 | `--profit-rate` |
| 业务招待费占比 | 招待费 / 收入 | `--entertainment-rate` |
| 广告费占比 | 广告费 / 收入 | `--ad-rate` |
| 关联方往来款 | 余额（万元）| `--related-party-balance` |
| 员工平均月薪 | 元 | `--avg-salary` |
| 社保人数差异 | 员工数 vs 社保缴纳数 | `--staff-count` + `--social-insurance-count` |
| 未申报劳务报酬 | 万元 | `--labor-service-unpaid` |

### Phase 2：执行风险评估

使用 `scripts/tax_risk_check.py` 运行评估：

```bash
python3 ~/.openclaw/workspace/skills/tax-risk-check/scripts/tax_risk_check.py \
  --company "企业名称" \
  --vat-rate 0.8 \
  --profit-rate -3 \
  --related-party-balance 3000 \
  --output report.md
```

脚本会输出：
- 综合风险评分（0-100）
- 风险等级（🟢低 / 🟡中 / 🟠较高 / 🔴高）
- 各风险点详细说明及建议
- Markdown 格式完整报告

### Phase 3：分析补充

阅读 `references/tax_risk_knowledge.md` 补充：
- 行业参考基准（不同行业增值税税负均值）
- 未被脚本覆盖的定性风险（如发票三流一致性、留抵税额合理性）
- 税收优惠适用情况（研发加计扣除、小微企业优惠等）

### Phase 4：企业微信推送（可选）

若用户需要推送至企业微信群：

1. 确认已获取群机器人 Webhook URL
2. 在命令行追加 `--wecom-webhook <URL>` 参数
3. 脚本将自动发送精简 Markdown 摘要至指定群

详细配置参考 `references/wecom_integration.md`。

### Phase 5：输出报告

生成并提供给用户：
- Markdown 完整报告（可存为 `.md` 文件或直接在对话中展示）
- 企业微信推送摘要（风险评分 + Top 5 风险项 + 总结建议）
- 整改优先级排序（高分风险项优先）

---

## 风险等级对照

| 得分 | 等级 | 行动建议 |
|------|------|---------|
| 0-30 | 🟢 低风险 | 正常申报，定期复查 |
| 31-60 | 🟡 中等风险 | 内部自查，完善凭证 |
| 61-80 | 🟠 较高风险 | 聘请税务顾问，主动整改 |
| 81-100 | 🔴 高风险 | 立即整改，评估补税和处罚风险 |

---

## 注意事项

- 报告为自动化初步评估，不构成专业税务意见，高风险情形建议咨询持证税务师
- 脚本支持部分指标输入，未提供的指标不参与评分，不影响整体逻辑
- 企业微信推送的内容为精简摘要（Top 5 风险），完整报告通过 `--output` 保存
