"""Classify extracted invoice metadata and detect duplicates before changing registers."""

import argparse
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


def tax_id(value):
    return str(value or "").strip().upper()


def identity(invoice):
    number = str(invoice.get("number") or "").strip()
    seller = tax_id(invoice.get("seller_tax_id"))
    return (str(invoice.get("code") or "").strip(), number, seller) if number and seller else None


def classification(company_tax_id, invoice):
    company = tax_id(company_tax_id)
    buyer, seller = tax_id(invoice.get("buyer_tax_id")), tax_id(invoice.get("seller_tax_id"))
    if not company or not buyer or not seller or buyer == seller:
        return "待核对"
    if buyer == company:
        return "进项"
    if seller == company:
        return "销项"
    return "无关票"


def signature(invoice):
    """Only compare complete, finite invoice facts; unreadable fields stay pending."""
    try:
        issued = date.fromisoformat(str(invoice.get("date", "")))
        total = Decimal(str(invoice.get("total")))
        if not total.is_finite():
            return None
    except (ValueError, InvalidOperation):
        return None
    buyer = tax_id(invoice.get("buyer_tax_id"))
    if not buyer:
        return None
    return buyer, issued, total


def check(data):
    company = tax_id(data.get("company_tax_id"))
    history = {}
    for row in data.get("registered", []):
        key = identity(row)
        if key:
            history.setdefault(key, []).append(row)
    seen, results = {}, []
    for row in data.get("invoices", []):
        key = identity(row)
        kind = classification(company, row)
        facts = signature(row)
        status = (
            "待核对" if key is None or facts is None or kind in ("待核对", "无关票") else "可归档"
        )
        if key and key in history:
            status = (
                "已登记"
                if facts is not None and all(signature(old) == facts for old in history[key])
                else "登记冲突"
            )
        elif key and key in seen:
            first = results[seen[key]]
            if facts is not None and signature(first["invoice"]) == facts:
                status = "本批重复"
            else:
                status = "登记冲突"
                first["status"] = "登记冲突"
        if key:
            seen.setdefault(key, len(results))
        results.append({"invoice": row, "classification": kind, "status": status})
    return {
        "company_tax_id": company or None,
        "items": results,
        "ready_count": sum(x["status"] == "可归档" for x in results),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = check(json.loads(args.input.read_text("utf-8-sig")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"ready_count": result["ready_count"], "output": str(args.output)}, ensure_ascii=False
        )
    )
