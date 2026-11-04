---
name: kxcz-due-diligence
description: 尽职调查技能。生成定制化的财务尽职调查清单，覆盖八大业务循环（采购到付款、销售到收款、生产与仓储、薪酬与人力、投资与筹资、固定资产、资金管理、财务报告），支持IPO（纳斯达克/香港/内地A股）、并购、融资、内控等多种尽调场景，可适配US
  GAAP/IFRS/PRC GAAP等不同会计准则、地区和行业特殊要求，支持集团架构下母公司层面与子公司层面资料区分，输出中英双语对照版本。触发词：财务尽调、尽职调查、due diligence、尽调清单、尽调资料清单、财务尽职调查、IPO尽调、并购尽调、融资尽调、内控尽调、FDD、财务DD、尽调检查清单、财务核查、财务审慎调查。
agent_created: true
display_name: 财务尽职调查
metadata:
  kxcz:
    category: audit
    source_name: wangzhonghua-due-diligence
    source_content_sha256: 46023d6f96c2f882239aec5f03c9069d4e8f4f2127c3e28a39f8729da2ce209a
    catalog_version: 2026.11.02
---


## 凯旋创智业务适配（2026-11-04）

所有金额从同一份输入生成；交付前逐项核对摘要、清单及附件一致，特别核对60000与600000等数量级差异及单位。

# 尽职调查技能 (Financial Due Diligence Checklist)

## Overview

This skill generates tailored financial due diligence (FDD) checklists covering the full lifecycle of a financial investigation. It produces structured, bilingual (Chinese/English) checklists that adapt to the user's specific scenario, accounting standards, industry, and corporate structure.

## Workflow Decision Tree

When a user requests a due diligence checklist, follow this decision tree to determine the configuration:

```
User Request
    │
    ├── Identify Scenario
    │   ├── IPO (NASDAQ / Hong Kong / A-Share)
    │   ├── M&A (buy-side / sell-side)
    │   ├── Financing (equity / debt / hybrid)
    │   └── Internal Control / Compliance Review
    │
    ├── Determine Accounting Standards
    │   ├── US GAAP
    │   ├── IFRS
    │   ├── PRC GAAP (中国企业会计准则)
    │   └── Other (ask user)
    │
    ├── Identify Industry (if specified)
    │   ├── Manufacturing / Healthcare / TMT / Real Estate / Financial Services / etc.
    │   └── Apply industry-specific items from references/industries.md
    │
    ├── Determine Corporate Structure
    │   ├── Single entity
    │   └── Group structure → distinguish Parent vs Subsidiary level
    │
    └── Generate Checklist
        ├── Select relevant business cycles
        ├── Apply scenario weight adjustments
        ├── Apply accounting standard mappings
        └── Output bilingual table format
```

## Step 1: Gather Requirements

Before generating the checklist, collect the following information from the user. If any field is unspecified, make reasonable assumptions and note them in the output header.

| Field | Options | Default |
|-------|---------|---------|
| Scenario | IPO / M&A / Financing / Internal Control | Ask if missing |
| Listing Exchange (if IPO) | NASDAQ / HKEX / SSE-SZSE (A股) / Other | — |
| Accounting Standard | US GAAP / IFRS / PRC GAAP / Other | PRC GAAP |
| Industry | Manufacturing / Healthcare / TMT / Financial Services / Real Estate / Retail / Other | General |
| Corporate Structure | Single entity / Group (parent + subsidiaries) | Single entity |
| Language | Bilingual (default) / Chinese only / English only | Bilingual |
| Special Concerns | Any specific risk areas to emphasize | — |

Ask the user concisely for missing critical fields. Do not require all fields — proceed with defaults for non-critical items.

## Step 2: Select and Weight Business Cycles

Based on the scenario, activate and weight each business cycle. Load `references/business_cycles.md` for the detailed checklist items within each cycle.

### The Eight Business Cycles

| # | Cycle (EN) | Cycle (CN) | IPO Weight | M&A Weight | Financing Weight | Internal Control |
|---|-----------|-----------|------------|------------|------------------|------------------|
| 1 | Procure-to-Pay (P2P) | 采购到付款 | ★★★ | ★★★ | ★★ | ★★★ |
| 2 | Order-to-Cash (O2C) | 销售到收款 | ★★★ | ★★★ | ★★★ | ★★★ |
| 3 | Production & Inventory | 生产与仓储 | ★★★ | ★★★ | ★★ | ★★ |
| 4 | Payroll & HR | 薪酬与人力 | ★★★ | ★★ | ★★ | ★★ |
| 5 | Investment & Financing | 投资与筹资 | ★★★ | ★★★ | ★★★ | ★★ |
| 6 | Fixed Assets | 固定资产 | ★★ | ★★ | ★ | ★★ |
| 7 | Treasury & Cash Management | 资金管理 | ★★★ | ★★★ | ★★★ | ★★★ |
| 8 | Financial Reporting | 财务报告 | ★★★ | ★★★ | ★★★ | ★★★ |

★ = Standard coverage; ★★ = Enhanced coverage; ★★★ = Exhaustive coverage

### Scenario-Specific Adjustments

After loading `references/business_cycles.md`, apply the adjustments documented in `references/scenarios.md`:

