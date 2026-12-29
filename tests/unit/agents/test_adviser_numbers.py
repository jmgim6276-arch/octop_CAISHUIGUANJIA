"""A calculation may only reuse intact numeric evidence from the stated turn."""

import pytest

from octop.infra.agents.threads.adviser_case import Case, Plan, Source


def _double(text: str, quote: str, operand: str) -> Case:
    plan = Plan(
        kind="decision",
        objective="复算",
        facts=[Source(turn=1, quote=quote, status="有效")],
        calculations=[("翻倍", operand, "+", operand)],
    )
    return Case.ground(plan, [text], {})


@pytest.mark.parametrize(
    ("text", "quote", "operand"),
    [
        ("余额-120元", "120元", "120"),
        ("余额− 120元", "120", "120"),
        ("合计1200", "合计12", "12"),
        ("合计1,200.05", "200.05", "200.05"),
        ("合计1,200.05", "1,200", "1200"),
        ("合计1,200.05", "1", "1"),
        ("比值0.405", "405", "405"),
        ("比值.405", "405", "405"),
        ("数值3e-5", "-5", "-5"),
    ],
)
def test_quote_must_not_discard_part_of_a_numeric_token(text, quote, operand):
    case = _double(text, quote, operand)
    assert not case.plan.facts
    assert not case.calculations
    assert case.rejected == 2


@pytest.mark.parametrize(
    ("text", "operand"),
    [
        ("1,200", "1"),
        ("1,200", "200"),
        ("1,20", "120"),
        ("1,20", "20"),
        ("1,200.55", "55"),
        ("3e-5", "3"),
        ("4.2.1", "4.2"),
        ("-120", "120"),
    ],
)
def test_a_complete_quote_does_not_authorize_fragments(text, operand):
    case = _double(text, text, operand)
    assert case.plan.facts and not case.calculations and case.rejected == 1


@pytest.mark.parametrize(
    ("text", "quote", "operand", "expected"),
    [
        ("1,200.05元", "1,200.05", "1200.05", "2400.10"),
        ("合计1,200元", "合计1,200元", "1,200", "2400"),
        ("余额− 120元", "− 120元", "-120", "-240"),
        ("甲-120元，乙120元", "120元", "120", "240"),
        ("甲1200，乙12", "12", "12", "24"),
    ],
)
def test_valid_grouped_signed_or_repeated_amounts(text, quote, operand, expected):
    case = _double(text, quote, operand)
    assert case.rejected == 0
    assert case.calculations == (f"#1 翻倍 {operand} + {operand} = {expected}",)
