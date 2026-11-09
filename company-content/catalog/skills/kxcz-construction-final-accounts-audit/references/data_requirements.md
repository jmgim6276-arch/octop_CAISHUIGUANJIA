# 数据输入规范

## 项目基本信息（必填）

| 字段名 | 字段类型 | 示例值 | 说明 |
|--------|----------|--------|------|
| unit_name | string | XX市交通局 | 被审核单位名称 |
| project_name | string | XX大桥新建工程 | 建设项目名称 |
| report_date | date | 2024-12-31 | 财务报表截止日/期间 |
| preparer | string | 张三 | 编制人姓名 |
| preparer_date | date | 2025-01-15 | 编制日期 |
| reviewer | string | 李四 | 复核人姓名 |
| reviewer_date | date | 2025-01-20 | 复核日期 |
| firm_name | string | XX会计师事务所 | 事务所名称 |
| partner | string | 王五 | 签字合伙人 |

## E区-项目批复数据

| 字段名 | 字段类型 | 示例值 | 说明 |
|--------|----------|--------|------|
| proposal_approval | object | {dept: "XX发改委", doc_no: "XX发改[2020]123号", date: "2020-03-15", content: "..."} | 项目建议书批文 |
| feasibility_approval | object | {dept, doc_no, date, content} | 可行性研究报告批文 |
| design_approval | object | {dept, doc_no, date, estimated_amount: 50000000, content} | 初步设计概算批文 |
| investment_plan | object | {dept, doc_no, date, planned_amount} | 固定资产投资计划 |
| site_approval | object | {doc_no, date} | 选址意见书 |
| env_approval | object | {doc_no, date} | 环境影响评估审核文件 |
| water_approval | object | {doc_no, date} | 水土保护方案审核文件 |
| land_plan_approval | object | {doc_no, date} | 建设用地规划许可证 |
| construction_approval | object | {doc_no, date} | 建设工程施工许可证 |
| land_use_approval | object | {doc_no, date} | 建设用地征用/划拨手续审批文件 |

## F区-概算执行数据

```yaml
budget_items:  # 概算分项
  - category: "建筑工程"        # 概算类别
    budget_amount: 20000000    # 概算金额
    actual_amount: 18500000    # 实际投资金额
    variance_reason: ""        # 差异原因（超概算30%以上时必填）
  - category: "安装工程"
    budget_amount: 8000000
    actual_amount: 9500000
    variance_reason: "安装设备品牌升级，单价上升"
  - category: "设备购置"
    budget_amount: 15000000
    actual_amount: 16200000
    variance_reason: ""
  - category: "其他费用"
    budget_amount: 7000000
    actual_amount: 6800000
    variance_reason: ""
```

## G区-建设资金来源数据

### G1 项目拨款
```yaml
appropriations:  # 拨款明细
  - fund_type: "中央预算内投资"       # 资金性质
    approval_unit: "中华人民共和国财政部"  # 拨款单位
    approved_amount: 10000000         # 批复金额
    book_amount: 10000000            # 账面金额
    adjustment: 0                    # 调整数
    arrival_date: "2020-06-15"       # 到位日期
    voucher_no: "记-001"             # 凭证号
    bank_account: "工行XX支行1234567890"  # 收款单位开户行及账号
  - fund_type: "省级配套资金"
    approval_unit: "XX省财政厅"
    approved_amount: 5000000
    book_amount: 4500000
    adjustment: 0
    arrival_date: "2020-08-20"
    voucher_no: "记-012"
    bank_account: "工行XX支行1234567890"
```

### G2 项目资本
```yaml
capitals:  # 资本明细
  - investor: "XX市交通投资有限公司"  # 投资单位名称
    amount: 20000000                # 金额
    adjustment: 0                  # 审核调整
    contract_amount: 20000000      # 合同规定金额
    verification_report_no: "XX验字[2020]001号"  # 验资报告编号
```