- **IPO (NASDAQ)**: Emphasize revenue recognition (ASC 606), equity structure, related-party transactions, VIE structure disclosures, SOX readiness, PCAOB audit requirements.
- **IPO (HKEX)**: Emphasize connected transactions, HKFRS/IFRS compliance, listing rule compliance, historical financial track record, working capital sufficiency.
- **IPO (A-Share)**: Emphasize PRC GAAP compliance, related-party transactions (关联交易), connected guarantees (关联担保), fund appropriation (资金占用), tax compliance history.
- **M&A**: Emphasize normalized EBITDA, net debt, working capital, quality of earnings, contingent liabilities, synergies validation, purchase price allocation readiness.
- **Financing**: Emphasize debt structure, covenants, collateral, cash flow projections, liquidity ratios, contingent liabilities, off-balance-sheet items.
- **Internal Control**: Emphasize segregation of duties, authorization matrices, process documentation, system access controls, fraud risk assessment.

## Step 3: Apply Accounting Standard Mappings

For each checklist item that references accounting standards (e.g., revenue recognition, lease accounting, impairment), provide the correct standard reference based on the selected GAAP. Common mappings:

| Topic | US GAAP | IFRS | PRC GAAP |
|-------|---------|------|----------|
| Revenue Recognition | ASC 606 | IFRS 15 | CAS 14 (新收入准则) |
| Leases | ASC 842 | IFRS 16 | CAS 21 (新租赁准则) |
| Financial Instruments | ASC 326 (CECL) | IFRS 9 | CAS 22 |
| Business Combinations | ASC 805 | IFRS 3 | CAS 20 |
| Impairment of Assets | ASC 360 | IAS 36 | CAS 8 |
| Inventory | ASC 330 | IAS 2 | CAS 1 |
| Intangible Assets | ASC 350 | IAS 38 | CAS 6 |
| Income Taxes | ASC 740 | IAS 12 | CAS 18 |
| Consolidation | ASC 810 | IFRS 10 | CAS 33 |

## Step 4: Handle Group Structure

When the target is a group company, generate the checklist in a matrix format that distinguishes:

1. **Parent-Level Items (母公司层面)**: Financial reports preparation, investment accounting, consolidation process, intercompany reconciliation, equity structure, tax planning at group level.
2. **Subsidiary-Level Items (子公司层面)**: Operational ledger detail, local statutory filings, local tax compliance, local bank accounts, subsidiary-specific contracts and commitments.
3. **Shared/Group-Wide Items (集团层面)**: Consolidated financial statements, group transfer pricing documentation, group treasury policies, group audit reports, enterprise risk management.

Label each checklist item in the output with [Parent] / [Subsidiary] / [Group] tags.

## Step 5: Generate the Output

### Output Format

Produce the checklist as a structured **bilingual Markdown table** with the following columns:

| # | Business Cycle (业务循环) | Checklist Item (清单项目) | Scenario Emphasis (场景重点) | GAAP Ref (准则引用) | Entity Level (实体层面) | Request Status (索取状态) | Notes (备注) |
|---|--------------------------|--------------------------|----------------------------|---------------------|------------------------|---------------------------|--------------|

Additional columns for tracking:
- **Request Status**: □ Not requested / ◐ Partially received / ✓ Fully received / ✗ Not available
- **Notes**: For observations, follow-up items, or document references

### Output Structure

```
# 财务尽职调查资料清单
# Financial Due Diligence Request List

## Header Information (基本信息)
[Project info, target company, scenario, standards, date, etc.]

## Cycle 1: Procure-to-Pay / 采购到付款 [★★★]
| # | ... | ... | ... | ... | ... | ... | ... |
...

## Cycle 2: Order-to-Cash / 销售到收款 [★★★]
...

[Continue for all relevant cycles]

## Appendix A: Acronyms & Terminology
## Appendix B: Document Request Log (资料索取记录模板)
```

### Bilingual Convention

- Primary headers in Chinese, with English in parentheses or on the next line.
- Each checklist item written in Chinese first, followed by English translation.
- Accounting standard references in the original language of the standard.
- Use the detailed item templates from `references/business_cycles.md` to ensure completeness.

## Step 6: Deliver the Checklist

After generating the checklist:

1. Write it to a Markdown file in the workspace (e.g., `FDD_Checklist_[Company]_[Scenario]_[Date].md`).
2. Inform the user of the output path.
3. Offer to export to Excel (`.xlsx`) if the user needs a tracking spreadsheet format.
4. Remember to save the generation configuration for easy regeneration or updates.

## References

This skill bundles detailed reference documentation:

- **`references/business_cycles.md`**: Detailed checklist items for each of the 8 business cycles, including sub-categories and specific document requests. Load this when generating any checklist.
- **`references/scenarios.md`**: Scenario-specific emphasis items, additional questions, and risk focus areas for IPO, M&A, financing, and internal control.
- **`references/industries.md`**: Industry-specific supplementary checklist items for common sectors (manufacturing, healthcare, TMT, financial services, real estate, retail, construction, energy).
- **`references/gaap_checkpoints.md`**: Key GAAP-specific audit checkpoints and red flags by standard.

### When to Load References

- Always load `references/business_cycles.md` when generating a full checklist.
- Load `references/scenarios.md` for scenario-specific adjustments.
- Load `references/industries.md` only when the user specifies a particular industry.
- Load `references/gaap_checkpoints.md` when the user specifies a non-PRC GAAP standard or when cross-border/comparative analysis is needed.

## Quality Checklist

Before delivering, verify:

- [ ] All 8 business cycles addressed (even if some are weighted lower)
- [ ] Scenario-specific emphasis items included
- [ ] Correct accounting standard references
- [ ] Group structure labels applied (if applicable)
- [ ] Industry-specific items added (if specified)
- [ ] Bilingual format maintained throughout
- [ ] Request Status column included for tracking
- [ ] Header information section complete
