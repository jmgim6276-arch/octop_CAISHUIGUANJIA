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
    assert quoted["暂排不下单数"] == 1
    assert quoted["暂排不下的对应报价"] == "860.00"
    assert quoted["按上限排单的报价"] == "2580.00"
    assert quoted["按上限排单的已知成本"] == "2220.00"
    assert quoted["按上限排单的已知余量"] == "360.00"
    assert quoted["按上限排单所需经办小时"] == "12"
    assert quoted["按上限排单所需复核小时"] == "4.5"
    assert quoted["经办工时总量已核"] is False
    assert "全部做完还缺经办小时" not in quoted
    assert "替补后整批理论余量" not in quoted
    assert check(replacement_rate=210)["替补后整批理论余量"] == "480.00"
    assert check(replacement_rate=260)["替补后整批理论余量"] == "430.00"


def test_price_change_does_not_create_capacity():
    result = check(price="960.75", work_pool=9, completed=1)
    assert result["还能接的单数上限"] == 1
    assert result["含已完成的单数上限"] == 2
    assert result["整批理论余量"] == "883.00"
    assert result["暂排不下单数"] == 2
    assert result["暂排不下的对应报价"] == "1921.50"
    assert result["按上限排单的已知余量"] == "441.50"
    assert result["剩余经办小时"] == "5"
    assert result["全部做完还缺经办小时"] == "7"
    assert check(price=2_000, review_pool=0)["还能接的单数上限"] == 0


def test_reforecast_deducts_completed_work_once():
    result = check(work_hours=5, review_hours=2, completed=1)
    assert result["总单数"] == 4
    assert result["已完成单数"] == 1
    assert result["剩余待做单数"] == 3
    assert result["整批所需复核小时"] == "8"
    assert result["剩余待做所需复核小时"] == "6"
    assert result["每单已知余量"] == "-75.00"
    assert result["剩余复核小时"] == "3"
    assert result["全部做完还缺复核小时"] == "3"
    assert result["还能接的单数上限"] == 1
    assert result["含已完成的单数上限"] == 2
    assert result["按上限排单的已知余量"] == "-150.00"
    assert result["暂排不下单数"] == 2
    assert result["暂排不下的对应报价"] == "1720.00"
    assert check(review_pool=6, completed=4)["还能接的单数上限"] == 0


def test_completed_and_unstarted_orders_do_not_produce_negative_zero():
    done = check(review_pool=6, completed=4, replacement_rate=110)
    assert done["暂排不下单数"] == 0
    assert done["暂排不下的对应报价"] == "0.00"
    assert done["按缺口替补的价差"] == "0.00"
    assert done["按上限排单的报价"] == done["整批理论收入"]
    none = check(review_pool="-0.0", price=100)
    assert none["剩余复核小时"] == "0"
    assert none["按上限排单的已知余量"] == "0.00"
    assert none["暂排不下的对应报价"] == none["整批理论收入"]


def test_fractional_hours_keep_precision_and_only_the_replacement_premium_changes_cost():
    batch = check(units=7, review_hours="0.1", review_pool="0.6", completed=2, replacement_rate=200)
    assert batch["还能接的单数上限"] == 4
    assert batch["全部做完还缺复核小时"] == "0.1"
    assert batch["按缺口替补的价差"] == "-1.00"
    assert batch["整批理论余量"] == "2898.00"
    assert batch["替补后整批理论余量"] == "2899.00"


def test_totals_are_rounded_once_for_subcent_costs():
    quote = check(work_hours="0.0049", work_rate=1, review_rate=0, other_cost=0, price=0)
    assert quote["每单已知余量"] == "0.00"
    assert quote["整批理论成本"] == "0.02"
    assert quote["按上限排单的已知成本"] == "0.01"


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
