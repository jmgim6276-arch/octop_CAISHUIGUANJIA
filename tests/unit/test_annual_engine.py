"""Fixed-contribution acceptance cases from 税参谋 8ef6731e and app boundaries."""

from decimal import Decimal

import pytest

from octop.infra.annual_engine import calculate_annual


@pytest.mark.parametrize(
    "gross,monthly,bonus,tax",
    [
        # tests/smart-tax/oracle.json, allocation, 60000 deductions / 12 months.
        (60_000, 5_000, 0, 0),
        (60_500, 5_000, 500, 15),
        (120_000, 7_000, 36_000, 1_800),
        (144_001, 9_050, 35_401, 3_402.03),
        (600_000, 38_000, 144_000, 81_270),
        (1_000_000, 58_350, 299_800, 197_690),
    ],
)
def test_original_allocations(gross, monthly, bonus, tax):
    result = calculate_annual(gross=gross, months=12, social=0, fund=0, special=0)
    assert (result["monthly_salary"], result["bonus"], result["tax"]) == (monthly, bonus, tax)
    assert result["annual_salary"] + result["bonus"] == gross
    assert result["net"] == pytest.approx(gross - tax)
    assert result["method"] == ("merged" if gross <= 60_500 else "separate")


def test_annual_plan_distinguishes_cash_contributions_from_allowances():
    result = calculate_annual(gross=300_000, months=12, social=1000, fund=500, special=2000)
    assert result["contributions"] == 18_000
    assert result["deductions"] == 102_000
    assert result["annual_salary"] == 264_000
    assert result["bonus"] == 36_000
    assert result["merged_tax"] == 22_680
    assert result["separate_tax"] == 16_560
    assert result["savings"] == 6_120
    assert result["net"] == 265_440
    assert result["tax_rate"] == 5.52
    assert "partial_year" not in result["notes"]
    assert "bonus_eligibility" in result["notes"]


def test_partial_year_follows_pay_months_and_flags_the_simulation():
    result = calculate_annual(gross=600_000, months=3, social=12_000, fund=3000, special=0)
    assert "partial_year" in result["notes"]
    assert result["deductions"] == 60_000
    assert result["monthly_salary"] == 152_000
    assert result["tax"] == 81_270
    assert result["net"] == 473_730


def test_below_deductions_does_not_inflate_salary_to_the_next_search_step():
    result = calculate_annual(gross=10_000, months=6, social=1000, fund=500, special=2000)
    assert result["monthly_salary"] == 1666.67
    assert result["annual_salary"] == 10_000
    assert result["bonus"] == result["tax"] == 0
    assert result["net"] == 1000
    assert "salary_average" in result["notes"]


def test_decimal_cents_survive_initial_step_above_gross():
    result = calculate_annual(gross=Decimal("60017.30"), months=12, social=1, fund=0.4, special=0)
    assert result["annual_salary"] == 60_016.80
    assert result["bonus"] == 0.50
    assert result["tax"] == 0.02
    assert result["net"] == 60_000.48


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("gross", 0, "invalid_gross"),
        ("gross", 5_000_000.01, "invalid_gross"),
        ("gross", float("nan"), "invalid_amount"),
        ("gross", Decimal("Infinity"), "invalid_amount"),
        ("gross", 1000, "insufficient_income"),
        ("months", 0, "invalid_months"),
        ("months", 13, "invalid_months"),
        ("months", True, "invalid_months"),
        ("months", 1.5, "invalid_months"),
        ("social", -1, "invalid_amount"),
        ("fund", 0.001, "invalid_amount"),
        ("special", True, "invalid_amount"),
        ("special", "0", "invalid_amount"),
    ],
)
def test_invalid_input_rejected_before_search(field, value, reason):
    inputs = {"gross": 300_000, "months": 12, "social": 1000, "fund": 500, "special": 2000}
    inputs[field] = value
    with pytest.raises(ValueError, match=reason):
        calculate_annual(**inputs)
