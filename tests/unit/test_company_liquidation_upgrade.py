"""Business regression cases for the imported liquidation calculator."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "company-content/skill-overrides/kxcz-liquidation-tax/scripts/qingsuan_calculator.py"
)


@pytest.fixture
def calculator():
    spec = importlib.util.spec_from_file_location("liquidation_upgrade", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def company():
    return {
        "主体信息": {
            "企业名称": "虚构验收",
            "主体类型": "有限责任公司",
            "清算基准日": "2026-11-06",
        },
        "资产明细": [
            {
                "资产类别": "测试资产",
                "计税基础": "0",
                "可变现价值": "100000",
                "增值税处理": "不征税",
                "印花税税目": "不缴",
            }
        ],
        "负债明细": [],
        "费用与税金": {
            "清算所得税率": "0.25",
            "职工支出扣除路径": "B",
            "自然人计税口径": 1,
            "城建税率": "0.07",
            "教育费附加率": "0.03",
            "地方教育附加率": "0.02",
            "留抵扣除口径": "不得扣除",
        },
        "股东明细": [],
    }


def test_simplified_vat_is_not_offset_by_general_input_credit(calculator, company):
    company["资产明细"][0].update({"可变现价值": "100", "增值税处理": "简易计税", "征收率": "0.03"})
    company["费用与税金"]["留抵税额"] = "100"
    result = calculator.run(company, verbose=False)
    assert result["应纳增值税"] == Decimal("3.00")
    assert result["留抵未抵用"] == Decimal("100.00")


def test_mixed_vat_offsets_only_general_part(calculator, company):
    company["资产明细"] = [
        {
            "资产类别": "测试资产",
            "计税基础": 0,
            "可变现价值": 100,
            "增值税处理": "简易计税",
            "征收率": "0.03",
        },
        {
            "资产类别": "测试资产",
            "计税基础": 0,
            "可变现价值": 100,
            "增值税处理": "一般计税",
            "增值税税率": "0.13",
        },
    ]
    company["费用与税金"]["留抵税额"] = "10"
    result = calculator.run(company, verbose=False)
    assert result["应纳增值税"] == 6
    company["费用与税金"]["留抵税额"] = "20"
    result = calculator.run(company, verbose=False)
    assert result["应纳增值税"] == 3
    assert result["留抵未抵用"] == 7


def test_total_and_markdown_include_shareholder_deed_tax(calculator, company, tmp_path):
    company["股东明细"] = [
        {
            "股东姓名": "虚构股东",
            "股东类型": "自然人",
            "持股比例": "1",
            "投资成本": 0,
            "分得不动产": True,
            "不动产评估价": 10000,
            "契税率": "0.03",
        }
    ]
    result = calculator.run(company, verbose=False)
    assert result["股东"][0]["股东契税"] == 300
    assert result["合计税费"] == 40300
    report = tmp_path / "report.md"
    calculator._write_md(result, report)
    assert "股东契税" in report.read_text("utf-8")
    assert "300.00" in report.read_text("utf-8")


@pytest.mark.parametrize("subject", ["个人独资企业", "合伙企业", "个体工商户", ""])
def test_unsupported_subject_cannot_enter_corporate_calculation(calculator, company, subject):
    company["主体信息"]["主体类型"] = subject
    with pytest.raises(ValueError, match="主体类型"):
        calculator.run(company, verbose=False)


@pytest.mark.parametrize("field", ["职工支出扣除路径", "自然人计税口径", "股东类型"])
def test_material_elections_and_shareholder_identity_are_required(calculator, company, field):
    company["费用与税金"]["职工工资社保法定补偿金"] = 10000
    company["股东明细"] = [
        {"股东姓名": "虚构股东", "股东类型": "自然人", "持股比例": "1", "投资成本": 0}
    ]
    target = company["股东明细"][0] if field == "股东类型" else company["费用与税金"]
    del target[field]
    with pytest.raises(ValueError, match=field):
        calculator.run(company, verbose=False)


def test_future_loss_is_rejected(calculator, company):
    company["费用与税金"]["以前年度亏损"] = [{"年度": 2027, "亏损额": 100000}]
    with pytest.raises(ValueError, match="年度"):
        calculator.run(company, verbose=False)


def test_valid_and_expired_losses_remain_separate(calculator, company):
    company["费用与税金"]["以前年度亏损"] = [
        {"年度": 2021, "亏损额": 20000},
        {"年度": 2020, "亏损额": 30000},
    ]
    result = calculator.run(company, verbose=False)
    assert result["可弥补亏损"] == 20000
    assert result["超期亏损"] == 30000
    assert result["清算所得税"] == 20000


@pytest.mark.parametrize("date", ["", "2026", "2026-02-30"])
def test_invalid_date_cannot_enable_all_losses(calculator, company, date):
    company["主体信息"]["清算基准日"] = date
    with pytest.raises(ValueError, match="清算基准日"):
        calculator.run(company, verbose=False)


def test_unknown_credit_election_is_not_treated_as_zero_adjustment(calculator, company):
    company["费用与税金"].update({"留抵税额": 100, "留抵扣除口径": "待确认"})
    with pytest.raises(ValueError, match="留抵扣除口径"):
        calculator.run(company, verbose=False)


def test_shareholder_ratios_are_checked_without_money_rounding(calculator, company):
    company["资产明细"][0]["可变现价值"] = 0
    company["股东明细"] = [{"股东类型": "自然人", "持股比例": "0.999", "投资成本": 0}]
    with pytest.raises(ValueError, match="持股比例"):
        calculator.run(company, verbose=False)


def test_shareholder_cent_allocation_balances(calculator, company):
    company["资产明细"][0]["可变现价值"] = "1.01"
    company["股东明细"] = [
        {"股东姓名": str(i), "股东类型": "自然人", "持股比例": ratio, "投资成本": 0}
        for i, ratio in enumerate(["0.3333", "0.3333", "0.3334"])
    ]
    result = calculator.run(company, verbose=False)
    assert sum(x["分得剩余财产"] for x in result["股东"]) == result["剩余财产"]


def test_incomplete_cli_input_produces_no_calculation_files(company, tmp_path):
    del company["主体信息"]["主体类型"]
    data, report, result = (tmp_path / name for name in ("input.json", "result.md", "result.json"))
    data.write_text(json.dumps(company, ensure_ascii=False), encoding="utf-8")
    process = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--input",
            str(data),
            "--md",
            str(report),
            "--json",
            str(result),
        ],
        capture_output=True,
        check=False,
    )
    assert process.returncode != 0
    assert not report.exists() and not result.exists()


def test_upstream_example_and_self_test_continue_to_run(calculator):
    assert calculator.self_test()


def test_application_alone_is_not_confirmed_refund_cash(calculator, company):
    company["费用与税金"].update({"留抵税额": 100, "留抵处理": "申请退税"})
    with pytest.raises(ValueError, match="已核准留抵退税额"):
        calculator.run(company, verbose=False)
    company["费用与税金"]["已核准留抵退税额"] = 40
    result = calculator.run(company, verbose=False)
    assert result["留抵退税收入"] == 40
    assert result["留抵未抵用"] == 60


def test_land_vat_does_not_deduct_unpaid_stamp_tax(calculator, company):
    company["资产明细"][0].update(
        {
            "资产类别": "不动产",
            "可变现价值": 10000,
            "土增税扣除方法": "核定征收",
            "核定扣除金额": 5000,
        }
    )
    result = calculator.run(company, verbose=False)
    assert result["印花税"] == 0
    assert result["土地增值税"] == 1750


@pytest.mark.parametrize("invalid", ["NaN", "Infinity", True, -1])
def test_invalid_numbers_are_not_calculated(calculator, company, invalid):
    company["资产明细"][0]["可变现价值"] = invalid
    with pytest.raises(ValueError, match="可变现价值"):
        calculator.run(company, verbose=False)
