"""Regression cases from the 2026-11-04 business acceptance run."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from octop.infra.agents.security.pii_detector import detect_pii

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "company-content/skill-overrides"


def load_skill(slug: str, name: str):
    if name == "official_reference.py":
        pytest.importorskip("bs4")
    path = OVERRIDES / slug / "scripts" / name
    module_name = "company_" + path.stem
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "suffix",
    [
        "check-variant-0ca9e487",
        "check-variant-7c257f63",
        "guard-variant-2a6704ea",
        "guard-variant-7b77fe8c",
    ],
)
def test_skill_name_is_not_an_api_key(suffix: str) -> None:
    text = f"tests/kxcz-tax-risk-{suffix}/skill/SKILL.md"
    assert detect_pii(text) == []


@pytest.mark.parametrize("prefix", ["sk-", "sk-proj-", "sk-ant-"])
def test_actual_key_is_still_detected(prefix: str) -> None:
    key = prefix + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5"
    matches = detect_pii(f'api_key="{key}"')
    assert any(match["value"] == key for match in matches)


def test_progress_payment_accumulates_current_and_prior_payments() -> None:
    module = load_skill("kxcz-construction-execution", "progress_payment_audit.py")
    book = module.build(
        {
            "project": {"pay_ratio": 0.8},
            "items": [{"reported_qty": 1, "unit_price": 200000}],
            "deductions": {"advance_recovery": 20000, "retention_rate": 0.03},
            "prior_paid": 50000,
        }
    )
    sheet = book["费用与扣减计算"]
    assert sheet["B18"].value == "=B15+B17"
    assert "未提供" in str(sheet["B20"].value)


def test_growth_rate_cli_does_not_silently_drop_inputs(tmp_path: Path) -> None:
    script = OVERRIDES / "kxcz-tax-risk-check-variant-7c257f63/scripts/tax_risk_check.py"
    output = tmp_path / "risk.md"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--company",
            "虚构验收",
            "--input-growth",
            "200",
            "--revenue-growth",
            "200",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = output.read_text("utf-8")
    assert "进项税额异常增长" in report and "收入大幅增长" in report
    assert "资料不足" in report
    assert "状况良好" not in report


def test_unknown_law_heading_cannot_inherit_previous_law() -> None:
    module = load_skill("kxcz-finance-tax-law", "law_search.py")
    articles = module.extract_articles(
        "## 一、《中华人民共和国税收征收管理法》\n**第一条** 征管内容\n\n## 二、增值税核心法规要点\n**第三条** 增值税内容\n"
    )
    assert articles[0]["law_name"] == "中华人民共和国税收征收管理法"
    assert articles[1]["law_name"] != "中华人民共和国税收征收管理法"


def consolidation_fixture(module):
    data = module.ConsolidationData()
    data.companies = {
        "P": module.CompanyInfo(company_id="P", is_parent=True),
        "S": module.CompanyInfo(
            company_id="S",
            parent_id="P",
            ownership_pct=80,
            minority_pct=20,
            acquisition_type="different_control",
        ),
    }
    data.companies["S"].investment_cost = 720
    data.acquisition_balance_sheets = {
        "S": module.BalanceSheet(monetary_funds=900, share_capital=900)
    }
    data.balance_sheets = {
        "P": module.BalanceSheet(
            monetary_funds=880,
            inventory=300,
            accounts_receivable=100,
            long_term_equity_investment=720,
            accounts_payable=400,
            short_term_loans=400,
            share_capital=1000,
            retained_earnings=200,
        ),
        "S": module.BalanceSheet(
            monetary_funds=1300,
            inventory=200,
            accounts_payable=100,
            short_term_loans=400,
            share_capital=900,
            retained_earnings=100,
        ),
    }
    data.income_statements = {
        "P": module.IncomeStatement(
            operating_revenue=1000, operating_cost=600, administrative_expenses=200
        ),
        "S": module.IncomeStatement(
            operating_revenue=600, operating_cost=400, administrative_expenses=100
        ),
    }
    data.internal_transactions = [
        module.InternalTransaction(
            transaction_type="accounts_receivable", seller_id="P", buyer_id="S", amount=100
        ),
        module.InternalTransaction(
            transaction_type="inventory",
            seller_id="P",
            buyer_id="S",
            amount=200,
            cost=150,
            end_balance=100,
        ),
    ]
    return data


def test_consolidation_preserves_equity_components_and_acquisition_basis():
    module = load_skill("kxcz-consolidated-statements", "consolidation_calculator.py")
    data = consolidation_fixture(module)
    module.run_consolidation(data, verbose=False)
    bs = data.consolidated_bs
    assert bs.share_capital == 1000
    assert bs.retained_earnings == 255
    assert bs.accounts_payable == 400
    assert bs.minority_interest == pytest.approx(200)
    assert bs.goodwill == 0
    assert bs.total_assets() == 2655
    assert bs.total_liabilities() == 1200
    assert bs.total_equity() == 1455
    assert data.consolidated_is.net_profit() == 275
    assert data.consolidated_is.operating_revenue == 1400


def test_consolidation_does_not_invent_acquisition_data_or_cash_flows():
    module = load_skill("kxcz-consolidated-statements", "consolidation_calculator.py")
    data = consolidation_fixture(module)
    assert module.generate_consolidated_cash_flow(data) is None
    data.acquisition_balance_sheets = {}
    with pytest.raises(ValueError, match="购买日"):
        module.generate_consolidated_balance_sheet(data)


def test_consolidation_keeps_investments_outside_the_group():
    module = load_skill("kxcz-consolidated-statements", "consolidation_calculator.py")
    data = consolidation_fixture(module)
    data.balance_sheets["P"].long_term_equity_investment += 50
    data.balance_sheets["P"].share_capital += 50
    result = module.generate_consolidated_balance_sheet(data)
    assert result.long_term_equity_investment == 50
    assert result.share_capital == 1050
    assert result.is_balanced()


def test_goodwill_uses_acquisition_equity_instead_of_ending_equity():
    module = load_skill("kxcz-consolidated-statements", "consolidation_calculator.py")
    data = consolidation_fixture(module)
    data.companies["S"].investment_cost = 820
    data.balance_sheets["P"].monetary_funds -= 100
    data.balance_sheets["P"].long_term_equity_investment += 100
    result = module.generate_consolidated_balance_sheet(data)
    assert result.goodwill == 100
    assert result.retained_earnings == 255
    assert result.is_balanced()


def test_upstream_unrealized_profit_reduces_minority_equity():
    module = load_skill("kxcz-consolidated-statements", "consolidation_calculator.py")
    data = consolidation_fixture(module)
    data.internal_transactions[1].seller_id = "S"
    data.internal_transactions[1].buyer_id = "P"
    module.run_consolidation(data, verbose=False)
    assert data.consolidated_bs.minority_interest == pytest.approx(195)
    assert data.consolidated_bs.retained_earnings == 260
    check = next(item for item in data.validation_results if item["check_id"] == "MI_TOTAL")
    assert check["actual"] == pytest.approx(195) and check["passed"]


def test_audit_word_review_finds_all_three_seeded_differences(monkeypatch, tmp_path):
    from docx import Document

    fixture = tmp_path / "financial-review.docx"
    document = Document()
    document.add_paragraph(
        "表A除货币资金和应收账款外无其他资产；表B利润仅按收入减成本减期间费用计算，无税费及其他损益。"
    )
    for rows in (
        [
            ["项目", "列示金额"],
            ["货币资金", "100000"],
            ["应收账款", "50000"],
            ["列示资产合计", "160000"],
        ],
        [
            ["项目", "列示金额"],
            ["营业收入", "200000"],
            ["营业成本", "120000"],
            ["期间费用", "40000"],
            ["列示利润", "50000"],
        ],
    ):
        table = document.add_table(rows=0, cols=2)
        for label, value in rows:
            cells = table.add_row().cells
            cells[0].text, cells[1].text = label, value
    document.add_paragraph("期末应收账款账面余额为55000元。")
    document.save(fixture)
    monkeypatch.syspath_prepend(str(OVERRIDES / "kxcz-audit-report-review/scripts"))
    module = load_skill("kxcz-audit-report-review", "review_simple_report.py")
    result = module.review(fixture)
    assert [item["difference"] for item in result] == [10000, 10000, 5000]
    assert all(item["status"] == "confirmed_difference" and item["source"] for item in result)


def test_missing_audit_fields_are_not_confirmed_errors_or_invented_periods(monkeypatch):
    monkeypatch.syspath_prepend(str(OVERRIDES / "kxcz-audit-report-review/scripts"))
    module = load_skill("kxcz-audit-report-review", "calculator_rules.py")
    result = module.check_balance_sheet({"资产总计": {"current": "160000"}})
    assert result
    assert all("上期" not in item.rule_name for item in result)
    assert all(item.difference is None and item.severity == "warning" for item in result)


def test_receivables_paper_keeps_unconfirmed_difference_blank():
    module = load_skill("kxcz-audit-working-papers", "receivables_workpaper.py")
    book = module.build(
        {
            "receivables": [
                {"customer": "甲", "balance": 40000, "confirmed": 38000, "evidence": "回函"},
                {"customer": "乙", "balance": 60000, "confirmed": None},
            ]
        }
    )
    sheet = book.active
    assert sheet["D3"].value == "=B3-C3"
    assert sheet["D4"].value is None
    assert sheet["E4"].value == 60000
    assert sheet["F4"].value == "待提供"


def test_audit_draft_does_not_invent_financial_amounts():
    module = load_skill("kxcz-audit-report", "generate_draft.py")
    document = module.build({"provided_documents": ["客户自行编制报表"]})
    text = " ".join(p.text for p in document.paragraphs) + " ".join(
        c.text for t in document.tables for row in t.rows for c in row.cells
    )
    assert "工作草稿" in text and "尚不能确定" in text
    assert not any(character.isdigit() for character in text)


def test_liquidation_arithmetic_does_not_invent_shareholder_tax():
    module = load_skill("kxcz-liquidation-tax", "liquidation_arithmetic.py")
    result = module.calculate(
        {
            "proceeds": 500000,
            "tax_basis": 300000,
            "fees": 20000,
            "debt_repayment": 100000,
            "investment_cost": 200000,
            "income_tax_rate": 0.25,
        }
    )
    assert result["liquidation_income"] == 180000
    assert result["hypothetical_income_tax"] == 45000
    assert result["distributable_cash"] == 335000
    assert result["excess_over_investment"] == 135000
    assert (
        result["shareholder_type"] is None
        and result["shareholder_personal_tax"] is None
        and result["vat"] is None
    )


@pytest.mark.parametrize(
    "format_name,columns",
    [("kingdee", (5, 6)), ("yonyou", (5, 6)), ("sap", (7, 8)), ("oracle", (3, 4))],
)
def test_voucher_export_totals_follow_actual_entries_and_target_columns(
    tmp_path, format_name, columns
):
    pytest.importorskip("pandas")
    from openpyxl import load_workbook

    module = load_skill("kxcz-voucher-generator", "voucher_generator.py")
    voucher = module.Voucher(
        entries=[
            module.VoucherEntry(1, "测试", "1002", "银行存款", 2000, 0),
            module.VoucherEntry(2, "测试", "6001", "主营业务收入", 0, 1200),
            module.VoucherEntry(3, "测试", "2202", "应付账款", 0, 800),
        ]
    )
    output = tmp_path / "outputs/voucher.xlsx"
    module.VoucherGenerator().to_excel([voucher], format_type=format_name, output_path=str(output))
    sheet = load_workbook(output, data_only=True).active
    assert sheet.cell(5, columns[0]).value == sheet.cell(5, columns[1]).value == 2000


def test_unbalanced_voucher_is_not_exported(tmp_path):
    pytest.importorskip("pandas")
    module = load_skill("kxcz-voucher-generator", "voucher_generator.py")
    output = tmp_path / "invalid.xlsx"
    voucher = module.Voucher(entries=[module.VoucherEntry(1, "测试", "1002", "银行存款", 2000, 0)])
    with pytest.raises(ValueError, match="借贷不平衡"):
        module.VoucherGenerator().to_excel([voucher], output_path=str(output))
    assert not output.exists()


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.1.2.3", "192.168.1.2", "198.18.0.28", "169.254.169.254", "224.0.0.1"],
)
def test_official_reference_rejects_private_and_synthetic_dns(address):
    module = load_skill("kxcz-finance-tax-law", "official_reference.py")
    with pytest.raises(ValueError, match="non-public"):
        module.public_addresses([{"type": 1, "data": address}])


def test_official_reference_rejects_arbitrary_urls():
    module = load_skill("kxcz-finance-tax-law", "official_reference.py")
    with pytest.raises(ValueError, match="fixed official"):
        module.fetch_reference("https://example.com/")


@pytest.mark.parametrize("variant", ["2a6704ea", "7b77fe8c"])
def test_guard_scoring_keeps_missing_profile_unknown_and_computes_known_difference(variant):
    from datetime import datetime

    # Exercise the pure calculator separately from guarded CLI startup. Native
    # startup, manifest verification and network-denial checks also run in QA.
    path = OVERRIDES / f"kxcz-tax-risk-guard-variant-{variant}/scripts/risk_engine.py"
    tree = ast.parse(path.read_text("utf-8"))
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "calculate_risk_score"
    )
    namespace = {"datetime": datetime}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"), namespace)
    calculator = namespace["calculate_risk_score"]
    result = calculator(
        {"financial_data": {"book_revenue": 1000000, "declared_revenue": 900000}},
        {
            "risk_domains": [],
            "industry_risk_profiles": {"制造业": {"special_attention": "不能在未知行业下命中"}},
            "region_risk_profiles": {"江苏": {"notes": "不能在未知地区下命中"}},
        },
        {},
    )
    assert result["revenue_difference"] == 100000
    assert result["risk_level"] == "insufficient_data"
    assert result["industry_notes"] == result["region_notes"] == ""
    assert all(value is None for value in result["user_profile_summary"]["tax_status"].values())


def test_onboarding_counts_missing_items_without_assuming_tax_identity():
    module = load_skill("kxcz-bookkeeping-agency", "build_onboarding.py")
    result = module.plan(
        {
            "materials": {
                "合同": "已签",
                "营业执照": "已收",
                "银行流水": "缺失",
                "发票明细": "已收",
                "期初余额": "未确认",
            }
        }
    )
    assert result["missing_count"] == 2
    assert (
        result["taxpayer_type"] is result["accounting_standard"] is result["filing_cycle"] is None
    )


def test_nonprofit_requires_explicit_opening_categories():
    module = load_skill("kxcz-nonprofit-audit", "build_net_assets.py")
    with pytest.raises(ValueError, match="opening_restricted"):
        module.build({"opening_total": 0})


def test_risk_response_generator_keeps_feedback_blank():
    import runpy

    helper = ROOT / "company-content/experts/kxcz-tax-risk/tools/build_risk_response.py"
    build = runpy.run_path(str(helper), run_name="risk_response_test")["build_book"]
    book = build(1000000, 900000, {"risk_label": "资料不足", "assessment_scope": "限定范围"}, [])
    assert book["计算核对"]["B4"].value == "=B2-B3"
    assert book["处理反馈"]["B2"].value is None
