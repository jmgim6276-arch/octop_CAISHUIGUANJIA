from __future__ import annotations

import pytest

from octop.infra.agents.invoice_reconciliation import reconcile_ledger


def test_totals_preserve_credit_notes_differences_and_source_lines() -> None:
    csv = (
        "源行号,期间,金额,税额,价税合计\n"
        "14,2026-01,100.00,13.00,113.00\n"
        "19,2026-01,-10.00,-1.30,-11.30\n"
        "25,2026-02,1.00,0.13,1.14\n"
    )
    report = reconcile_ledger("ledger.csv", csv.encode("utf-8-sig"))
    assert "| 2026-01 | 2 | 90.00 | 11.70 | 101.70 |" in report
    assert "| 2026-02 | 1 | 1.00 | 0.13 | 1.14 |" in report
    assert "| 25 | 2026-02 | 1.13 | 1.14 | 0.01 |" in report


@pytest.mark.parametrize(
    "text",
    [
        "期间,金额,税额,价税合计\n2026-01,12,,13",
        "期间,金额,税额,价税合计\n2026-01,=1+1,0,2",
        "期间,金额,金额,税额,价税合计\n2026-01,12,13,0,13",
        "期间,金额,税额,价税合计,币种\n2026-01,12,1,13,CNY\n2026-01,12,1,13,USD",
    ],
)
def test_unestablished_scope_returns_to_expert(text: str) -> None:
    with pytest.raises(ValueError):
        reconcile_ledger("ledger.csv", text.encode())


def test_accepts_plain_single_sheet_xlsx() -> None:
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["开票日期", "金额", "税额", "价税合计"])
    sheet.append(["2026-05-08", 100, 13, 113])
    data = BytesIO()
    book.save(data)
    assert "| 2026-05 | 1 | 100.00 | 13.00 | 113.00 |" in reconcile_ledger(
        "invoice.xlsx", data.getvalue()
    )
