#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
民间非营利组织审计工作底稿自动化生成脚本
===========================================
按审计期间核对适用会计制度及审计准则；本脚本生成Markdown程序框架，不直接填充Excel金额
生成完整的8大板块80+个审计工作底稿模板

用法:
    python generate_working_papers.py --mode full --output_dir ./output --client_info client.json
    python generate_working_papers.py --mode template_only --output_dir ./output
    python generate_working_papers.py --mode board --board Z --output_dir ./output
    python generate_working_papers.py --mode subject --subject ZA --output_dir ./output
"""

import argparse
import json
import os
import sys
from pathlib import Path
from datetime import datetime

# 默认客户信息模板
DEFAULT_CLIENT_INFO = {
    "org_name": "（被审计单位名称）",
    "credit_code": "（统一社会信用代码）",
    "org_type": "待确认",
    "audit_period": "待确认",
    "balance_date": "待确认",
    "project_name": "年度财务报表审计",
    "firm_name": "（会计师事务所名称）",
    "preparer": "（编制人）",
    "preparer_date": "（编制日期）",
    "reviewer": "（复核人）",
    "reviewer_date": "（复核日期）",
    "is_first_year": "待确认",
    "registration_cert_expiry": "（民政登记证有效期）",
    "tax_exemption_expiry": "（免税资格有效期）",
    "has_trust_agency": "待确认",
    "is_leadership_change": "待确认"
}

# 板块信息
BOARDS = {
    "ML": {"name": "底稿总目录", "dir": "ML-底稿总目录"},
    "A": {"name": "初步业务活动", "dir": "A-初步业务活动"},
    "B": {"name": "风险评估", "dir": "B-风险评估"},
    "C": {"name": "控制测试", "dir": "C-控制测试"},
    "Z": {"name": "资产类实质性程序", "dir": "Z-资产类实质性程序"},
    "F": {"name": "负债类实质性程序", "dir": "F-负债类实质性程序"},
    "Q": {"name": "净资产类实质性程序", "dir": "Q-净资产类实质性程序"},
    "S": {"name": "收入类实质性程序", "dir": "S-收入类实质性程序"},
    "T": {"name": "费用类实质性程序", "dir": "T-费用类实质性程序"},
    "HZ": {"name": "询证函", "dir": "HZ-询证函"},
    "D": {"name": "其他项目", "dir": "D-其他项目"},
    "E": {"name": "业务完成阶段", "dir": "E-业务完成阶段"}
}

# A类底稿清单
A_PAPERS = [
    {"code": "A-001", "name": "业务承接/保持评价表"},
    {"code": "A-002", "name": "独立性评价表"},
    {"code": "A-003", "name": "审计业务约定书"},
    {"code": "A-004", "name": "总体审计策略"},
    {"code": "A-005", "name": "具体审计计划"},
    {"code": "A-006", "name": "重要性水平确定表"},
    {"code": "A-007", "name": "审计风险评估程序"}
]

# B类底稿清单
B_PAPERS = [
    {"code": "B-001", "name": "了解被审计单位及其环境"},
    {"code": "B-002", "name": "了解组织架构和治理结构"},
    {"code": "B-003", "name": "了解适用法规环境"},
    {"code": "B-004", "name": "企业层面内控了解"},
    {"code": "B-005", "name": "货币资金循环内控了解"},
    {"code": "B-006", "name": "捐赠收入循环内控了解"},
    {"code": "B-007", "name": "会费收入循环内控了解"},
    {"code": "B-008", "name": "政府补助循环内控了解"},
    {"code": "B-009", "name": "费用支出循环内控了解"},
    {"code": "B-010", "name": "采购与付款循环内控了解"},
    {"code": "B-011", "name": "项目组讨论纪要"},
    {"code": "B-012", "name": "风险评估汇总表"},
    {"code": "B-013", "name": "特别风险-舞弊风险"},
    {"code": "B-014", "name": "特别风险-违反法规风险"},
    {"code": "B-015", "name": "特别风险-持续经营评估"}
]

# C类底稿清单
C_PAPERS = [
    {"code": "C-001", "name": "控制测试总体计划"},
    {"code": "C-002", "name": "货币资金循环控制测试"},
    {"code": "C-003", "name": "捐赠收入循环控制测试"},
    {"code": "C-004", "name": "会费收入循环控制测试"},
    {"code": "C-005", "name": "政府补助循环控制测试"},
    {"code": "C-006", "name": "费用支出循环控制测试"},
    {"code": "C-007", "name": "采购与付款循环控制测试"},
    {"code": "C-008", "name": "控制测试结果汇总与评价"}
]

# Z类科目清单
Z_SUBJECTS = [
    {"code": "ZA", "name": "货币资金", "special": "含受托代理资金专户、银行存款函证、现金盘点"},
    {"code": "ZB", "name": "短期投资", "special": "投资合规性、公允价值"},
    {"code": "ZC", "name": "应收账款", "special": "应收捐赠款、关联方应收"},
    {"code": "ZD", "name": "其他应收款", "special": "暂借款、保证金、备用金、关联方"},
    {"code": "ZE", "name": "预付账款", "special": "预付采购款合理性"},
    {"code": "ZF", "name": "存货", "special": "实物监盘、发出计价方法"},
    {"code": "ZG", "name": "待摊费用", "special": "摊销期限合理性"},
    {"code": "ZH", "name": "长期股权投资", "special": "投资合规性（非营利性限制）"},
    {"code": "ZI", "name": "固定资产及累计折旧", "special": "折旧方法、减值测试"},
    {"code": "ZJ", "name": "在建工程", "special": "完工进度、资本化利息"},
    {"code": "ZK", "name": "无形资产", "special": "摊销方法、减值"},
    {"code": "ZL", "name": "受托代理资产", "special": "代管资金收支、受托代理协议、与自有资金区分"},
    {"code": "ZM", "name": "长期待摊费用", "special": "摊销期限"},
    {"code": "ZN", "name": "其他资产", "special": ""}
]

# F类科目清单
F_SUBJECTS = [
    {"code": "FA", "name": "短期借款", "special": "借款合规性、用途限制"},
    {"code": "FB", "name": "应付账款", "special": "函证、账龄分析"},
    {"code": "FC", "name": "其他应付款", "special": "暂收款、保证金、关联方"},
    {"code": "FD", "name": "应交税金", "special": "增值税、企业所得税、免税计算"},
    {"code": "FE", "name": "预收账款", "special": "预收会费、预收捐赠"},
    {"code": "FF", "name": "长期借款", "special": "借款合规性、还款计划"},
    {"code": "FG", "name": "受托代理负债", "special": "与受托代理资产平衡验证"},
    {"code": "FH", "name": "其他负债", "special": ""}
]

# Q类科目清单
Q_SUBJECTS = [
    {"code": "QA", "name": "限定性净资产", "special": "限定条件识别、解除限定合规性、用途变更审批"},
    {"code": "QB", "name": "非限定性净资产", "special": "余额合理性、是否被挪用于限定用途"},
    {"code": "QC", "name": "净资产变动表", "special": "与业务活动表净资产变动额核对"},
    {"code": "QD", "name": "净资产重分类明细", "special": "限定→非限定重分类的合规性"}
]

# S类科目清单
S_SUBJECTS = [
    {"code": "SA", "name": "捐赠收入", "special": "捐赠协议审查、捐赠承诺确认、实物捐赠估值、限定性分类"},
    {"code": "SB", "name": "会费收入", "special": "会费标准合规性（会员大会通过）、减免管理"},
    {"code": "SC", "name": "提供服务收入", "special": "收入确认时点、成本配比"},
    {"code": "SD", "name": "政府补助收入", "special": "补助协议审查、专款专用、结余处理"},
    {"code": "SE", "name": "商品销售收入", "special": "非主营业务合规性（非营利性限制）"},
    {"code": "SF", "name": "投资收益", "special": "投资合规性、收益归属"},
    {"code": "SG", "name": "其他收入", "special": "真实性、完整性"},
    {"code": "SH", "name": "收入截止测试", "special": "跨期收入确认"}
]

# T类科目清单
T_SUBJECTS = [
    {"code": "TA", "name": "业务活动成本", "special": "与提供服务收入配比、成本归集合理性"},
    {"code": "TB", "name": "管理费用", "special": "管理费用占比（基金会≤10%）、薪酬合理性"},
    {"code": "TC", "name": "筹资费用", "special": "筹资费用合理性"},
    {"code": "TD", "name": "其他费用", "special": "真实性、完整性"},
    {"code": "TE", "name": "费用截止测试", "special": "跨期费用确认"}
]

# HZ类底稿清单
HZ_PAPERS = [
    {"code": "HZ-001", "name": "银行询证函", "subject": "ZA", "special": "含受托代理资金专户询证"},
    {"code": "HZ-002", "name": "应收账款询证函", "subject": "ZC", "special": "应收捐赠款询证"},
    {"code": "HZ-003", "name": "应付账款询证函", "subject": "FB", "special": ""},
    {"code": "HZ-004", "name": "其他应收款询证函", "subject": "ZD", "special": "含暂借款、保证金"},
    {"code": "HZ-005", "name": "捐赠承诺确认函", "subject": "SA", "special": "向捐赠方确认捐赠承诺及限定条件"},
    {"code": "HZ-006", "name": "存货盘点表", "subject": "ZF", "special": "实地监盘记录"}
]

# D类底稿清单
D_PAPERS = [
    {"code": "DA", "name": "期初余额审计", "special": "首次承接时净资产分类连续性"},
    {"code": "DB", "name": "会计估计审计", "special": "捐赠资产估值、固定资产折旧"},
    {"code": "DC", "name": "关联方交易", "special": "理事/发起人交易、关联捐赠定价"},
    {"code": "DD", "name": "或有事项", "special": "未决诉讼、担保、捐赠承诺"},
    {"code": "DE", "name": "期后事项", "special": "资产负债表日后捐赠、支出"},
    {"code": "DF", "name": "持续经营评估", "special": "经费来源稳定性"},
    {"code": "DG", "name": "受托代理业务专项审计", "special": "代管资金收支、受托代理协议、与自有资金区分"},
    {"code": "DH", "name": "非营利性合规专项审查", "special": "盈余分配禁止、剩余财产用途、工资福利合理性、免税资格条件"}
]

# E类底稿清单
E_PAPERS = [
    {"code": "EA", "name": "审计差异调整汇总表"},
    {"code": "EB", "name": "重分类调整汇总表"},
    {"code": "EC", "name": "试算平衡表"},
    {"code": "ED", "name": "已审财务报表"},
    {"code": "EE", "name": "审计总结"},
    {"code": "EF", "name": "管理层声明书"},
    {"code": "EG", "name": "与治理层沟通函"},
    {"code": "EH", "name": "审计报告（草稿）"},
    {"code": "EI", "name": "业务复核记录"},
    {"code": "EJ", "name": "未更正错报汇总表"}
]

# 子表类型
SUB_SHEETS = [
    {"code": "-001", "name": "底稿目录"},
    {"code": "-002", "name": "审计程序表"},
    {"code": "-003", "name": "识别出的风险及缺陷"},
    {"code": "-004", "name": "审定表"},
    {"code": "-005", "name": "明细表"},
    {"code": "-006", "name": "分析测试表"},
    {"code": "-007", "name": "勾稽验证表"},
    {"code": "-008", "name": "专项表"}
]


def sanitize_filename(name):
    """清理文件名中的非法字符"""
    return name.replace("/", "_").replace("\\", "_").replace(":", "_").replace("*", "_").replace("?", "_").replace("\"", "_").replace("<", "_").replace(">", "_").replace("|", "_")


def load_client_info(client_info_path):
    """加载客户信息"""
    if client_info_path and os.path.exists(client_info_path):
        with open(client_info_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return DEFAULT_CLIENT_INFO.copy()


def create_directory_structure(output_dir):
    """创建目录结构"""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    for board_info in BOARDS.values():
        (output_path / board_info["dir"]).mkdir(parents=True, exist_ok=True)
    return output_path


def generate_header_markdown(client_info, paper_code, paper_name):
    """生成底稿表头（Markdown格式）"""
    return f"""# {paper_name}

