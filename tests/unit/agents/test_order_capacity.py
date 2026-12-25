"""Quote checks must distinguish replacement cost from new hours."""

import pytest

from octop.infra.taxdesk.capacity import capacity_tool


def check(**changes):
    case = {
        "units": 4,
        "price": 860,
        "work_hours": 4,
        "work_rate": 90,
        "review_hours": 1.5,
        "review_rate": 210,
        "other_cost": 65,
        "review_pool": 5,
    }
    return capacity_tool().invoke(case | changes)


def test_known_caps_and_replacement_rate():
    quoted = check()
    assert quoted["每单已知成本"] == "740.00"
    assert quoted["每单已知余量"] == "120.00"
    assert quoted["整批理论余量"] == "480.00"
    assert quoted["含已完成的单数上限"] == 3
    assert quoted["经办工时总量已核"] is False
    assert "替补后整批理论余量" not in quoted
    assert check(replacement_rate=210)["替补后整批理论余量"] == "480.00"
    assert check(replacement_rate=260)["替补后整批理论余量"] == "430.00"


def test_price_change_does_not_create_capacity():
    result = check(price="960.75", work_pool=9, completed=1)
    assert result["还能接的单数上限"] == 1
    assert result["含已完成的单数上限"] == 2
    assert result["整批理论余量"] == "883.00"
    assert check(price=2_000, review_pool=0)["还能接的单数上限"] == 0


def test_reforecast_deducts_completed_work_once():
    result = check(work_hours=5, review_hours=2, completed=1)
    assert result["每单已知余量"] == "-75.00"
    assert result["剩余复核小时"] == "3"
    assert result["全部做完还缺复核小时"] == "3"
    assert result["还能接的单数上限"] == 1
    assert result["含已完成的单数上限"] == 2
    assert check(review_pool=6, completed=4)["还能接的单数上限"] == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"completed": 5},
        {"review_hours": 0},
        {"work_hours": -1},
        {"price": "NaN"},
        {"units": 1.5},
        {"work_pool": 1, "completed": 1},
        {"review_pool": 1, "completed": 1},
    ],
)
def test_rejects_invalid_inputs(changes):
    result = check(**changes)
    assert "error" in result or isinstance(result, str)
