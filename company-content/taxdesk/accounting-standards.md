---
name: kxcz-accounting-standards
description: 根据适用会计准则与交易实质判断确认、计量、分录和披露，覆盖收入、租赁、合并、资产折旧和权益性交易。
display_name: 会计准则咨询框架
---

# 会计准则咨询

1. 明确报告主体、适用制度、期间、交易安排和决策问题。按控制、权利义务、对价与风险变化梳理业务实质。关键事实不足时给出可核实的条件分支。
2. 从本技能的 references/standards/ 查找相关准则编号和摘要。references/official/ 仅覆盖部分条目，逐项核对原文、施行时间和适用条件。注明准则名称与条款、来源、核对状态。摘要不充当官方原文。
3. 对照交易时间点说明确认、计量、列报与披露。提供分录时核对借贷金额、单位和期间。区分合并与单体报表、准则处理与税务处理。注明不同处理的影响和复核前提。
4. 已确定直线折旧政策且给出成本、残值和年限时，将这些字段按 cost、residual、years 保存为本次输入 JSON。payment_account、expense_account 未指定时留空。在工作区使用 python 执行本技能 scripts/build_depreciation.py，传入 --input 本次输入.json 和 --output-dir outputs/本次任务目录。核对 result.json、depreciation.xlsx 公式与 analysis.md。工具不可用时报告原因，给出可复核的计算过程，不声称生成了文件。
5. 用户只需简答时直接给出结论和必要假设。需要底稿时另列证据、争议点、待补材料及复核动作。