| 项目 | 内容 |
|------|------|
| 被审计单位 | {client_info.get('org_name', '')} |
| 审计项目 | {client_info.get('project_name', '')} |
| 审计期间 | {client_info.get('audit_period', '')} |
| 资产负债表日 | {client_info.get('balance_date', '')} |
| 适用制度定位 | {client_info.get('accounting_policy', '待核对期间及适用制度；2026年起核对财会〔2024〕25号及财会〔2025〕6号')} |
| 底稿编号 | {paper_code} |
| 编制人/日期 | {client_info.get('preparer', '')} / {client_info.get('preparer_date', '')} |
| 复核人/日期 | {client_info.get('reviewer', '')} / {client_info.get('reviewer_date', '')} |
| 事务所 | {client_info.get('firm_name', '')} |

## 审计标识说明

| 标识 | 含义 |
|------|------|
| √ | 已核对相符 |
| ⊕ | 交叉索引 |
| △ | 例外事项 |
| ※ | 计算验证 |
| λ | 需进一步取证 |
| Ф | 管理层声明引用 |
| NPO | 非营利性合规验证 |
"""


def generate_a_board(output_path, client_info):
    """生成A类底稿"""
    board_dir = output_path / BOARDS["A"]["dir"]
    for paper in A_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        content += f"""
