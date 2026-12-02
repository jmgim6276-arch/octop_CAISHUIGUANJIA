"""Generate an evidence-limited audit working draft, with unknown fields left blank."""

import argparse
import json
from pathlib import Path

from docx import Document


def build(data):
    document = Document()
    document.add_heading("审计报告工作草稿 · 待补证据", 0)
    document.add_paragraph("本文件用于工作准备；意见类型尚不能确定。")
    table = document.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for label, value in [("主体", data.get("company")), ("期间", data.get("period")), ("意见类型", None), ("事务所", None), ("注册会计师签字", None), ("报告日期", None)]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, str(value) if value else "待确认 / 留空"
    document.add_heading("已提供材料", 1)
    for item in data.get("provided_documents", []):
        document.add_paragraph(str(item), style="List Bullet")
    if not data.get("provided_documents"):
        document.add_paragraph("待提供资料清单及财务报表；未填列企业金额。")
    document.add_heading("待执行程序及证据缺口", 1)
    for item in ("核对财务报表、附注及适用会计制度", "按风险评估设计函证、盘点和替代程序", "取得充分适当证据后评价错报及意见类型", "由有权人员实际复核后完成签字和出具流程"):
        document.add_paragraph(item, style="List Bullet")
    return document


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    build(json.loads(Path(args.input).read_text("utf-8"))).save(output)
    print(json.dumps({"file": output.as_posix(), "status": "draft", "opinion": None}, ensure_ascii=False))