### G6 项目借款
```yaml
loans:  # 借款明细
  - contract_no: "2020借字第001号"     # 借款合同编号
    lender: "中国工商银行XX分行"         # 贷款银行
    loan_type: "专门借款"               # 借款类型（专门借款/一般借款）
    principal: 15000000               # 借款本金
    interest_rate: 0.0435             # 年利率
    drawdown_date: "2020-05-01"       # 借款日期
    maturity_date: "2025-05-01"       # 到期日期
    arrived_amount: 15000000          # 实际到位金额
    repaid_amount: 3000000            # 已偿还金额
    interest_expense: 652500          # 利息支出
    capitalized_interest: 580000      # 资本化利息
    non_capitalized_interest: 72500   # 费用化利息
    capitalization_start: "2020-05-01"  # 资本化开始日
    capitalization_stop: "2024-12-31"   # 资本化停止日
```

## H区-建设资金使用数据

```yaml
expenditures:
  building_investment:  # 建安投资
    - contract_no: "HT-001"
      contract_name: "主体工程施工"
      contractor: "XX建筑工程公司"
      book_amount: 18500000
      adjusted_amount: 18200000
  equipment_investment:  # 设备投资
    - equipment_name: "电梯设备"
      specification: "XX型"
      book_amount: 2000000
      adjusted_amount: 2000000
  deferred_investment:  # 待摊投资
    - category: "建设单位管理费"
      book_amount: 1500000
    - category: "勘察设计费"
      book_amount: 800000
    - category: "可行性研究费"
      book_amount: 300000
  other_investment:  # 其他投资
    - category: "生产职工培训费"
      book_amount: 200000
```

## J区-工程结算数据

```yaml
settlements:
  - contract_no: "HT-001"           # 合同编号
    contract_name: "主体工程施工"      # 合同名称
    contractor: "XX建筑工程公司"       # 施工单位
    book_amount: 18500000           # 财务账面结算金额
    verified_amount: 18200000       # 造价审定金额
    difference: 300000             # 差额（自动计算）
    report_no: "造价审字[2024]001号"  # 报告编号
    remark: ""                      # 备注
```

## L区-资产交付使用数据

```yaml
delivered_assets:
  fixed_assets:  # 固定资产
    buildings:  # 房屋、建筑物
      - asset_name: "办公楼"
        construction: 5000000     # 建筑工程
        equipment_purchase: 0     # 设备购置
        equipment_base: 0        # 设备基座价值
        installation: 0          # 安装工程
        deferred: 300000         # 摊入费用
        direct: 0               # 直接形成的资产
        vat_deductible: 0       # 可抵扣增值税进项税
    installed_equipment:  # 需安装的机械设备
      - asset_name: "中央空调系统"
        construction: 200000
        equipment_purchase: 1500000
        equipment_base: 100000
        installation: 200000
        deferred: 80000
        direct: 0
        vat_deductible: 156000
    non_installed_equipment:  # 不需安装的机械设备
      - asset_name: "消防设备"
        construction: 0
        equipment_purchase: 500000
        equipment_base: 0
        installation: 0
        deferred: 0
        direct: 0
        vat_deductible: 65000
  current_assets:  # 流动资产
    tools:  # 工器具
      - asset_name: "办公家具"
        direct: 200000
  intangible_assets:  # 无形资产
    - asset_name: "土地使用权"
      direct: 1000000
  long_term_prepaid:  # 长期待摊费用
    - asset_name: "装修费"
      direct: 300000
```

## 数据输入方式

### 方式1：Excel文件输入
用户提供Excel文件，每个Sheet对应一类数据。Sheet名须匹配上述各区标识（如"E-批复"、"G1-拨款"等）。

### 方式2：JSON/CSV输入
用户提供结构化数据文件，字段名匹配上表定义。

### 方式3：对话逐步输入
用户在对话中提供项目信息，技能逐步引导收集各区域数据。

### 方式4：混合输入
部分数据通过文件上传，部分通过对话补充。