## 审计目标

确保审计业务的承接或保持符合独立性、专业胜任能力和诚信要求。

## 底稿内容

（请在此处编制{paper["name"]}的具体内容）

## 审计结论

（请在此处记录审计结论）

---
底稿编号：{paper["code"]} | 交叉索引：⊕（待填写）
"""
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(A_PAPERS)


def generate_b_board(output_path, client_info):
    """生成B类底稿"""
    board_dir = output_path / BOARDS["B"]["dir"]
    for paper in B_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        content += f"""
## 风险评估目标

了解被审计单位及其环境，识别和评估重大错报风险。

## 底稿内容

（请在此处编制{paper["name"]}的具体内容）

## 识别的重大错报风险

| 风险描述 | 风险等级 | 影响科目 | 应对措施 |
|---------|---------|---------|---------|
| （待填写） | | | |

## 审计结论

（请在此处记录风险评估结论）

---
底稿编号：{paper["code"]} | 交叉索引：⊕（待填写）
"""
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(B_PAPERS)


def generate_c_board(output_path, client_info):
    """生成C类底稿"""
    board_dir = output_path / BOARDS["C"]["dir"]
    for paper in C_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        content += f"""
## 控制测试目标

测试内部控制的运行有效性。

## 测试范围

{paper["name"]}

