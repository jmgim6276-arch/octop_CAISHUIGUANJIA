"""Reconcile independent ledger/bank balances with evidence-backed timing differences."""

import argparse
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

KINDS = {
    "银行已收企业未收": ("ledger", 1),
    "银行已付企业未付": ("ledger", -1),
    "企业已收银行未收": ("bank", 1),
    "企业已付银行未付": ("bank", -1),
}
TEMPLATE = Path(__file__).resolve().parents[1] / "templates/银行余额调节表模板_v2.xlsx"


def money(value):
    if value is None or isinstance(value, bool):
        raise ValueError("金额待提供")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("金额必须为有限数值")
    return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def reconcile(data):
    if not data.get("ledger") or not data.get("bank"):
        raise ValueError("须同时提供企业日记账与银行对账单，内部序时账不能代替银行对账单")
    ledger, bank = data["ledger"], data["bank"]
    for field in ("account", "currency", "period"):
        if not ledger.get(field) or ledger.get(field) != bank.get(field):
            raise ValueError(f"两方{field}必须提供且一致")
    if not ledger.get("source") or not bank.get("source") or ledger["source"] == bank["source"]:
        raise ValueError("两方须分别列明日记账与银行对账单来源")
    balances = {"ledger": money(ledger["closing_balance"]), "bank": money(bank["closing_balance"])}
    totals = dict.fromkeys(KINDS, Decimal("0.00"))
    adjustments = data.get("adjustments", [])
    for row in adjustments:
        if row.get("kind") not in KINDS or not row.get("evidence"):
            raise ValueError("调节项须有明确类别与证据")
        amount = money(row["amount"])
        if amount <= 0:
            raise ValueError("调节项金额须为正数，由类别确定加减方向")
        totals[row["kind"]] += amount
    for kind, (side, direction) in KINDS.items():
        balances[side] += totals[kind] * direction
    difference = balances["ledger"] - balances["bank"]
    return {
        "adjusted_ledger": balances["ledger"],
        "adjusted_bank": balances["bank"],
        "difference": difference,
        "status": "调节相符" if difference == 0 else "仍有差异",
        "totals": totals,
    }


def build(data, output):
    from openpyxl import load_workbook

    result = reconcile(data)
    book = load_workbook(TEMPLATE)
    sheet, detail = book["余额调节表"], book["调节明细"]
    ledger, bank = data["ledger"], data["bank"]
    for cell, value in {
        "B3": data.get("company"),
        "D3": data.get("bank_name"),
        "F3": ledger["currency"],
        "B4": ledger["account"],
        "D4": ledger["period"],
        "F4": data.get("prepared_on"),
        "B7": float(money(ledger["closing_balance"])),
        "E7": float(money(bank["closing_balance"])),
        "C7": ledger["source"],
        "F7": bank["source"],
    }.items():
        sheet[cell] = value
    for i, row in enumerate(data.get("adjustments", []), 2):
        for column, value in enumerate(
            (
                row["kind"],
                float(money(row["amount"])),
                row["evidence"],
                row.get("description", ""),
                row.get("follow_up", ""),
            ),
            1,
        ):
            detail.cell(i, column, value)
    last = max(2, len(data.get("adjustments", [])) + 1)
    for cell, kind in (
        ("B8", "银行已收企业未收"),
        ("B9", "银行已付企业未付"),
        ("E8", "企业已收银行未收"),
        ("E9", "企业已付银行未付"),
    ):
        sheet[cell] = f"=SUMIFS('调节明细'!B2:B{last},'调节明细'!A2:A{last},\"{kind}\")"
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book.save(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(json.loads(args.input.read_text("utf-8-sig")), args.output)
    print(json.dumps(result, ensure_ascii=False, default=str))
