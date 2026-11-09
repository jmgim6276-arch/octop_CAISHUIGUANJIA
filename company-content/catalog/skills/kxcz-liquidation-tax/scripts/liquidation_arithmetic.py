"""Limited-scope liquidation arithmetic; no inferred asset or shareholder tax profile."""

import argparse
import json
from decimal import Decimal
from pathlib import Path


def calculate(data):
    names = ("proceeds", "tax_basis", "fees", "debt_repayment", "investment_cost", "income_tax_rate")
    values = {name: Decimal(str(data[name])) for name in names}
    if any(not n.is_finite() or n < 0 for n in values.values()) or values["income_tax_rate"] > 1:
        raise ValueError("金额需为非负有限数，税率范围0至1")
    income = values["proceeds"] - values["tax_basis"] - values["fees"]
    income_tax = max(Decimal(0), income) * values["income_tax_rate"]
    cash = values["proceeds"] - values["fees"] - values["debt_repayment"] - income_tax
    return {
        "scope": "仅按指定所得税率及无其他收支税费的假设测算；不是完整税种结论",
        "liquidation_income": float(income), "hypothetical_income_tax": float(income_tax),
        "distributable_cash": float(cash), "excess_over_investment": float(cash - values["investment_cost"]),
        "vat": None, "shareholder_type": None, "shareholder_personal_tax": None,
        "missing": ["资产类别及各税种适用条件", "股东身份与持股比例", "实际清算期间及地区"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = calculate(json.loads(Path(args.input).read_text("utf-8")))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