## 测试方法与样本

| 控制点 | 测试方法 | 样本量 | 测试结果 | 偏差 |
|--------|---------|--------|---------|------|
| （待填写） | | | | |

## 测试结论

（请在此处记录控制测试结论）

---
底稿编号：{paper["code"]} | 交叉索引：⊕（待填写）
"""
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(C_PAPERS)


def generate_subject_board(output_path, client_info, subjects, board_code, board_name):
    """生成科目类底稿（Z/F/Q/S/T）"""
    board_dir = output_path / BOARDS[board_code]["dir"]
    count = 0
    for subject in subjects:
        code = subject["code"]
        name = subject["name"]
        special = subject.get("special", "")

        # 为每个科目生成子表
        for sub in SUB_SHEETS:
            sub_code = f"{code}{sub['code']}"
            sub_name = f"{name}-{sub['name']}"

            content = generate_header_markdown(client_info, sub_code, sub_name)

            if sub["code"] == "-001":
                # 底稿目录
                content += f"""
## 底稿目录

| 序号 | 子表编号 | 子表名称 | 页数 | 交叉索引 |
|------|---------|---------|------|---------|
"""
                for i, s in enumerate(SUB_SHEETS, 1):
                    content += f"| {i} | {code}{s['code']} | {name}-{s['name']} | | ⊕ |\n"
                content += f"\n## 特殊关注事项\n\n{special}\n"
            elif sub["code"] == "-002":
                # 审计程序表
                content += f"""
## 审计目标（5项认定）

| 认定类别 | 审计目标 |
|---------|---------|
| 存在/发生 | {name}确实存在/确实发生 |
| 完整性 | 所有{name}交易和余额均已列入 |
| 权利和义务 | {name}属于组织所有/属于组织义务 |
| 计价和分摊 | {name}以恰当金额列入报表 |
| 列报和披露 | {name}的列报和披露符合制度要求 |

## 审计程序

| 程序编号 | 程序名称 | 认定覆盖 | 执行人 | 日期 | 证据来源 | 执行结果 | 结论 |
|---------|---------|---------|--------|------|---------|---------|------|
| {code}-P01 | 获取{name}明细表 | 存在、完整 | | | | | |
| {code}-P02 | （待填写） | | | | | | |

## 特殊关注事项

{special}
"""
            elif sub["code"] == "-003":
                # 识别出的风险及缺陷
                content += f"""
## 风险识别

| 风险描述 | 风险等级 | 影响认定 | 应对措施 |
|---------|---------|---------|---------|
| （待填写） | | | |

## 内控缺陷

