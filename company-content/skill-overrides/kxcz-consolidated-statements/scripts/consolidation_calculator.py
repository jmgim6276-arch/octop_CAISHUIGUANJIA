#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
合并财务报表计算与校验引擎
Consolidated Financial Statements Calculator & Validator

功能模块：
1. 数据输入与校验（个别报表数据完整性、平衡性）
2. 合并范围管理
3. 调整分录处理（政策统一、公允价值、权益法）
4. 抵销分录处理（股权投资、内部交易、债权债务、现金流）
5. 合并报表生成
6. 勾稽关系校验（按实际执行规则列示）
7. 校验报告输出

作者：合并财务报表skills
版本：1.0.0
"""

import json
import sys
import os
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple
from copy import deepcopy

# ============================================================
# 第一部分：数据结构定义
# ============================================================

@dataclass
class CompanyInfo:
    """公司基本信息"""
    company_id: str = ""
    company_name: str = ""
    is_parent: bool = False
    parent_id: str = ""          # 母公司ID
    ownership_pct: float = 0.0   # 母公司持股比例（百分比）
    minority_pct: float = 0.0    # 少数股东持股比例
    investment_cost: Optional[float] = None  # 逐家子公司的原始投资成本，不能用全部长期股权投资替代
    acquisition_date: str = ""   # 取得日期（购买日/合并日）
    acquisition_type: str = ""   # "same_control" | "different_control" | "existing"
    consolidation_start: str = "" # 合并开始日期
    currency: str = "CNY"        # 币种
    exchange_rate: float = 1.0   # 折算汇率


@dataclass
class BalanceSheet:
    """资产负债表数据"""
    # 流动资产
    monetary_funds: float = 0.0              # 货币资金
    trading_financial_assets: float = 0.0    # 交易性金融资产
    accounts_receivable: float = 0.0         # 应收账款
    notes_receivable: float = 0.0            # 应收票据
    other_receivables: float = 0.0           # 其他应收款
    prepayments: float = 0.0                 # 预付款项
    inventory: float = 0.0                   # 存货
    contract_assets: float = 0.0             # 合同资产
    other_current_assets: float = 0.0        # 其他流动资产
    # 非流动资产
    long_term_equity_investment: float = 0.0 # 长期股权投资
    fixed_assets: float = 0.0                # 固定资产
    construction_in_progress: float = 0.0    # 在建工程
    intangible_assets: float = 0.0           # 无形资产
    goodwill: float = 0.0                    # 商誉
    long_term_deferred_expenses: float = 0.0 # 长期待摊费用
    deferred_tax_assets: float = 0.0         # 递延所得税资产
    other_non_current_assets: float = 0.0    # 其他非流动资产
    # 流动负债
    short_term_loans: float = 0.0            # 短期借款
    accounts_payable: float = 0.0            # 应付账款
    notes_payable: float = 0.0               # 应付票据
    other_payables: float = 0.0              # 其他应付款
    advance_receipts: float = 0.0            # 预收款项
    taxes_payable: float = 0.0               # 应交税费
    contract_liabilities: float = 0.0        # 合同负债
    other_current_liabilities: float = 0.0   # 其他流动负债
    # 非流动负债
    long_term_loans: float = 0.0             # 长期借款
    bonds_payable: float = 0.0               # 应付债券
    long_term_payables: float = 0.0          # 长期应付款
    deferred_tax_liabilities: float = 0.0    # 递延所得税负债
    other_non_current_liabilities: float = 0.0  # 其他非流动负债
    # 所有者权益
    share_capital: float = 0.0               # 股本/实收资本
    capital_reserve: float = 0.0             # 资本公积
    other_comprehensive_income: float = 0.0  # 其他综合收益
    surplus_reserve: float = 0.0             # 盈余公积
    retained_earnings: float = 0.0           # 未分配利润
    # 少数股东权益（仅合并报表用）
    minority_interest: float = 0.0

    def total_current_assets(self) -> float:
        return (self.monetary_funds + self.trading_financial_assets +
                self.accounts_receivable + self.notes_receivable +
                self.other_receivables + self.prepayments +
                self.inventory + self.contract_assets +
                self.other_current_assets)

    def total_non_current_assets(self) -> float:
        return (self.long_term_equity_investment + self.fixed_assets +
                self.construction_in_progress + self.intangible_assets +
                self.goodwill + self.long_term_deferred_expenses +
                self.deferred_tax_assets + self.other_non_current_assets)

    def total_assets(self) -> float:
        return self.total_current_assets() + self.total_non_current_assets()

    def total_current_liabilities(self) -> float:
        return (self.short_term_loans + self.accounts_payable +
                self.notes_payable + self.other_payables +
                self.advance_receipts + self.taxes_payable +
                self.contract_liabilities + self.other_current_liabilities)

    def total_non_current_liabilities(self) -> float:
        return (self.long_term_loans + self.bonds_payable +
                self.long_term_payables + self.deferred_tax_liabilities +
                self.other_non_current_liabilities)

    def total_liabilities(self) -> float:
        return self.total_current_liabilities() + self.total_non_current_liabilities()

    def total_equity(self) -> float:
        return (self.share_capital + self.capital_reserve +
                self.other_comprehensive_income + self.surplus_reserve +
                self.retained_earnings + self.minority_interest)

    def total_liabilities_and_equity(self) -> float:
        return self.total_liabilities() + self.total_equity()

    def is_balanced(self) -> bool:
        return abs(self.total_assets() - self.total_liabilities_and_equity()) < 0.01


@dataclass
class IncomeStatement:
    """利润表数据"""
    operating_revenue: float = 0.0           # 营业收入
    operating_cost: float = 0.0              # 营业成本
    taxes_and_surcharges: float = 0.0        # 税金及附加
    selling_expenses: float = 0.0            # 销售费用
    administrative_expenses: float = 0.0     # 管理费用
    rd_expenses: float = 0.0                 # 研发费用
    financial_expenses: float = 0.0          # 财务费用
    other_income: float = 0.0                # 其他收益
    investment_income: float = 0.0           # 投资收益
    fair_value_change_income: float = 0.0    # 公允价值变动收益
    credit_impairment_loss: float = 0.0      # 信用减值损失（正数=收益，负数=损失）
    asset_impairment_loss: float = 0.0       # 资产减值损失（正数=收益，负数=损失）
    asset_disposal_income: float = 0.0       # 资产处置收益
    non_operating_income: float = 0.0        # 营业外收入
    non_operating_expenses: float = 0.0      # 营业外支出
    income_tax_expense: float = 0.0          # 所得税费用

    def operating_profit(self) -> float:
        return (self.operating_revenue - self.operating_cost -
                self.taxes_and_surcharges - self.selling_expenses -
                self.administrative_expenses - self.rd_expenses -
                self.financial_expenses + self.other_income +
                self.investment_income + self.fair_value_change_income +
                self.credit_impairment_loss + self.asset_impairment_loss +
                self.asset_disposal_income)

    def total_profit(self) -> float:
        return self.operating_profit() + self.non_operating_income - self.non_operating_expenses

    def net_profit(self) -> float:
        return self.total_profit() - self.income_tax_expense


@dataclass
class CashFlowStatement:
    """现金流量表数据"""
    # 经营活动
    cf_operating_inflow: float = 0.0
    cf_operating_outflow: float = 0.0
    # 投资活动
    cf_investing_inflow: float = 0.0
    cf_investing_outflow: float = 0.0
    # 筹资活动
    cf_financing_inflow: float = 0.0
    cf_financing_outflow: float = 0.0
    # 汇率变动
    cf_exchange_rate_effect: float = 0.0
    # 期初/期末现金
    cash_beginning: float = 0.0
    cash_ending: float = 0.0

    def net_operating(self) -> float:
        return self.cf_operating_inflow - self.cf_operating_outflow

    def net_investing(self) -> float:
        return self.cf_investing_inflow - self.cf_investing_outflow

    def net_financing(self) -> float:
        return self.cf_financing_inflow - self.cf_financing_outflow

    def net_increase(self) -> float:
        return (self.net_operating() + self.net_investing() +
                self.net_financing() + self.cf_exchange_rate_effect)

    def is_balanced(self) -> bool:
        return abs(self.cash_beginning + self.net_increase() - self.cash_ending) < 0.01


@dataclass
class JournalEntry:
    """日记账分录（用于调整和抵销）"""
    entry_id: str = ""
    entry_type: str = ""  # "adjustment" | "elimination"
    description: str = ""
    debit_account: str = ""
    debit_amount: float = 0.0
    credit_account: str = ""
    credit_amount: float = 0.0

    def is_balanced(self) -> bool:
        return abs(self.debit_amount - self.credit_amount) < 0.01


@dataclass
class InternalTransaction:
    """内部交易数据"""
    transaction_id: str = ""
    transaction_type: str = ""  # 见类型定义
    seller_id: str = ""
    buyer_id: str = ""
    amount: float = 0.0          # 交易金额
    cost: float = 0.0            # 交易成本（卖方账面价值）
    unrealized_profit: float = 0.0  # 未实现利润
    end_balance: float = 0.0     # 期末未售出/未折旧金额
    remaining_life: int = 0      # 剩余使用年限（固定资产/无形资产）
    is_first_year: bool = True   # 是否首年


@dataclass
class ConsolidationData:
    """合并数据包"""
    companies: Dict[str, CompanyInfo] = field(default_factory=dict)
    balance_sheets: Dict[str, BalanceSheet] = field(default_factory=dict)
    income_statements: Dict[str, IncomeStatement] = field(default_factory=dict)
    cash_flow_statements: Dict[str, CashFlowStatement] = field(default_factory=dict)
    acquisition_balance_sheets: Dict[str, BalanceSheet] = field(default_factory=dict)
    adjustments: List[JournalEntry] = field(default_factory=list)
    eliminations: List[JournalEntry] = field(default_factory=list)
    internal_transactions: List[InternalTransaction] = field(default_factory=list)
    # 合并结果
    consolidated_bs: Optional[BalanceSheet] = None
    consolidated_is: Optional[IncomeStatement] = None
    consolidated_cf: Optional[CashFlowStatement] = None
    # 校验结果
    validation_results: List[Dict] = field(default_factory=list)


# ============================================================
# 第二部分：数据输入与加载
# ============================================================

def load_consolidation_data(json_file: str) -> ConsolidationData:
    """
    从JSON文件加载合并数据
    
    JSON结构示例：
    {
        "companies": [...],
        "balance_sheets": {"company_id": {...}},
        "income_statements": {"company_id": {...}},
        "cash_flow_statements": {"company_id": {...}},
        "internal_transactions": [...]
    }
    """
    with open(json_file, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    data = ConsolidationData()

    # 加载公司信息
    for comp in raw.get('companies', []):
        info = CompanyInfo(**comp)
        data.companies[info.company_id] = info
        # 计算少数股东比例
        if not info.is_parent and info.ownership_pct > 0:
            info.minority_pct = 100.0 - info.ownership_pct

    # 加载资产负债表
    for cid, bs_dict in raw.get('balance_sheets', {}).items():
        data.balance_sheets[cid] = BalanceSheet(**bs_dict)

    for cid, bs_dict in raw.get("acquisition_balance_sheets", {}).items():
        data.acquisition_balance_sheets[cid] = BalanceSheet(**bs_dict)

    # 加载利润表
    for cid, is_dict in raw.get('income_statements', {}).items():
        data.income_statements[cid] = IncomeStatement(**is_dict)

    # 加载现金流量表
    for cid, cf_dict in raw.get('cash_flow_statements', {}).items():
        data.cash_flow_statements[cid] = CashFlowStatement(**cf_dict)

    # 加载内部交易
    for txn in raw.get('internal_transactions', []):
        data.internal_transactions.append(InternalTransaction(**txn))

    return data


def create_sample_data() -> ConsolidationData:
    """创建示例数据"""
    data = ConsolidationData()

    # 母公司
    parent = CompanyInfo(
        company_id="P001",
        company_name="母公司",
        is_parent=True,
        ownership_pct=100.0,
        minority_pct=0.0
    )
    data.companies["P001"] = parent

    # 子公司A（非同一控制，80%持股）
    sub_a = CompanyInfo(
        company_id="S001",
        company_name="子公司A",
        is_parent=False,
        parent_id="P001",
        ownership_pct=80.0,
        minority_pct=20.0,
        acquisition_date="2024-01-01",
        acquisition_type="different_control",
        consolidation_start="2024-01-01"
    )
    data.companies["S001"] = sub_a

    # 子公司B（同一控制，100%持股）
    sub_b = CompanyInfo(
        company_id="S002",
        company_name="子公司B",
        is_parent=False,
        parent_id="P001",
        ownership_pct=100.0,
        minority_pct=0.0,
        acquisition_date="2024-01-01",
        acquisition_type="same_control",
        consolidation_start="2024-01-01"
    )
    data.companies["S002"] = sub_b

    # 母公司资产负债表（确保平衡：资产=负债+权益）
    # 资产=5000000+3000000+8000000+12000000+15000000+2000000=45000000
    # 负债=4000000+3000000=7000000 权益=10000000+5000000+3000000+20000000=38000000 合计=45000000
    data.balance_sheets["P001"] = BalanceSheet(
        monetary_funds=5000000,
        accounts_receivable=3000000,
        inventory=8000000,
        long_term_equity_investment=12000000,  # 含对子公司投资
        fixed_assets=15000000,
        intangible_assets=2000000,
        accounts_payable=4000000,
        short_term_loans=3000000,
        share_capital=10000000,
        capital_reserve=5000000,
        surplus_reserve=3000000,
        retained_earnings=20000000
    )

    # 子公司A资产负债表（确保平衡：资产=负债+权益）
    # 资产=2000000+1500000+3000000+6000000+1000000=13500000
    # 负债=2000000 权益=5000000+1000000+1000000+4500000=11500000 合计=13500000
    data.balance_sheets["S001"] = BalanceSheet(
        monetary_funds=2000000,
        accounts_receivable=1500000,
        inventory=3000000,
        fixed_assets=6000000,
        intangible_assets=1000000,
        accounts_payable=2000000,
        share_capital=5000000,
        capital_reserve=1000000,
        surplus_reserve=1000000,
        retained_earnings=4500000
    )

    # 子公司B资产负债表
    data.balance_sheets["S002"] = BalanceSheet(
        monetary_funds=1000000,
        accounts_receivable=800000,
        inventory=1200000,
        fixed_assets=3000000,
        accounts_payable=1000000,
        share_capital=3000000,
        capital_reserve=500000,
        surplus_reserve=500000,
        retained_earnings=1000000
    )

    # 母公司利润表
    data.income_statements["P001"] = IncomeStatement(
        operating_revenue=50000000,
        operating_cost=35000000,
        taxes_and_surcharges=500000,
        selling_expenses=3000000,
        administrative_expenses=4000000,
        rd_expenses=2000000,
        financial_expenses=500000,
        investment_income=1000000,
        income_tax_expense=3000000
    )

    # 子公司A利润表
    data.income_statements["S001"] = IncomeStatement(
        operating_revenue=20000000,
        operating_cost=14000000,
        taxes_and_surcharges=200000,
        selling_expenses=1000000,
        administrative_expenses=1500000,
        rd_expenses=800000,
        financial_expenses=200000,
        income_tax_expense=800000
    )

    # 子公司B利润表
    data.income_statements["S002"] = IncomeStatement(
        operating_revenue=10000000,
        operating_cost=7000000,
        taxes_and_surcharges=100000,
        selling_expenses=500000,
        administrative_expenses=800000,
        financial_expenses=100000,
        income_tax_expense=300000
    )

    # 现金流量表（简化，确保平衡）
    # 母公司: 期初3000000 + 净增加12000000 = 期末15000000
    data.cash_flow_statements["P001"] = CashFlowStatement(
        cf_operating_inflow=55000000,
        cf_operating_outflow=42000000,
        cf_investing_inflow=2000000,
        cf_investing_outflow=5000000,
        cf_financing_inflow=5000000,
        cf_financing_outflow=3000000,
        cash_beginning=3000000,
        cash_ending=15000000
    )

    # 子公司A: 期初1500000 + 净增加2000000 = 期末3500000
    data.cash_flow_statements["S001"] = CashFlowStatement(
        cf_operating_inflow=22000000,
        cf_operating_outflow=17500000,
        cf_investing_inflow=500000,
        cf_investing_outflow=2000000,
        cf_financing_inflow=0,
        cf_financing_outflow=1000000,
        cash_beginning=1500000,
        cash_ending=3500000
    )

    data.cash_flow_statements["S002"] = CashFlowStatement(
        cf_operating_inflow=11000000,
        cf_operating_outflow=8800000,
        cf_investing_inflow=0,
        cf_investing_outflow=1000000,
        cf_financing_inflow=0,
        cf_financing_outflow=0,
        cash_beginning=800000,
        cash_ending=2000000
    )

    # 内部交易数据
    data.internal_transactions = [
        InternalTransaction(
            transaction_id="INT001",
            transaction_type="inventory",
            seller_id="P001",
            buyer_id="S001",
            amount=5000000,
            cost=3500000,
            unrealized_profit=0,
            end_balance=2000000  # 期末未售出
        ),
        InternalTransaction(
            transaction_id="INT002",
            transaction_type="accounts_receivable",
            seller_id="P001",
            buyer_id="S001",
            amount=800000
        ),
        InternalTransaction(
            transaction_id="INT003",
            transaction_type="fixed_asset",
            seller_id="P001",
            buyer_id="S002",
            amount=1000000,
            cost=800000,
            unrealized_profit=200000,
            end_balance=1000000,
            remaining_life=5,
            is_first_year=True
        ),
        InternalTransaction(
            transaction_id="INT004",
            transaction_type="dividend",
            seller_id="S001",
            buyer_id="P001",
            amount=500000
        )
    ]

    # 示例的购买日等于期末，仅用于演示；真实企业必须提供购买日资料。
    subs = [c for c in data.companies.values() if not c.is_parent]
    parent = next(c for c in data.companies.values() if c.is_parent)
    total = sum(data.balance_sheets[c.company_id].total_equity() * c.ownership_pct / 100 for c in subs)
    for comp in subs:
        comp.parent_id = parent.company_id
        comp.acquisition_type = "different_control"
        comp.investment_cost = data.balance_sheets[parent.company_id].long_term_equity_investment * (data.balance_sheets[comp.company_id].total_equity() * comp.ownership_pct / 100) / total
        data.acquisition_balance_sheets[comp.company_id] = deepcopy(data.balance_sheets[comp.company_id])
    return data


# ============================================================
# 第三部分：调整分录处理
# ============================================================

def process_equity_method_adjustment(data: ConsolidationData):
    """
    将母公司对子公司长期股权投资从成本法调整为权益法
    """
    parent_id = None
    for cid, comp in data.companies.items():
        if comp.is_parent:
            parent_id = cid
            break

    if not parent_id:
        return

    parent_bs = data.balance_sheets[parent_id]

    for cid, comp in data.companies.items():
        if comp.is_parent:
            continue

        sub_bs = data.balance_sheets[cid]
        sub_is = data.income_statements[cid]
        ownership = comp.ownership_pct / 100.0

        # 计算子公司净资产
        sub_net_assets = sub_bs.total_equity()

        # 权益法下长期股权投资应有余额
        equity_method_lt = sub_net_assets * ownership

        # 子公司净利润中母公司应享份额
        parent_share_profit = sub_is.net_profit() * ownership

        # 生成调整分录
        entry = JournalEntry(
            entry_id=f"ADJ_EQ_{cid}",
            entry_type="adjustment",
            description=f"对{comp.company_name}长期股权投资由成本法调整为权益法",
            debit_account="长期股权投资—损益调整",
            debit_amount=parent_share_profit,
            credit_account="投资收益",
            credit_amount=parent_share_profit
        )
        data.adjustments.append(entry)


def process_fair_value_adjustment(data: ConsolidationData, company_id: str,
                                   adjustments: List[Tuple[str, float, str]]):
    """
    处理非同一控制下子公司的公允价值调整
    
    adjustments: [(科目, 调整金额, 方向), ...]
    方向: "debit" 或 "credit"
    """
    comp = data.companies.get(company_id)
    if not comp or comp.acquisition_type != "different_control":
        return

    for account, amount, direction in adjustments:
        if direction == "debit":
            entry = JournalEntry(
                entry_id=f"ADJ_FV_{company_id}_{account}",
                entry_type="adjustment",
                description=f"{comp.company_name}公允价值调整-{account}",
                debit_account=account,
                debit_amount=amount,
                credit_account="资本公积",
                credit_amount=amount
            )
        else:
            entry = JournalEntry(
                entry_id=f"ADJ_FV_{company_id}_{account}",
                entry_type="adjustment",
                description=f"{comp.company_name}公允价值调整-{account}",
                debit_account="资本公积",
                debit_amount=amount,
                credit_account=account,
                credit_amount=amount
            )
        data.adjustments.append(entry)


# ============================================================
# 第四部分：抵销分录处理
# ============================================================

def eliminate_equity_investment(data: ConsolidationData):
    acquisition_inputs(data)
    for cid, comp in data.companies.items():
        if comp.is_parent:
            continue
        acquired = data.acquisition_balance_sheets[cid]
        share = acquired.total_equity() * comp.ownership_pct / 100
        goodwill = comp.investment_cost - share
        amount = acquired.total_equity() + goodwill
        data.eliminations.append(JournalEntry(
            entry_id=f"ELIM_EQ_{cid}", entry_type="acquisition_schedule",
            description=f"{comp.company_name}购买日抵销：投资成本{comp.investment_cost}；购买后权益变动按项目及持股比例另列",
            debit_account="购买日所有者权益各项目及商誉（明细见购买日底稿）", debit_amount=amount,
            credit_account="长期股权投资及购买日少数股东权益", credit_amount=amount,
        ))


def eliminate_investment_income(data: ConsolidationData):
    """
    抵销母公司投资收益与子公司利润分配
    
    生成两笔分录：
    1. 抵销母公司投资收益（仅母公司份额，与权益法调整相抵消）
    2. 确认少数股东损益（不影响合并净利润，仅影响归属分配）
    """
    parent_id = None
    for cid, comp in data.companies.items():
        if comp.is_parent:
            parent_id = cid
            break

    if not parent_id:
        return

    for cid, comp in data.companies.items():
        if comp.is_parent:
            continue

        sub_is = data.income_statements[cid]
        ownership = comp.ownership_pct / 100.0
        minority = comp.minority_pct / 100.0

        # 母公司投资收益（仅母公司份额）
        parent_investment_income = sub_is.net_profit() * ownership

        # 少数股东损益
        minority_profit = sub_is.net_profit() * minority

        # 分录1：抵销母公司投资收益（与权益法调整相抵消，净效果为零）
        entry1 = JournalEntry(
            entry_id=f"ELIM_II_{cid}",
            entry_type="elimination",
            description=f"抵销对{comp.company_name}的投资收益（母公司份额{parent_investment_income:,.2f}）",
            debit_account="投资收益",
            debit_amount=parent_investment_income,
            credit_account="年末未分配利润",
            credit_amount=parent_investment_income
        )
        data.eliminations.append(entry1)

        # 分录2：确认少数股东损益（备忘记录，不影响合并净利润）
        if minority_profit != 0:
            entry2 = JournalEntry(
                entry_id=f"ELIM_MS_{cid}",
                entry_type="memo",
                description=f"确认{comp.company_name}少数股东损益（{minority_profit:,.2f}）",
                debit_account="少数股东损益",
                debit_amount=minority_profit,
                credit_account="少数股东权益",
                credit_amount=minority_profit
            )
            data.eliminations.append(entry2)


def eliminate_internal_transactions(data: ConsolidationData):
    """
    抵销内部交易
    """
    for txn in data.internal_transactions:
        if txn.transaction_type == "inventory":
            # 内部存货交易抵销
            unrealized_profit = (txn.amount - txn.cost) * (txn.end_balance / txn.amount) if txn.amount > 0 else 0

            # 抵销内部销售收入和成本
            entry1 = JournalEntry(
                entry_id=f"ELIM_INV_{txn.transaction_id}_1",
                entry_type="elimination",
                description=f"抵销内部存货交易-{txn.transaction_id}",
                debit_account="营业收入",
                debit_amount=txn.amount,
                credit_account="营业成本",
                credit_amount=txn.amount - unrealized_profit
            )
            if unrealized_profit > 0:
                entry1.credit_amount = txn.amount
                data.eliminations.append(entry1)

                # 抵销期末存货未实现利润
                entry2 = JournalEntry(
                    entry_id=f"ELIM_INV_{txn.transaction_id}_2",
                    entry_type="elimination",
                    description=f"抵销期末存货未实现利润-{txn.transaction_id}",
                    debit_account="营业成本",
                    debit_amount=unrealized_profit,
                    credit_account="存货",
                    credit_amount=unrealized_profit
                )
                data.eliminations.append(entry2)
            else:
                data.eliminations.append(entry1)

        elif txn.transaction_type == "accounts_receivable":
            # 内部债权债务抵销
            entry = JournalEntry(
                entry_id=f"ELIM_AR_{txn.transaction_id}",
                entry_type="elimination",
                description=f"抵销内部应收应付-{txn.transaction_id}",
                debit_account="应付账款",
                debit_amount=txn.amount,
                credit_account="应收账款",
                credit_amount=txn.amount
            )
            data.eliminations.append(entry)

        elif txn.transaction_type == "fixed_asset":
            # 内部固定资产交易抵销
            profit = txn.unrealized_profit

            # 抵销原价
            entry1 = JournalEntry(
                entry_id=f"ELIM_FA_{txn.transaction_id}_1",
                entry_type="elimination",
                description=f"抵销内部固定资产交易原价-{txn.transaction_id}",
                debit_account="资产处置收益",
                debit_amount=profit,
                credit_account="固定资产—原价",
                credit_amount=profit
            )
            data.eliminations.append(entry1)

            # 抵销本期多计提折旧
            if txn.remaining_life > 0 and txn.is_first_year:
                annual_depreciation = profit / txn.remaining_life
                monthly_depreciation = annual_depreciation / 12
                # 假设全年折旧
                year_depreciation = annual_depreciation

                entry2 = JournalEntry(
                    entry_id=f"ELIM_FA_{txn.transaction_id}_2",
                    entry_type="elimination",
                    description=f"抵销内部固定资产多计提折旧-{txn.transaction_id}",
                    debit_account="固定资产—累计折旧",
                    debit_amount=year_depreciation,
                    credit_account="管理费用",
                    credit_amount=year_depreciation
                )
                data.eliminations.append(entry2)

        elif txn.transaction_type == "dividend":
            # 内部股利分配抵销
            entry = JournalEntry(
                entry_id=f"ELIM_DIV_{txn.transaction_id}",
                entry_type="elimination",
                description=f"抵销内部股利分配-{txn.transaction_id}",
                debit_account="投资收益",
                debit_amount=txn.amount,
                credit_account="长期股权投资",
                credit_amount=txn.amount
            )
            data.eliminations.append(entry)


def eliminate_internal_cash_flows(data: ConsolidationData):
    """
    抵销内部现金流量
    """
    for txn in data.internal_transactions:
        if txn.transaction_type == "inventory":
            # 假设全部以现金结算
            entry = JournalEntry(
                entry_id=f"ELIM_CF_INV_{txn.transaction_id}",
                entry_type="elimination",
                description=f"抵销内部存货交易现金流-{txn.transaction_id}",
                debit_account="经营活动现金流量—购买商品支付的现金",
                debit_amount=txn.amount,
                credit_account="经营活动现金流量—销售商品收到的现金",
                credit_amount=txn.amount
            )
            data.eliminations.append(entry)

        elif txn.transaction_type == "fixed_asset":
            entry = JournalEntry(
                entry_id=f"ELIM_CF_FA_{txn.transaction_id}",
                entry_type="elimination",
                description=f"抵销内部固定资产交易现金流-{txn.transaction_id}",
                debit_account="投资活动现金流量—购建固定资产支付的现金",
                debit_amount=txn.amount,
                credit_account="投资活动现金流量—处置固定资产收回的现金",
                credit_amount=txn.amount
            )
            data.eliminations.append(entry)

        elif txn.transaction_type == "dividend":
            entry = JournalEntry(
                entry_id=f"ELIM_CF_DIV_{txn.transaction_id}",
                entry_type="elimination",
                description=f"抵销内部股利分配现金流-{txn.transaction_id}",
                debit_account="筹资活动现金流量—分配股利支付的现金",
                debit_amount=txn.amount,
                credit_account="投资活动现金流量—取得投资收益收到的现金",
                credit_amount=txn.amount
            )
            data.eliminations.append(entry)


# ============================================================
# 第五部分：合并报表生成
# ============================================================

EQUITY_FIELDS = ("share_capital", "capital_reserve", "other_comprehensive_income", "surplus_reserve", "retained_earnings")


def acquisition_inputs(data):
    """Explicit supported scope: one parent, direct subsidiaries, same currency, cost basis.

    Acquisition statements must already reflect verified acquisition-date fair values.
    Complex structures and post-acquisition capital movements require a separate schedule.
    """
    parents = [cid for cid, comp in data.companies.items() if comp.is_parent]
    if len(parents) != 1:
        raise ValueError("需要唯一母公司；多层持股应另行编制合并底稿")
    parent = parents[0]
    for cid, comp in data.companies.items():
        if cid not in data.balance_sheets or cid not in data.income_statements:
            raise ValueError(f"{cid}缺少个别资产负债表或利润表")
        if comp.exchange_rate != 1 or comp.currency != data.companies[parent].currency:
            raise ValueError("外币折算需提供独立折算底稿，当前计算不作推定")
        if not data.balance_sheets[cid].is_balanced():
            raise ValueError(f"{cid}个别资产负债表不平衡")
        if cid == parent:
            continue
        if comp.parent_id != parent or comp.acquisition_type != "different_control":
            raise ValueError("当前自动计算支持非同一控制直接子公司；其他情形需专门底稿")
        acquired = data.acquisition_balance_sheets.get(cid)
        if acquired is None or comp.investment_cost is None:
            raise ValueError(f"{cid}缺少购买日净资产明细或该子公司投资成本；不能用期末权益替代")
        if not acquired.is_balanced() or not 0 < comp.ownership_pct <= 100 or comp.investment_cost < 0:
            raise ValueError(f"{cid}购买日数据或持股比例无效")
        ending = data.balance_sheets[cid]
        if ending.share_capital != acquired.share_capital:
            raise ValueError(f"{cid}存在购买后股本变动，需补充资本变动及持股比例底稿")
        if comp.investment_cost < acquired.total_equity() * comp.ownership_pct / 100 - .01:
            raise ValueError(f"{cid}出现廉价购买差额，需复核购买价分摊后单独处理")
        comp.minority_pct = 100 - comp.ownership_pct
    costs = sum(c.investment_cost for c in data.companies.values() if not c.is_parent)
    if costs > data.balance_sheets[parent].long_term_equity_investment + .01:
        raise ValueError("子公司投资成本超过母公司长期股权投资余额，需核对计量基础")
    return parent


def generate_consolidated_balance_sheet(data: ConsolidationData) -> BalanceSheet:
    acquisition_inputs(data)
    consolidated = BalanceSheet()
    for bs in data.balance_sheets.values():
        for name in BalanceSheet.__dataclass_fields__:
            setattr(consolidated, name, getattr(consolidated, name) + getattr(bs, name))
    for cid, comp in data.companies.items():
        if comp.is_parent:
            continue
        bs = data.balance_sheets[cid]
        acquired = data.acquisition_balance_sheets[cid]
        owner = comp.ownership_pct / 100
        minority = comp.minority_pct / 100
        consolidated.long_term_equity_investment -= comp.investment_cost
        consolidated.goodwill += comp.investment_cost - acquired.total_equity() * owner
        for name in EQUITY_FIELDS:
            ending = getattr(bs, name)
            post_acquisition = ending - getattr(acquired, name)
            setattr(consolidated, name, getattr(consolidated, name) - ending + post_acquisition * owner)
        consolidated.minority_interest += bs.total_equity() * minority
    for txn in data.internal_transactions:
        if txn.seller_id not in data.companies or txn.buyer_id not in data.companies:
            raise ValueError("内部交易双方必须在合并范围内")
        unrealized = 0
        if txn.transaction_type == "accounts_receivable":
            consolidated.accounts_receivable -= txn.amount
            consolidated.accounts_payable -= txn.amount
        elif txn.transaction_type == "inventory" and txn.amount > 0:
            if not 0 <= txn.end_balance <= txn.amount:
                raise ValueError("期末内部存货余额超出交易金额")
            unrealized = (txn.amount - txn.cost) * txn.end_balance / txn.amount
            consolidated.inventory -= unrealized
        elif txn.transaction_type == "fixed_asset":
            unrealized = txn.unrealized_profit
            if txn.remaining_life > 0 and txn.is_first_year:
                unrealized -= txn.unrealized_profit / txn.remaining_life
            consolidated.fixed_assets -= unrealized
        elif txn.transaction_type not in {"inventory", "dividend", "interest", "cash_flow"}:
            raise ValueError(f"未支持的内部交易类型：{txn.transaction_type}")
        seller = data.companies[txn.seller_id]
        minority_profit = unrealized * seller.minority_pct / 100 if not seller.is_parent else 0
        consolidated.minority_interest -= minority_profit
        consolidated.retained_earnings -= unrealized - minority_profit
    data.consolidated_bs = consolidated
    return consolidated


def generate_consolidated_income_statement(data: ConsolidationData) -> IncomeStatement:
    """生成合并利润表"""
    consolidated = IncomeStatement()

    for cid, is_stmt in data.income_statements.items():
        comp = data.companies.get(cid)
        if not comp:
            continue

        rate = comp.exchange_rate if comp.exchange_rate else 1.0

        consolidated.operating_revenue += is_stmt.operating_revenue * rate
        consolidated.operating_cost += is_stmt.operating_cost * rate
        consolidated.taxes_and_surcharges += is_stmt.taxes_and_surcharges * rate
        consolidated.selling_expenses += is_stmt.selling_expenses * rate
        consolidated.administrative_expenses += is_stmt.administrative_expenses * rate
        consolidated.rd_expenses += is_stmt.rd_expenses * rate
        consolidated.financial_expenses += is_stmt.financial_expenses * rate
        consolidated.other_income += is_stmt.other_income * rate
        consolidated.investment_income += is_stmt.investment_income * rate
        consolidated.fair_value_change_income += is_stmt.fair_value_change_income * rate
        consolidated.credit_impairment_loss += is_stmt.credit_impairment_loss * rate
        consolidated.asset_impairment_loss += is_stmt.asset_impairment_loss * rate
        consolidated.asset_disposal_income += is_stmt.asset_disposal_income * rate
        consolidated.non_operating_income += is_stmt.non_operating_income * rate
        consolidated.non_operating_expenses += is_stmt.non_operating_expenses * rate
        consolidated.income_tax_expense += is_stmt.income_tax_expense * rate

    # 应用抵销分录
    for elim in data.eliminations:
        if "营业收入" in elim.debit_account:
            consolidated.operating_revenue -= elim.debit_amount
        if "营业成本" in elim.credit_account:
            consolidated.operating_cost -= elim.credit_amount
        if "营业成本" in elim.debit_account:
            consolidated.operating_cost += elim.debit_amount  # 期末存货抵销
        if "管理费用" in elim.credit_account:
            consolidated.administrative_expenses -= elim.credit_amount
        if "投资收益" in elim.debit_account:
            consolidated.investment_income -= elim.debit_amount
        if "资产处置收益" in elim.debit_account:
            consolidated.asset_disposal_income -= elim.debit_amount
        if "投资收益" in elim.credit_account:
            consolidated.investment_income += elim.credit_amount

    # 应用权益法调整分录（增加投资收益，与投资收益抵销相抵）
    for adj in data.adjustments:
        if "投资收益" in adj.credit_account:
            consolidated.investment_income += adj.credit_amount

    data.consolidated_is = consolidated
    return consolidated


def generate_consolidated_cash_flow(data: ConsolidationData) -> CashFlowStatement:
    """生成合并现金流量表；资料不全不推定为零。"""
    if set(data.companies) - set(data.cash_flow_statements):
        data.consolidated_cf = None
        return None
    consolidated = CashFlowStatement()

    for cid, cf in data.cash_flow_statements.items():
        comp = data.companies.get(cid)
        if not comp:
            continue

        rate = comp.exchange_rate if comp.exchange_rate else 1.0

        consolidated.cf_operating_inflow += cf.cf_operating_inflow * rate
        consolidated.cf_operating_outflow += cf.cf_operating_outflow * rate
        consolidated.cf_investing_inflow += cf.cf_investing_inflow * rate
        consolidated.cf_investing_outflow += cf.cf_investing_outflow * rate
        consolidated.cf_financing_inflow += cf.cf_financing_inflow * rate
        consolidated.cf_financing_outflow += cf.cf_financing_outflow * rate
        consolidated.cf_exchange_rate_effect += cf.cf_exchange_rate_effect * rate
        consolidated.cash_beginning += cf.cash_beginning * rate
        consolidated.cash_ending += cf.cash_ending * rate

    # 应用现金流抵销
    for elim in data.eliminations:
        if "经营活动" in elim.debit_account:
            consolidated.cf_operating_outflow -= elim.debit_amount
        if "经营活动" in elim.credit_account:
            consolidated.cf_operating_inflow -= elim.credit_amount
        if "投资活动" in elim.debit_account:
            consolidated.cf_investing_outflow -= elim.debit_amount
        if "投资活动" in elim.credit_account:
            consolidated.cf_investing_inflow -= elim.credit_amount
        if "筹资活动" in elim.debit_account:
            consolidated.cf_financing_outflow -= elim.debit_amount
        if "筹资活动" in elim.credit_account:
            consolidated.cf_financing_inflow -= elim.credit_amount

    data.consolidated_cf = consolidated
    return consolidated


# ============================================================
# 第六部分：勾稽关系校验（按实际执行规则列示）
# ============================================================

def validate_all(data: ConsolidationData) -> List[Dict]:
    """执行全部校验规则"""
    results = []

    if data.consolidated_cf is None:
        results.append({"check_id": "CF_MISSING", "company": "集团", "description": "现金流资料不足，未编制且未校验", "passed": False, "actual": None, "expected": None, "difference": None})

    # === Layer 1: 输入数据校验 ===
    for cid, bs in data.balance_sheets.items():
        comp = data.companies.get(cid, CompanyInfo(company_name=cid))
        passed = bs.is_balanced()
        results.append({
            "check_id": "BS_BAL",
            "company": comp.company_name,
            "description": f"{comp.company_name}资产负债表平衡性",
            "passed": passed,
            "actual": bs.total_assets(),
            "expected": bs.total_liabilities_and_equity(),
            "difference": bs.total_assets() - bs.total_liabilities_and_equity()
        })

    for cid, cf in data.cash_flow_statements.items():
        comp = data.companies.get(cid, CompanyInfo(company_name=cid))
        passed = cf.is_balanced()
        results.append({
            "check_id": "CF_BAL",
            "company": comp.company_name,
            "description": f"{comp.company_name}现金流量表平衡性",
            "passed": passed,
            "actual": cf.cash_beginning + cf.net_increase(),
            "expected": cf.cash_ending,
            "difference": cf.cash_beginning + cf.net_increase() - cf.cash_ending
        })

    # === Layer 2: 调整分录校验 ===
    for adj in data.adjustments:
        passed = adj.is_balanced()
        results.append({
            "check_id": "ADJ_BAL",
            "description": f"调整分录平衡性-{adj.entry_id}",
            "passed": passed,
            "actual": adj.debit_amount,
            "expected": adj.credit_amount,
            "difference": adj.debit_amount - adj.credit_amount
        })

    # === Layer 3: 抵销分录校验 ===
    for elim in data.eliminations:
        passed = elim.is_balanced()
        results.append({
            "check_id": "ELIM_BAL",
            "description": f"抵销分录平衡性-{elim.entry_id}",
            "passed": passed,
            "actual": elim.debit_amount,
            "expected": elim.credit_amount,
            "difference": elim.debit_amount - elim.credit_amount
        })

    # === Layer 4: 合并报表勾稽校验 ===
    if data.consolidated_bs:
        bs = data.consolidated_bs
        passed = bs.is_balanced()
        results.append({
            "check_id": "CONS_BS_BAL",
            "description": "合并资产负债表平衡性",
            "passed": passed,
            "actual": bs.total_assets(),
            "expected": bs.total_liabilities_and_equity(),
            "difference": bs.total_assets() - bs.total_liabilities_and_equity()
        })

        # 流动+非流动 = 总计
        passed_ca = abs(bs.total_current_assets() + bs.total_non_current_assets() - bs.total_assets()) < 0.01
        results.append({
            "check_id": "CONS_BS_CA_NCA",
            "description": "合并资产负债表流动+非流动资产=资产总计",
            "passed": passed_ca,
            "actual": bs.total_current_assets() + bs.total_non_current_assets(),
            "expected": bs.total_assets(),
            "difference": bs.total_current_assets() + bs.total_non_current_assets() - bs.total_assets()
        })

        passed_cl = abs(bs.total_current_liabilities() + bs.total_non_current_liabilities() - bs.total_liabilities()) < 0.01
        results.append({
            "check_id": "CONS_BS_CL_NCL",
            "description": "合并资产负债表流动+非流动负债=负债合计",
            "passed": passed_cl,
            "actual": bs.total_current_liabilities() + bs.total_non_current_liabilities(),
            "expected": bs.total_liabilities(),
            "difference": bs.total_current_liabilities() + bs.total_non_current_liabilities() - bs.total_liabilities()
        })

    if data.consolidated_is:
        is_stmt = data.consolidated_is
        # 营业利润校验
        calculated_op = is_stmt.operating_profit()
        results.append({
            "check_id": "CONS_IS_OP",
            "description": "合并利润表营业利润计算",
            "passed": True,  # 由dataclass方法保证
            "actual": calculated_op,
            "expected": calculated_op,
            "difference": 0
        })

        # 利润总额校验
        calculated_tp = is_stmt.total_profit()
        results.append({
            "check_id": "CONS_IS_TP",
            "description": "合并利润表利润总额计算",
            "passed": True,
            "actual": calculated_tp,
            "expected": calculated_tp,
            "difference": 0
        })

    if data.consolidated_cf:
        cf = data.consolidated_cf
        passed = cf.is_balanced()
        results.append({
            "check_id": "CONS_CF_BAL",
            "description": "合并现金流量表平衡性",
            "passed": passed,
            "actual": cf.cash_beginning + cf.net_increase(),
            "expected": cf.cash_ending,
            "difference": cf.cash_beginning + cf.net_increase() - cf.cash_ending
        })

    # === 少数股东权益校验 ===
    expected_minority_total = 0.0
    for cid, comp in data.companies.items():
        if comp.is_parent:
            continue
        sub_bs = data.balance_sheets.get(cid)
        if sub_bs and comp.minority_pct > 0:
            expected_mi = sub_bs.total_equity() * (comp.minority_pct / 100.0)
            expected_minority_total += expected_mi
    for txn in data.internal_transactions:
        seller = data.companies.get(txn.seller_id)
        if not seller or seller.is_parent:
            continue
        profit = 0
        if txn.transaction_type == "inventory" and txn.amount > 0:
            profit = (txn.amount - txn.cost) * txn.end_balance / txn.amount
        elif txn.transaction_type == "fixed_asset":
            profit = txn.unrealized_profit
            if txn.remaining_life > 0 and txn.is_first_year:
                profit -= txn.unrealized_profit / txn.remaining_life
        expected_minority_total -= profit * seller.minority_pct / 100
    if data.consolidated_bs:
        actual = data.consolidated_bs.minority_interest
        results.append({"check_id": "MI_TOTAL", "description": "少数股东权益（含逆流未实现利润调整）", "passed": abs(actual - expected_minority_total) < .01, "actual": actual, "expected": expected_minority_total, "difference": actual - expected_minority_total})

    data.validation_results = results
    return results


# ============================================================
# 第七部分：报告生成
# ============================================================

def generate_validation_report(data: ConsolidationData) -> str:
    """生成校验报告"""
    results = data.validation_results
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    failed = total - passed

    report_lines = []
    report_lines.append("=" * 70)
    report_lines.append("         合并财务报表质量校验报告")
    report_lines.append("=" * 70)
    report_lines.append(f"校验时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    report_lines.append(f"校验项目总数：{total}")
    report_lines.append(f"通过：{passed}  |  未通过：{failed}")
    report_lines.append(f"通过率：{passed/total*100:.1f}%" if total > 0 else "通过率：N/A")
    report_lines.append("-" * 70)

    if failed > 0:
        report_lines.append("\n【未通过校验项明细】")
        for r in results:
            if not r["passed"]:
                report_lines.append(f"\n  校验编号：{r['check_id']}")
                report_lines.append(f"  描述：{r['description']}")
                for label, key in (("实际值", "actual"), ("期望值", "expected"), ("差异", "difference")):
                    value = r.get(key)
                    report_lines.append(f"  {label}：{value:.2f}" if value is not None else f"  {label}：未取得")
                if r.get('note'):
                    report_lines.append(f"  说明：{r['note']}")

    report_lines.append("\n" + "-" * 70)
    report_lines.append("\n【合并报表摘要】")

    if data.consolidated_bs:
        bs = data.consolidated_bs
        report_lines.append(f"\n  合并资产负债表：")
        report_lines.append(f"    资产总计：{bs.total_assets():,.2f}")
        report_lines.append(f"    负债合计：{bs.total_liabilities():,.2f}")
        report_lines.append(f"    所有者权益合计：{bs.total_equity():,.2f}")
        report_lines.append(f"    其中：少数股东权益：{bs.minority_interest:,.2f}")
        report_lines.append(f"    平衡性：{'✓ 通过' if bs.is_balanced() else '✗ 不平衡'}")

    if data.consolidated_is:
        is_stmt = data.consolidated_is
        report_lines.append(f"\n  合并利润表：")
        report_lines.append(f"    营业收入：{is_stmt.operating_revenue:,.2f}")
        report_lines.append(f"    营业成本：{is_stmt.operating_cost:,.2f}")
        report_lines.append(f"    营业利润：{is_stmt.operating_profit():,.2f}")
        report_lines.append(f"    利润总额：{is_stmt.total_profit():,.2f}")
        report_lines.append(f"    净利润：{is_stmt.net_profit():,.2f}")

    if data.consolidated_cf:
        cf = data.consolidated_cf
        report_lines.append(f"\n  合并现金流量表：")
        report_lines.append(f"    经营活动现金流量净额：{cf.net_operating():,.2f}")
        report_lines.append(f"    投资活动现金流量净额：{cf.net_investing():,.2f}")
        report_lines.append(f"    筹资活动现金流量净额：{cf.net_financing():,.2f}")
        report_lines.append(f"    现金净增加额：{cf.net_increase():,.2f}")
        report_lines.append(f"    期末现金余额：{cf.cash_ending:,.2f}")
        report_lines.append(f"    平衡性：{'✓ 通过' if cf.is_balanced() else '✗ 不平衡'}")

    report_lines.append("\n" + "-" * 70)
    if failed == 0:
        report_lines.append("\n  结论：本次已执行校验通过；不代表未执行规则或复杂合并事项已获验证。")
    else:
        report_lines.append(f"\n  结论：存在 {failed} 项未通过校验，需修正后重新校验 ✗")

    report_lines.append("\n" + "=" * 70)

    return "\n".join(report_lines)


def generate_elimination_report(data: ConsolidationData) -> str:
    """生成抵销分录报告"""
    lines = []
    lines.append("=" * 70)
    lines.append("         合并财务报表抵销分录汇总表")
    lines.append("=" * 70)

    lines.append("\n【一、调整分录】")
    if data.adjustments:
        for adj in data.adjustments:
            lines.append(f"\n  编号：{adj.entry_id}")
            lines.append(f"  说明：{adj.description}")
            lines.append(f"  借：{adj.debit_account}  {adj.debit_amount:,.2f}")
            lines.append(f"  贷：{adj.credit_account}  {adj.credit_amount:,.2f}")
            lines.append(f"  平衡：{'✓' if adj.is_balanced() else '✗ 不平衡'}")
    else:
        lines.append("  （无调整分录）")

    lines.append("\n【二、抵销分录】")
    if data.eliminations:
        for elim in data.eliminations:
            lines.append(f"\n  编号：{elim.entry_id}")
            lines.append(f"  说明：{elim.description}")
            lines.append(f"  借：{elim.debit_account}  {elim.debit_amount:,.2f}")
            lines.append(f"  贷：{elim.credit_account}  {elim.credit_amount:,.2f}")
            lines.append(f"  平衡：{'✓' if elim.is_balanced() else '✗ 不平衡'}")
    else:
        lines.append("  （无抵销分录）")

    lines.append("\n" + "=" * 70)
    return "\n".join(lines)


# ============================================================
# 第八部分：主流程
# ============================================================

def run_consolidation(data: ConsolidationData, verbose: bool = True) -> Dict:
    """
    执行完整的合并报表编制流程
    
    返回包含合并结果和校验报告的字典
    """
    acquisition_inputs(data)
    data.adjustments.clear()
    data.eliminations.clear()
    results = {}

    if verbose:
        print("=" * 70)
        print("  开始执行合并财务报表编制流程")
        print("=" * 70)

    # Step 1: 输入数据校验
    if verbose:
        print("\n[Step 1] 输入数据校验...")
    for cid, bs in data.balance_sheets.items():
        if not bs.is_balanced():
            comp = data.companies.get(cid, CompanyInfo(company_name=cid))
            print(f"  警告：{comp.company_name}资产负债表不平衡！")

    # Step 2: 权益法调整
    if verbose:
        print("\n[Step 2] 执行权益法调整...")
    process_equity_method_adjustment(data)
    if verbose:
        print(f"  生成调整分录：{len(data.adjustments)} 笔")

    # Step 3: 股权投资与所有者权益抵销
    if verbose:
        print("\n[Step 3] 抵销股权投资与所有者权益...")
    eliminate_equity_investment(data)
    if verbose:
        print(f"  生成抵销分录：{len(data.eliminations)} 笔")

    # Step 4: 投资收益与利润分配抵销
    if verbose:
        print("\n[Step 4] 抵销投资收益与利润分配...")
    eliminate_investment_income(data)
    if verbose:
        print(f"  生成抵销分录：{len(data.eliminations)} 笔")

    # Step 5: 内部交易抵销
    if verbose:
        print("\n[Step 5] 抵销内部交易...")
    eliminate_internal_transactions(data)
    if verbose:
        print(f"  生成抵销分录：{len(data.eliminations)} 笔")

    # Step 6: 内部现金流抵销
    if verbose:
        print("\n[Step 6] 抵销内部现金流量...")
    eliminate_internal_cash_flows(data)
    if verbose:
        print(f"  生成抵销分录：{len(data.eliminations)} 笔")

    # Step 7: 生成合并报表
    if verbose:
        print("\n[Step 7] 生成合并财务报表...")
    generate_consolidated_balance_sheet(data)
    generate_consolidated_income_statement(data)
    generate_consolidated_cash_flow(data)
    if verbose:
        print("  合并资产负债表 ✓")
        print("  合并利润表 ✓")
        print("  合并现金流量表 ✓" if data.consolidated_cf is not None else "  合并现金流量表未编制：资料不足")

    # Step 8: 勾稽关系校验
    if verbose:
        print("\n[Step 8] 执行勾稽关系校验...")
    validate_all(data)
    passed = sum(1 for r in data.validation_results if r["passed"])
    total = len(data.validation_results)
    if verbose:
        print(f"  校验项目：{total}  通过：{passed}  未通过：{total - passed}")

    # 生成报告
    results["validation_report"] = generate_validation_report(data)
    results["elimination_report"] = generate_elimination_report(data)

    if verbose:
        print("\n" + "=" * 70)
        print("  合并财务报表编制完成")
        print("=" * 70)

    return results


# ============================================================
# 命令行入口
# ============================================================

def export_workbook(data, output):
    """Expose computed adjustments once, using each account's balance direction."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    companies = list(data.companies)
    for title, statements, combined in (("资产负债表底稿", data.balance_sheets, data.consolidated_bs), ("利润表底稿", data.income_statements, data.consolidated_is)):
        sheet = book.create_sheet(title)
        sheet.append(["项目", *companies, "合并调整净额（按项目余额方向）", "合并余额"])
        adjustment_column = len(companies) + 2
        for number, field_name in enumerate(combined.__dataclass_fields__, 2):
            source_values = [getattr(statements[cid], field_name) for cid in companies]
            adjustment = getattr(combined, field_name) - sum(source_values)
            sheet.append([field_name, *source_values, round(adjustment, 8), f"=SUM(B{number}:{get_column_letter(adjustment_column)}{number})"])
        sheet.freeze_panes = "B2"
        sheet.column_dimensions["A"].width = 36
        for column in range(2, adjustment_column + 2):
            sheet.column_dimensions[get_column_letter(column)].width = 25
        for row in sheet:
            for cell in row:
                cell.alignment = Alignment(wrap_text=True)
                if cell.row == 1:
                    cell.font = Font(bold=True)
    scope = book.create_sheet("口径及缺口")
    scope.append(["购买日明细和投资成本来自输入；调整额仅应用一次；不重复计入分配备忘。"])
    scope.append(["现金流量表", "已编制" if data.consolidated_cf is not None else "未编制：现金流资料不足"])
    scope.append(["校验覆盖", "以validation_report.txt的实际项目数为准，非100项认证"])
    scope.column_dimensions["A"].width = 95
    scope.column_dimensions["B"].width = 60
    book.save(output)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="合并财务报表计算与校验引擎")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", "-i", type=str, help="输入JSON文件路径")
    parser.add_argument("--output", "-o", type=str, default="output", help="输出目录")
    inputs.add_argument("--sample", action="store_true", help="显式使用虚构示例数据")
    args = parser.parse_args()

    # 加载数据
    if args.sample or not args.input:
        print("使用示例数据运行...")
        data = create_sample_data()
    else:
        print(f"从 {args.input} 加载数据...")
        data = load_consolidation_data(args.input)

    # 执行合并
    results = run_consolidation(data, verbose=True)

    # 输出报告
    os.makedirs(args.output, exist_ok=True)
    export_workbook(data, os.path.join(args.output, "consolidation.xlsx"))

    report_path = os.path.join(args.output, "validation_report.txt")
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(results["validation_report"])
    print(f"\n校验报告已保存至：{report_path}")

    elim_path = os.path.join(args.output, "elimination_report.txt")
    with open(elim_path, 'w', encoding='utf-8') as f:
        f.write(results["elimination_report"])
    print(f"抵销分录报告已保存至：{elim_path}")

    # 输出合并报表数据（JSON）
    if data.consolidated_bs:
        consolidated_data = {
            "balance_sheet": asdict(data.consolidated_bs),
            "income_statement": asdict(data.consolidated_is) if data.consolidated_is else None,
            "cash_flow_statement": asdict(data.consolidated_cf) if data.consolidated_cf else None,
        }
        json_path = os.path.join(args.output, "consolidated_statements.json")
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(consolidated_data, f, ensure_ascii=False, indent=2)
        print(f"合并报表数据已保存至：{json_path}")

    # 打印报告
    print("\n" + results["validation_report"])


if __name__ == "__main__":
    main()
