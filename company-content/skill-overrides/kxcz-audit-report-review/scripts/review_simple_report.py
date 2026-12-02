"""Deterministic checks for explicitly scoped single-period Word statements.

Uses the skill's original Word extraction and calculator. Unsupported layouts
produce missing-scope warnings, never inferred additional periods or values.
"""

import argparse
import json
import re
from pathlib import Path

from docx import Document
from calculator import parse_number
from parse_report import _process_docx_text


def review(path):
    _process_docx_text(Path(path), Path(path).name)
    document = Document(path)
    text = "\n".join(p.text for p in document.paragraphs)
    results = []
    statement_receivable = None
    for index, table in enumerate(document.tables, 1):
        values = {}
        positions = {}
        for number, row in enumerate(table.rows, 1):
            if len(row.cells) != 2:
                continue
            label, value = [cell.text.strip() for cell in row.cells]
            try:
                values[label] = parse_number(value)
                positions[label] = f"表{index}第{number}行"
            except ValueError:
                continue
        def check(name, expected, actual, source):
            difference = actual - expected
            results.append({"check": name, "expected": expected, "actual": actual, "difference": difference,
                            "status": "confirmed_difference" if abs(difference) > .01 else "passed", "source": source})
        if "应收账款" in values:
            statement_receivable = (values["应收账款"], positions["应收账款"])
        if all(k in values for k in ("货币资金", "应收账款", "列示资产合计")) and "外无其他资产" in text:
            check("资产明细加总", values["货币资金"] + values["应收账款"], values["列示资产合计"], positions["列示资产合计"])
        if all(k in values for k in ("营业收入", "营业成本", "期间费用", "列示利润")) and "利润仅按收入减成本减期间费用计算" in text and "无税费及其他损益" in text:
            check("限定口径利润加总", values["营业收入"] - values["营业成本"] - values["期间费用"], values["列示利润"], positions["列示利润"])
    note = re.search(r"期末应收账款账面余额为\s*([\d,.]+)\s*元", text)
    if note and statement_receivable:
        expected, source = statement_receivable
        actual = parse_number(note.group(1))
        results.append({"check": "应收账款表注勾稽", "expected": expected, "actual": actual, "difference": actual - expected,
                        "status": "confirmed_difference" if abs(actual - expected) > .01 else "passed", "source": source + " / 附注应收账款段落"})
    if not results:
        results.append({"status": "insufficient_scope", "difference": None, "source": str(path), "check": "未识别完整限定口径，转原通用流程及人工核对"})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(review(args.input), ensure_ascii=False, indent=2), encoding="utf-8")
    print(output.as_posix())