| 缺陷描述 | 严重程度 | 对实质性程序的影响 |
|---------|---------|------------------|
| （待填写） | | |
"""
            elif sub["code"] == "-004":
                # 审定表
                content += f"""
## 审定表

| 项目 | 期末未审数 | 调整数(借) | 调整数(贷) | 审定期末数 | 期初数 |
|------|-----------|-----------|-----------|-----------|--------|
| {name}合计 | | | | | |
| 明细1 | | | | | |
| 明细2 | | | | | |
| ... | | | | | |

## 审计调整

| 调整编号 | 调整分录 | 金额 | 原因 | 交叉索引 |
|---------|---------|------|------|---------|
| （待填写） | | | | |
"""
            elif sub["code"] == "-005":
                # 明细表
                content += f"""
## {name}明细表

| 序号 | 明细项目 | 期初余额 | 本期增加 | 本期减少 | 期末余额 | 备注 |
|------|---------|---------|---------|---------|---------|------|
| 1 | | | | | | |
| 2 | | | | | | |
| ... | | | | | | |
| 合计 | | | | | | |
"""
            elif sub["code"] == "-006":
                # 分析测试表
                content += f"""
## 分析/测试表

| 分析项目 | 本期数 | 上期数 | 变动额 | 变动率 | 分析结论 |
|---------|--------|--------|--------|--------|---------|
| （待填写） | | | | | |

## 测试程序执行记录

| 程序编号 | 程序描述 | 执行结果 | 例外事项 | 交叉索引 |
|---------|---------|---------|---------|---------|
| （待填写） | | | | |
"""
            elif sub["code"] == "-007":
                # 勾稽验证表
                content += f"""
## 勾稽验证表

| 验证项目 | 验证公式 | 关联底稿 | 预期结果 | 实际结果 | 差异 | 结论 | 交叉索引 |
|---------|---------|---------|---------|---------|------|------|---------|
| 明细加总=总账 | Σ明细=总账 | {code}-005 | 平衡 | | | √/△ | |
| 总账=报表 | 总账=报表 | — | 平衡 | | | √/△ | |
| 期初+增加-减少=期末 | 期初+增加-减少=期末 | {code}-005 | 平衡 | | | √/△ | |
| 审定数计算 | 未审+调整=审定 | {code}-004 | 平衡 | | | √/△ | |
| （科目特有勾稽） | （待填写） | ⊕ | | | | | |
"""
            elif sub["code"] == "-008":
                # 专项表
                content += f"""
## 专项表

| 专项项目 | 内容 | 备注 |
|---------|------|------|
| 函证/监盘 | （待填写） | |
| 截止测试 | （待填写） | |
| 计算测试 | （待填写） | |

## 特殊关注事项

{special}
"""

            content += f"\n---\n底稿编号：{sub_code} | 交叉索引：⊕（待填写）\n"
            filepath = board_dir / f"{sub_code}_{sanitize_filename(sub_name)}.md"
            filepath.write_text(content, encoding='utf-8')
            count += 1
    return count


def generate_hz_board(output_path, client_info):
    """生成HZ类底稿"""
    board_dir = output_path / BOARDS["HZ"]["dir"]
    for paper in HZ_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        content += f"""
## 询证函类型

{paper["name"]}

## 适用科目

{paper.get("subject", "")}

## 特别说明

{paper.get("special", "")}

## 询证函内容

（请在此处编制{paper["name"]}的具体内容）

## 回函处理

| 函证对象 | 函证金额 | 回函金额 | 差异 | 差异原因 | 处理方式 |
|---------|---------|---------|------|---------|---------|
| （待填写） | | | | | |

## 审计结论

（请在此处记录询证结论）

---
底稿编号：{paper["code"]} | 交叉索引：⊕（待填写）
"""
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(HZ_PAPERS)


def generate_d_board(output_path, client_info):
    """生成D类底稿"""
    board_dir = output_path / BOARDS["D"]["dir"]
    for paper in D_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        special = paper.get("special", "")
        content += f"""
## 审计目标

{paper["name"]}的识别、评估和处理。

## 民间非营利组织特殊关注

{special}

## 底稿内容

（请在此处编制{paper["name"]}的具体内容）

## 审计结论

（请在此处记录审计结论）

---
底稿编号：{paper["code"]} | 交叉索引：⊕（待填写）
"""
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(D_PAPERS)


def generate_e_board(output_path, client_info):
    """生成E类底稿"""
    board_dir = output_path / BOARDS["E"]["dir"]
    for paper in E_PAPERS:
        content = generate_header_markdown(client_info, paper["code"], paper["name"])
        if paper["code"] == "EC":
            # 试算平衡表 - 含全局勾稽验证
            content += """
