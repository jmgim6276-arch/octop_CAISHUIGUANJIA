"""Regression cases for the seven remaining business-acceptance gaps."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "company-content/skill-overrides"
TOOLS = ROOT / "company-content/experts/shared/tools"


def load(path, monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS))
    spec = importlib.util.spec_from_file_location("remaining_" + path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_risk_cli_does_not_rate_unassessed_modules_low_risk(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps({"confirmed_risks": []}), encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(SKILLS / "kxcz-tax-risk-check-variant-0ca9e487/scripts/risk_score.py"),
            "--json",
            str(source),
        ],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "资料不足" in result.stdout
    assert "低风险" not in result.stdout


def test_investment_cli_rejects_bad_input_instead_of_running_sample(tmp_path):
    source = tmp_path / "invalid.json"
    source.write_text("invalid JSON", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SKILLS / "kxcz-cfo/scripts/investment-evaluation.py"), str(source)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode != 0
    assert "使用示例数据" not in result.stdout


def test_investment_uses_native_cash_flows_without_inventing_nopat(monkeypatch):
    api = load(SKILLS / "kxcz-cfo/scripts/investment-evaluation.py", monkeypatch)
    result = api.evaluate_investment({"cash_flows": [-100000, 60000, 60000], "wacc": 0.1})
    metrics = result["metrics"]
    assert metrics["npv"] == pytest.approx(4132.2314049587)
    assert metrics["irr"] == pytest.approx(0.130662386291807)
    assert metrics["payback_years"] == pytest.approx(1.6666666666667)
    assert metrics["roic"] is None and metrics["eva"] is None
    assert api.calculate_irr([-100, 230, -132]) is None
    assert api.calculate_irr([-100, -10]) is None
    assert api.calculate_irr([-100, 1000000]) == pytest.approx(9999)


@pytest.mark.parametrize(
    "data",
    [
        {"cash_flows": [], "wacc": 0.1},
        {"cash_flows": [-100, 110], "wacc": -1},
        {"cash_flows": [-100, float("nan")], "wacc": 0.1},
        {"cash_flows": [True, 100], "wacc": 0.1},
    ],
)
def test_investment_rejects_unsupported_inputs(monkeypatch, data):
    api = load(SKILLS / "kxcz-cfo/scripts/investment-evaluation.py", monkeypatch)
    with pytest.raises(ValueError):
        api.evaluate_investment(data)


def test_quote_and_depreciation_keep_unknown_business_facts(monkeypatch):
    quote = load(SKILLS / "kxcz-tax-consulting/scripts/build_quote.py", monkeypatch)
    value = quote.calculate({"gross_price": 113000, "assumed_rate": 0.13})
    assert value["net_price"] == pytest.approx(100000)
    assert value["illustrative_tax"] == pytest.approx(13000)
    assert value["actual_rate_confirmed"] is False and value["tax_liability_time"] is None
    depreciation = load(
        SKILLS / "kxcz-accounting-standards/scripts/build_depreciation.py", monkeypatch
    )
    value = depreciation.calculate({"cost": 120000, "years": 5, "residual": 0})
    assert value["annual_depreciation"] == 24000 and value["monthly_depreciation"] == 2000
    assert value["payment_account"] is None and value["expense_account"] is None
    with pytest.raises(ValueError):
        depreciation.calculate({"cost": 120000, "years": 0, "residual": 0})


def test_foreign_trade_and_responsibility_keep_taxes_and_attribution_unknown(monkeypatch):
    trade = load(SKILLS / "kxcz-foreign-trade-tax/scripts/build_reconciliation.py", monkeypatch)
    value = trade.calculate(
        {"contract_foreign": 10000, "settlement_rate": 7.2, "bank_fee_cny": 200}
    )
    assert value["goods_cny"] == 72000 and value["cash_outflow_cny"] == 72200
    assert value["import_tax"] is None and value["bank_fee_capitalized"] is None
    responsibility = load(
        SKILLS / "kxcz-soe-responsibility-audit/scripts/build_responsibility.py", monkeypatch
    )
    value = responsibility.calculate(
        {
            "target_revenue": 20000000,
            "actual_revenue": 18000000,
            "opening_debt": 5000000,
            "closing_debt": 8000000,
        }
    )
    assert value["target_completion"] == 0.9 and value["debt_increase"] == 3000000
    assert value["responsibility_confirmed"] is None and value["responsibility_type"] is None


@pytest.mark.parametrize(
    "data", [{}, {"appropriations": [{"fund_type": "用户已给拨款", "book_amount": 1100000}]}]
)
def test_native_appropriation_total_neither_self_references_nor_counts_subtotal_twice(
    monkeypatch, tmp_path, data
):
    scripts = SKILLS / "kxcz-construction-final-accounts-audit/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.delitem(sys.modules, "utils", raising=False)
    api = load(scripts / "templates/section_en_substantive.py", monkeypatch)
    book = Workbook()
    api._gen_g1_appropriation(book, {}, data)
    sheet = book["G1-2拨款到位明细表"]
    total = next(row[0].row for row in sheet if row[0].value == "总计")
    assert sheet[f"F{total}"].value == (f"=F{total - 1}" if data else None)


def test_batch_recalculation_keeps_all_originals_when_any_file_fails(monkeypatch, tmp_path):
    api = load(TOOLS / "recalculate_workbook.py", monkeypatch)
    first, second = tmp_path / "first.xlsx", tmp_path / "second.xlsx"
    book = Workbook()
    book.active["A1"] = 42
    book.save(first)
    book.active["A1"] = "=1+1"
    book.save(second)
    originals = [p.read_bytes() for p in [first, second]]
    engine = tmp_path / "engine"
    engine.touch()
    monkeypatch.setenv("KXCZ_SOFFICE", str(engine))

    def render(command, **kwargs):
        output = Path(command[command.index("--outdir") + 1])
        for path in [first, second]:
            shutil.copyfile(path, output / path.name)
        changed = load_workbook(output / first.name)
        changed.active["A1"] = 99
        changed.save(output / first.name)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(api.subprocess, "run", render)
    with pytest.raises(ValueError, match="cached formula result"):
        api.recalculate_many([first.name, second.name], workspace=tmp_path)
    assert [p.read_bytes() for p in [first, second]] == originals


def test_official_snapshot_tampering_is_rejected(monkeypatch, tmp_path):
    api = load(TOOLS / "business_delivery.py", monkeypatch)
    folder = tmp_path / "references/official"
    folder.mkdir(parents=True)
    (folder / "index.json").write_text(
        json.dumps({"law": {"cache_sha256": "0" * 64}}), encoding="utf-8"
    )
    (folder / "law.json").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="cache changed"):
        api.verified_sources(tmp_path, ["law"])


@pytest.mark.parametrize("variant", ["0ca9e487", "7c257f63"])
def test_risk_cli_is_usable_on_non_chinese_windows_code_pages(tmp_path, variant):
    folder = SKILLS / f"kxcz-tax-risk-check-variant-{variant}" / "scripts"
    if variant == "0ca9e487":
        source = tmp_path / "input.json"
        source.write_text('{"confirmed_risks": []}', encoding="utf-8")
        arguments = [str(folder / "risk_score.py"), "--json", str(source)]
    else:
        arguments = [
            str(folder / "tax_risk_check.py"),
            "--company",
            "虚构验收",
            "--output",
            str(tmp_path / "report.md"),
        ]
    result = subprocess.run(
        [sys.executable, *arguments],
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "资料不足" in result.stdout or "报告已保存" in result.stdout
