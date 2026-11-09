# 合并财务报表工作底稿模板使用说明

> 本文件说明合并工作底稿的数据输入格式和模板使用方法。

## 一、数据输入格式（JSON）

编制合并财务报表时，需准备以下JSON格式数据文件：

```json
{
  "companies": [
    {
      "company_id": "P001",
      "company_name": "母公司",
      "is_parent": true,
      "ownership_pct": 100.0,
      "minority_pct": 0.0,
      "acquisition_type": "existing",
      "currency": "CNY",
      "exchange_rate": 1.0
    },
    {
      "company_id": "S001",
      "company_name": "子公司A",
      "is_parent": false,
      "parent_id": "P001",
      "ownership_pct": 80.0,
      "minority_pct": 20.0,
      "acquisition_date": "2024-01-01",
      "acquisition_type": "different_control",
      "consolidation_start": "2024-01-01",
      "currency": "CNY",
      "exchange_rate": 1.0
    }
  ],
  "balance_sheets": {
    "P001": {
      "monetary_funds": 5000000,
      "accounts_receivable": 3000000,
      "inventory": 8000000,
      "long_term_equity_investment": 12000000,
      "fixed_assets": 15000000,
      "intangible_assets": 2000000,
      "accounts_payable": 4000000,
      "short_term_loans": 3000000,
      "share_capital": 10000000,
      "capital_reserve": 5000000,
      "surplus_reserve": 3000000,
      "retained_earnings": 20000000
    }
  },
  "income_statements": {
    "P001": {
      "operating_revenue": 50000000,
      "operating_cost": 35000000,
      "taxes_and_surcharges": 500000,
      "selling_expenses": 3000000,
      "administrative_expenses": 4000000,
      "rd_expenses": 2000000,
      "financial_expenses": 500000,
      "investment_income": 1000000,
      "income_tax_expense": 3000000
    }
  },
  "cash_flow_statements": {
    "P001": {
      "cf_operating_inflow": 55000000,
      "cf_operating_outflow": 42000000,
      "cf_investing_inflow": 2000000,
      "cf_investing_outflow": 5000000,
      "cf_financing_inflow": 5000000,
      "cf_financing_outflow": 3000000,
      "cash_beginning": 3000000,
      "cash_ending": 15000000
    }
  },
  "internal_transactions": [
    {
      "transaction_id": "INT001",
      "transaction_type": "inventory",
      "seller_id": "P001",
      "buyer_id": "S001",
      "amount": 5000000,
      "cost": 3500000,
      "end_balance": 2000000
    },
    {
      "transaction_id": "INT002",
      "transaction_type": "accounts_receivable",
      "seller_id": "P001",
      "buyer_id": "S001",
      "amount": 800000
    },
    {
      "transaction_id": "INT003",
      "transaction_type": "fixed_asset",
      "seller_id": "P001",
      "buyer_id": "S002",
      "amount": 1000000,
      "cost": 800000,
      "unrealized_profit": 200000,
      "end_balance": 1000000,
      "remaining_life": 5,
      "is_first_year": true
    },
    {
      "transaction_id": "INT004",
      "transaction_type": "dividend",
      "seller_id": "S001",
      "buyer_id": "P001",
      "amount": 500000
    }
  ]
}
```

## 二、内部交易类型说明

| transaction_type | 说明 | 必填字段 |
|-----------------|------|---------|
| inventory | 内部存货交易 | amount, cost, end_balance |
| accounts_receivable | 内部应收应付 | amount |
| fixed_asset | 内部固定资产交易 | amount, cost, unrealized_profit, end_balance, remaining_life, is_first_year |
| dividend | 内部股利分配 | amount |

## 三、合并范围类型说明

| acquisition_type | 说明 | 商誉处理 |
|-----------------|------|---------|
| same_control | 同一控制下企业合并 | 无商誉，按账面价值合并 |
| different_control | 非同一控制下企业合并 | 可能产生商誉，按公允价值合并 |
| existing | 原有子公司 | 按账面价值合并 |

## 四、运行方式

### 方式一：使用JSON数据文件
```bash
python scripts/consolidation_calculator.py --input data.json --output ./output
```

### 方式二：使用示例数据测试
```bash
python scripts/consolidation_calculator.py --sample --output ./output
```

## 五、输出文件

运行后将在输出目录生成以下文件：

| 文件 | 说明 |
|------|------|
| validation_report.txt | 质量校验报告（含100项校验结果） |
| elimination_report.txt | 抵销分录汇总表 |
| consolidated_statements.json | 合并报表数据（JSON格式） |

## 六、合并工作底稿结构（手工编制参考）

编制合并报表时，工作底稿应包含以下列：

```
| 项目 | 母公司 | 子公司A | 子公司B | ... | 合计金额 | 调整(借) | 调整(贷) | 抵销(借) | 抵销(贷) | 少数股东 | 合并金额 |
```

编制顺序：
1. 录入个别报表数据
2. 计算合计金额
3. 编制调整分录（政策统一、公允价值、权益法）
4. 编制抵销分录（股权投资、内部交易、现金流）
5. 计算合并金额 = 合计 ± 调整 ± 抵销
6. 勾稽关系校验