## 试算平衡表

| 科目编码 | 科目名称 | 期末未审数 | 调整数(借) | 调整数(贷) | 审定期末数 | 期初数 |
|---------|---------|-----------|-----------|-----------|-----------|--------|
| （待填写各科目） | | | | | | |
| **资产合计** | | | | | | |
| **负债合计** | | | | | | |
| **净资产合计** | | | | | | |
| **限定性净资产** | | | | | | |
| **非限定性净资产** | | | | | | |

## 全局勾稽验证

| 验证编号 | 验证项目 | 验证公式 | 预期结果 | 实际结果 | 差异 | 结论 |
|---------|---------|---------|---------|---------|------|------|
| GV-01 | 资产负债表平衡 | 资产审定 = 负债审定 + 净资产审定 | 平衡 | | | √/△ |
| GV-02 | 业务活动表加总 | 收入审定 - 费用审定 = 净资产变动额 | 平衡 | | | √/△ |
| GV-03 | 净资产变动衔接 | 业务活动表变动额 = 资产负债表变动额 | 一致 | | | √/△ |
| GV-04 | 现金净增减 | 三类现金流之和 = 货币资金变动 | 一致 | | | √/△ |
| GV-05 | 净资产分类平衡 | 限定性 + 非限定性 = 净资产合计 | 平衡 | | | √/△ |
| GV-06 | 受托代理平衡 | 受托代理资产 = 受托代理负债 | 相等 | | | √/△ |
| GV-07 | 期初期末一致 | 期末审定 = 下期期初 | 一致 | | | √/△ |
| GV-08 | 未更正错报 | EJ汇总 < 重要性水平 | 达标 | | | √/△ |
| GV-09 | 审定报表编制 | 四表+附注全部勾稽通过 | 通过 | | | √/△ |
"""
        else:
            content += f"""
## 底稿内容

（请在此处编制{paper["name"]}的具体内容）

## 审计结论

（请在此处记录审计结论）
"""
        content += f"\n---\n底稿编号：{paper['code']} | 交叉索引：⊕（待填写）\n"
        filepath = board_dir / f"{paper['code']}_{sanitize_filename(paper['name'])}.md"
        filepath.write_text(content, encoding='utf-8')
    return len(E_PAPERS)


def generate_ml_board(output_path, client_info):
    """生成ML类底稿"""
    board_dir = output_path / BOARDS["ML"]["dir"]
    content = generate_header_markdown(client_info, "MLA-001", "底稿总目录")
    content += """
## 底稿总目录

