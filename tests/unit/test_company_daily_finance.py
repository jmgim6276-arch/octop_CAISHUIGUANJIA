"""Synthetic business cases for daily finance tools shipped with company skills."""

from __future__ import annotations

import importlib.util
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[2] / "company-content/finance-skills/skills"


def tool(skill, filename):
    spec = importlib.util.spec_from_file_location(filename, ROOT / skill / "scripts" / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoice(**changes):
    return dict(
        number="000001",
        seller_tax_id="SELLER",
        buyer_tax_id="BUYER",
        date="2026-11-06",
        total="113.00",
        **changes,
    )


def test_customer_folders_are_idempotent_and_preserve_existing_documents(tmp_path):
    folders = tool("kxcz-customer-files", "customer_files.py")
    first = folders.create(tmp_path, "虚构公司")
    document = Path(first["created"][0]) / "existing.txt"
    document.write_text("preserve", encoding="utf-8")
    second = folders.create(tmp_path, "虚构公司")
    assert len(first["created"]) == len(second["reused"]) == 14
    assert second["created"] == []
    assert document.read_text("utf-8") == "preserve"


@pytest.mark.parametrize("company", ["../escape", "C:\\escape", "CON", "a/b", "a.", " a", ""])
def test_customer_folder_names_cannot_escape_root(tmp_path, company):
    with pytest.raises(ValueError):
        tool("kxcz-customer-files", "customer_files.py").create(tmp_path, company)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "company,classification",
    [("BUYER", "进项"), ("SELLER", "销项"), ("OTHER", "无关票"), ("", "待核对")],
)
def test_invoice_classification_uses_current_company_tax_id(company, classification):
    result = tool("kxcz-invoice-archive", "check_invoices.py").check(
        {"company_tax_id": company, "invoices": [invoice()]}
    )
    assert result["items"][0]["classification"] == classification
    assert result["ready_count"] == (1 if classification in ("进项", "销项") else 0)


@pytest.mark.parametrize(
    "field,value",
    [
        ("total", None),
        ("total", "NaN"),
        ("total", "Infinity"),
        ("total", "待确认"),
        ("date", "2026-02-30"),
        ("date", None),
    ],
)
def test_unreadable_invoice_facts_are_not_registered(field, value):
    row = invoice()
    row[field] = value
    result = tool("kxcz-invoice-archive", "check_invoices.py").check(
        {"company_tax_id": "BUYER", "invoices": [row]}
    )
    assert result["ready_count"] == 0


def test_invoice_duplicates_and_conflicts_do_not_double_register():
    checker = tool("kxcz-invoice-archive", "check_invoices.py")
    data = {"company_tax_id": "BUYER", "invoices": [invoice(), invoice()]}
    assert [r["status"] for r in checker.check(data)["items"]] == ["可归档", "本批重复"]
    data["invoices"][1]["total"] = "114"
    result = checker.check(data)
    assert result["ready_count"] == 0
    assert all(r["status"] == "登记冲突" for r in result["items"])
    data = {"company_tax_id": "BUYER", "registered": [invoice()], "invoices": [invoice()]}
    assert checker.check(data)["items"][0]["status"] == "已登记"
    data["invoices"][0]["total"] = "114"
    assert checker.check(data)["items"][0]["status"] == "登记冲突"


@pytest.fixture
def bank_case():
    common = {"account": "0000123", "currency": "CNY", "period": "2026-10"}
    return {
        "company": "虚构公司",
        "ledger": {**common, "closing_balance": "1000.10", "source": "日记账.xlsx"},
        "bank": {**common, "closing_balance": "1080.10", "source": "银行对账单.xlsx"},
        "adjustments": [
            {"kind": "银行已收企业未收", "amount": "100", "evidence": "银行第 1 行"},
            {"kind": "银行已付企业未付", "amount": "20", "evidence": "银行第 2 行"},
            {"kind": "企业已收银行未收", "amount": "30", "evidence": "凭证 3"},
            {"kind": "企业已付银行未付", "amount": "30", "evidence": "凭证 4"},
        ],
    }


def test_bank_reconciliation_four_adjustment_directions(bank_case, tmp_path):
    bank = tool("kxcz-bank-reconciliation", "build_recon_v2.py")
    output = tmp_path / "调节表.xlsx"
    result = bank.build(bank_case, output)
    assert result["adjusted_ledger"] == result["adjusted_bank"] == Decimal("1080.10")
    assert result["difference"] == 0
    assert result["status"] == "调节相符"
    book = load_workbook(output)
    assert book["余额调节表"]["B4"].value == "0000123"
    assert book["余额调节表"]["C7"].value != book["余额调节表"]["F7"].value
    assert "B2:B5" in book["余额调节表"]["B8"].value
    assert "ROUND" in book["余额调节表"]["B12"].value
    assert book["调节明细"]["C5"].value == "凭证 4"
    bank_case["bank"]["closing_balance"] = "1081.10"
    assert bank.reconcile(bank_case)["status"] == "仍有差异"
    assert bank.reconcile(bank_case)["difference"] == Decimal("-1.00")


@pytest.mark.parametrize(
    "problem",
    [
        "missing_bank",
        "same_source",
        "different_account",
        "missing_evidence",
        "negative_adjustment",
        "nonfinite",
    ],
)
def test_bank_reconciliation_blocks_unsubstantiated_balances(bank_case, problem, tmp_path):
    data = deepcopy(bank_case)
    if problem == "missing_bank":
        del data["bank"]
    elif problem == "same_source":
        data["bank"]["source"] = data["ledger"]["source"]
    elif problem == "different_account":
        data["bank"]["account"] = "other"
    elif problem == "missing_evidence":
        data["adjustments"][0]["evidence"] = ""
    elif problem == "negative_adjustment":
        data["adjustments"][0]["amount"] = "-1"
    else:
        data["bank"]["closing_balance"] = "NaN"
    output = tmp_path / "must-not-exist.xlsx"
    with pytest.raises(ValueError):
        tool("kxcz-bank-reconciliation", "build_recon_v2.py").build(data, output)
    assert not output.exists()
