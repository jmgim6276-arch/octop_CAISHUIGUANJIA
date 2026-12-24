"""Local fixed-contribution branch of 税参谋 2.0.0.1208 annual-planning.

Reference 8ef6731ec02398dae3fda15bdb3791197ed91491:
app/historicalsmarttaxpayroll.cpp (AnnualWorker, linked=0),
app/taxcalculators.cpp (GetGZGS, GetNZJGS, GetGZOptgs, GetMingsGZNZJ).
The search uses the source's binary64 order of operations and first-winning
tie rule. Report totals are reconciled in cents, not recomputed by the UI.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ENGINE_VERSION = "annual-planning/8ef6731e/fixed-v1"

# Annual taxable bands and quick deductions. The annual one-off bonus uses
# the same bands but a monthly quick deduction (2023 announcement no. 30).
_BANDS = (
    (36_000, 3, 0),
    (144_000, 10, 2_520),
    (300_000, 20, 16_920),
    (420_000, 25, 31_920),
    (660_000, 30, 52_920),
    (960_000, 35, 85_920),
    (float("inf"), 45, 181_920),
)


def _bracket(income: float, bonus: bool) -> tuple[int, int]:
    for ceiling, rate, deduction in _BANDS:
        if income <= ceiling:
            return rate, deduction // 12 if bonus else deduction
    raise ValueError("invalid_amount")


def _tax(income: float, *, bonus: bool = False) -> float:
    if income <= 0:
        return 0.0
    rate, deduction = _bracket(income, bonus)
    return income * (rate / 100) - deduction


def _report_tax(salary_cents: int, bonus_cents: int = 0) -> int:
    # Keep the optimizer's single rounding point, but avoid binary-float
    # artifacts for exactly half a cent on the selected allocation.
    total = 0
    for amount, bonus in ((salary_cents, False), (bonus_cents, True)):
        if amount > 0:
            rate, deduction = _bracket(amount / 100, bonus)
            total += amount * rate - deduction * 10_000
    return (total + 50) // 100


def _comparison(salary_base: float, bonus: float) -> tuple[float, float, float, float, bool]:
    salary_tax = _tax(salary_base)
    bonus_tax = _tax(bonus, bonus=True)
    merged = _tax(salary_base + bonus)
    separate = salary_tax + bonus_tax
    # The Qt code compares the two "sprintf %.2f" strings before selecting
    # a branch. On a displayed tie it keeps the separate raw total for ranking.
    tie = abs(merged - separate) < 0.01 and f"{merged:.2f}" == f"{separate:.2f}"
    return (
        salary_tax,
        bonus_tax,
        merged,
        separate if tie else min(merged, separate),
        tie or merged < separate,
    )


def _allocate(
    gross: float, deductions: float, months: int
) -> tuple[float, float, float, float, bool]:
    """Return the original optimizer's monthly pay, bonus, tax, salary tax, merged."""
    salary = min(gross, deductions) / months
    if remainder := int(salary) % 50:
        salary = float(int(salary) + 50 - remainder)
    if gross <= deductions:
        return salary, 0.0, 0.0, 0.0, True
    if salary == 0:
        salary = 50.0
    if salary * months > gross:
        _, _, _, tax, merged = _comparison(0.0, gross - deductions)
        salary = deductions / months
        return salary, gross - salary * months, tax, 0.0, merged

    winner = (0.0, 0.0, float("inf"), 0.0, False)
    while salary * months <= gross:
        bonus = gross - salary * months
        salary_tax, _, _, tax, merged = _comparison(salary * months - deductions, bonus)
        if tax < winner[2]:
            winner = salary, bonus, tax, salary_tax, merged
        salary += 50.0
    return winner


def _amount(value: int | float | Decimal) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise ValueError("invalid_amount")
    amount = Decimal(str(value)) if isinstance(value, float) else Decimal(value)
    if not amount.is_finite() or not 0 <= amount <= 1_000_000_000:
        raise ValueError("invalid_amount")
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError("invalid_amount")
    return int(amount * 100)


def _cents(value: float) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def calculate_annual(
    *,
    gross: int | float | Decimal,
    months: int,
    social: int | float | Decimal,
    fund: int | float | Decimal,
    special: int | float | Decimal,
) -> dict[str, Any]:
    """Plan a single gross pay envelope including bonus, in yuan.

    Inputs are per pay month except for gross. Validating the eligibility of a
    one-off bonus and the confirmed contribution amounts belongs to the caller.
    """
    if type(months) is not int or not 1 <= months <= 12:
        raise ValueError("invalid_months")
    income = _amount(gross)
    if not 0 < income <= 500_000_000:
        raise ValueError("invalid_gross")
    social_cents, fund_cents, special_cents = _amount(social), _amount(fund), _amount(special)
    paid = (social_cents + fund_cents) * months
    if paid > income:
        raise ValueError("insufficient_income")
    deducted = paid + (500_000 + special_cents) * months
    # Keep the evaluation order of AnnualWorker for the 50-yuan search.
    base = (
        5_000.0 * months
        + social_cents / 100 * months
        + fund_cents / 100 * months
        + special_cents / 100 * months
    )
    salary, bonus, _, _, merged = _allocate(income / 100, base, months)
    notes = ["fixed_contributions", "bonus_eligibility", "salary_step"]
    if months != 12:
        notes.append("partial_year")
    if income <= deducted:
        # The original rounds even the zero-tax case UP to the next 50,
        # sometimes allocating more than the entire pay envelope. Show its
        # actual average instead. Keep the annual amount authoritative.
        salary, bonus, merged = income / 100 / months, 0.0, True
        notes.append("salary_average")
    bonus_cents = _cents(bonus)
    annual_salary = income - bonus_cents
    merged_tax = _report_tax(income - deducted)
    separate_tax = _report_tax(annual_salary - deducted, bonus_cents)
    if merged_tax != separate_tax:
        merged = merged_tax < separate_tax
    tax = merged_tax if merged else separate_tax
    return {
        "monthly_salary": _cents(salary) / 100,
        "annual_salary": annual_salary / 100,
        "bonus": bonus_cents / 100,
        "tax": tax / 100,
        "net": (income - paid - tax) / 100,
        "tax_rate": _cents(tax * 100 / income) / 100,
        "merged_tax": merged_tax / 100,
        "separate_tax": separate_tax / 100,
        "savings": (merged_tax - tax) / 100,
        "contributions": paid / 100,
        "deductions": deducted / 100,
        "method": "merged" if merged else "separate",
        "notes": notes,
        "engine_version": ENGINE_VERSION,
    }