| 板块 | 编号范围 | 底稿数量 | 核心内容 | 目录 |
|------|---------|---------|---------|------|
"""
    board_counts = {
        "ML": (1, "总目录"),
        "A": (7, "初步业务活动"),
        "B": (15, "风险评估"),
        "C": (8, "控制测试"),
        "Z": (14, "资产类实质性程序"),
        "F": (8, "负债类实质性程序"),
        "Q": (4, "净资产类实质性程序"),
        "S": (8, "收入类实质性程序"),
        "T": (5, "费用类实质性程序"),
        "HZ": (6, "询证函"),
        "D": (8, "其他项目"),
        "E": (10, "业务完成阶段")
    }
    for code, (cnt, desc) in board_counts.items():
        content += f"| {BOARDS[code]['name']} | — | {cnt} | {desc} | {BOARDS[code]['dir']} |\n"
    content += f"\n**合计：{sum(v[0] for v in board_counts.values())}个底稿模板**\n"
    content += "\n---\n底稿编号：MLA-001\n"
    filepath = board_dir / "MLA-001_底稿总目录.md"
    filepath.write_text(content, encoding='utf-8')
    return 1


def generate_full(output_path, client_info):
    """生成全部底稿"""
    total = 0
    total += generate_ml_board(output_path, client_info)
    total += generate_a_board(output_path, client_info)
    total += generate_b_board(output_path, client_info)
    total += generate_c_board(output_path, client_info)
    total += generate_subject_board(output_path, client_info, Z_SUBJECTS, "Z", "资产类")
    total += generate_subject_board(output_path, client_info, F_SUBJECTS, "F", "负债类")
    total += generate_subject_board(output_path, client_info, Q_SUBJECTS, "Q", "净资产类")
    total += generate_subject_board(output_path, client_info, S_SUBJECTS, "S", "收入类")
    total += generate_subject_board(output_path, client_info, T_SUBJECTS, "T", "费用类")
    total += generate_hz_board(output_path, client_info)
    total += generate_d_board(output_path, client_info)
    total += generate_e_board(output_path, client_info)
    return total


def generate_board(output_path, client_info, board_code):
    """生成指定板块"""
    board_code = board_code.upper()
    if board_code == "ML":
        return generate_ml_board(output_path, client_info)
    elif board_code == "A":
        return generate_a_board(output_path, client_info)
    elif board_code == "B":
        return generate_b_board(output_path, client_info)
    elif board_code == "C":
        return generate_c_board(output_path, client_info)
    elif board_code == "Z":
        return generate_subject_board(output_path, client_info, Z_SUBJECTS, "Z", "资产类")
    elif board_code == "F":
        return generate_subject_board(output_path, client_info, F_SUBJECTS, "F", "负债类")
    elif board_code == "Q":
        return generate_subject_board(output_path, client_info, Q_SUBJECTS, "Q", "净资产类")
    elif board_code == "S":
        return generate_subject_board(output_path, client_info, S_SUBJECTS, "S", "收入类")
    elif board_code == "T":
        return generate_subject_board(output_path, client_info, T_SUBJECTS, "T", "费用类")
    elif board_code == "HZ":
        return generate_hz_board(output_path, client_info)
    elif board_code == "D":
        return generate_d_board(output_path, client_info)
    elif board_code == "E":
        return generate_e_board(output_path, client_info)
    else:
        print(f"未知板块: {board_code}")
        return 0


def generate_subject(output_path, client_info, subject_code):
    """生成指定科目底稿"""
    subject_code = subject_code.upper()
    board_code = subject_code[0]

    all_subjects = {
        "Z": Z_SUBJECTS, "F": F_SUBJECTS, "Q": Q_SUBJECTS,
        "S": S_SUBJECTS, "T": T_SUBJECTS
    }

    if board_code not in all_subjects:
        print(f"未知科目: {subject_code}")
        return 0

    subjects = [s for s in all_subjects[board_code] if s["code"] == subject_code]
    if not subjects:
        print(f"未找到科目: {subject_code}")
        return 0

    return generate_subject_board(output_path, client_info, subjects, board_code, subjects[0]["name"])


def main():
    parser = argparse.ArgumentParser(description="民间非营利组织审计工作底稿自动化生成")
    parser.add_argument("--mode", choices=["full", "board", "subject", "template_only"],
                        default="full", help="生成模式")
    parser.add_argument("--output_dir", required=True, help="输出目录")
    parser.add_argument("--client_info", help="客户信息JSON文件路径")
    parser.add_argument("--board", help="板块编号（board模式）")
    parser.add_argument("--subject", help="科目编号（subject模式）")

    args = parser.parse_args()

    # 加载客户信息
    client_info = load_client_info(args.client_info) if args.mode != "template_only" else DEFAULT_CLIENT_INFO.copy()

    # 创建目录
    output_path = create_directory_structure(args.output_dir)

    # 生成底稿
    if args.mode == "full":
        total = generate_full(output_path, client_info)
        print(f"\n=== 生成完成 ===")
        print(f"输出目录: {output_path}")
        print(f"生成底稿总数: {total}个")
        print(f"板块数: {len(BOARDS)}")
    elif args.mode == "board":
        if not args.board:
            print("错误: board模式需要--board参数")
            sys.exit(1)
        total = generate_board(output_path, client_info, args.board)
        print(f"\n=== 生成完成 ===")
        print(f"输出目录: {output_path}")
        print(f"生成底稿数: {total}个")
    elif args.mode == "subject":
        if not args.subject:
            print("错误: subject模式需要--subject参数")
            sys.exit(1)
        total = generate_subject(output_path, client_info, args.subject)
        print(f"\n=== 生成完成 ===")
        print(f"输出目录: {output_path}")
        print(f"生成底稿数: {total}个")
    elif args.mode == "template_only":
        total = generate_full(output_path, DEFAULT_CLIENT_INFO)
        print(f"\n=== 模板生成完成 ===")
        print(f"输出目录: {output_path}")
        print(f"生成底稿总数: {total}个（空白模板）")


if __name__ == "__main__":
    main()
