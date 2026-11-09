#!/usr/bin/env python3
"""自查报告 docx 填充器——在模板原件上填充生成报告，保留原版式。

子命令:
  outline <模板.docx>
      打印模板结构（非空段落清单 + 表格位置与表头），填充前勘察用。
  fill <模板.docx> <payload.json> -o <输出.docx>
      按 payload 填充并另存为新文件（不改动模板原件）。

payload JSON（三种操作，按 replacements → appends → table_rows 顺序执行）:
{
  "replacements": [ {"find": "XX公司", "replace": "某某贸易有限公司"} ],
      段落与表格单元格内的文本替换（用于填空、勾选标注）。
  "appends": [ {"after": "五、自查发现的问题", "paragraphs": ["1. ..."]} ],
      在文本包含 after 的段落之后依次插入新段落（取首个命中段落）。
  "table_rows": [ {"table": 0, "cells": ["1", "增值税", "..."]} ],
      向第 N 个表格（0 起，顺序同 outline 输出）追加一行并逐格填入。
}

替换/插入计数在执行后汇报；未命中的 find / after 会逐条列出，以便修正 payload 重跑。
"""

import argparse
import json
import sys
from pathlib import Path

from docx.document import Document as _Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph


def _iter_paragraphs(doc: _Document):
    """遍历正文段落 + 表格单元格内段落。"""
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def _replace_in_paragraph(paragraph: Paragraph, find: str, replace: str) -> int:
    """段内替换：合并 run 文本匹配，替换后写回首 run（保留其格式）。返回替换次数。"""
    whole = "".join(run.text for run in paragraph.runs)
    if find not in whole:
        return 0
    new_text = whole.replace(find, replace)
    runs = paragraph.runs
    runs[0].text = new_text
    for run in runs[1:]:
        run.text = ""
    return whole.count(find)


def _insert_paragraphs_after(anchor: Paragraph, texts):
    """在 anchor 段落后依次插入新段落（默认样式）。"""
    parent = anchor._p
    for text in reversed(list(texts)):
        new_p = parent.makeelement(qn("w:p"), {})
        parent.addnext(new_p)
        new_para = Paragraph(new_p, anchor._parent)
        new_para.add_run(text)


def cmd_outline(doc_path: Path) -> int:
    doc = _load(doc_path)
    print(f"== 段落（非空，共 {len(doc.paragraphs)} 段）==")
    for i, p in enumerate(doc.paragraphs):
        text = p.text.strip()
        if text:
            style = p.style.name if p.style is not None else "?"
            shown = text if len(text) <= 60 else text[:57] + "..."
            print(f"  [{i}] ({style}) {shown}")
    print(f"\n== 表格（共 {len(doc.tables)} 个）==")
    for i, t in enumerate(doc.tables):
        header = [c.text.strip()[:12] for c in t.rows[0].cells] if t.rows else []
        print(f"  表格{i} ({len(t.rows)}行×{len(t.columns)}列) 表头={header}")
    return 0


def cmd_fill(doc_path: Path, payload_path: Path, out_path: Path) -> int:
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    doc = _load(doc_path)
    missed = []

    # 1. replacements
    for item in payload.get("replacements", []):
        find, replace = item["find"], item["replace"]
        count = sum(_replace_in_paragraph(p, find, replace) for p in _iter_paragraphs(doc))
        if count == 0:
            missed.append(f"replacements.find 未命中: {find!r}")
        else:
            print(f"  替换 ×{count}: {find[:30]}")

    # 2. appends
    for item in payload.get("appends", []):
        after, paragraphs = item["after"], item["paragraphs"]
        anchor = next((p for p in doc.paragraphs if after in p.text), None)
        if anchor is None:
            missed.append(f"appends.after 未命中: {after!r}")
            continue
        _insert_paragraphs_after(anchor, paragraphs)
        print(f"  插入 {len(paragraphs)} 段 @ {after[:20]}")

    # 3. table_rows
    for item in payload.get("table_rows", []):
        idx, cells = item["table"], item["cells"]
        if idx >= len(doc.tables):
            missed.append(f"table_rows.table 索引越界: {idx}（共 {len(doc.tables)} 个表格）")
            continue
        table = doc.tables[idx]
        try:
            row = table.add_row()
        except Exception as exc:  # 合并单元格等不规则表格不支持 add_row
            missed.append(f"表格{idx} 追加行失败（可能含合并单元格）: {exc}")
            continue
        for j, value in enumerate(cells):
            if j < len(row.cells):
                row.cells[j].text = str(value)
        print(f"  表格{idx} 追加 1 行 ×{len(cells)} 格")

    if missed:
        print("\n⚠️ 未命中项（payload 需修正后重跑，模板未被破坏）:")
        for m in missed:
            print(f"  - {m}")
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    print(f"\n✅ 已生成: {out_path}")
    return 0


def _load(doc_path: Path) -> _Document:
    from docx import Document

    if not doc_path.exists():
        sys.exit(f"❌ 模板不存在: {doc_path}")
    return Document(str(doc_path))


def main() -> int:
    parser = argparse.ArgumentParser(description="自查报告 docx 填充器（详见模块 docstring）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_outline = sub.add_parser("outline", help="打印模板结构（段落 + 表格）")
    p_outline.add_argument("template", type=Path)

    p_fill = sub.add_parser("fill", help="按 payload 填充并另存")
    p_fill.add_argument("template", type=Path)
    p_fill.add_argument("payload", type=Path)
    p_fill.add_argument("-o", "--output", type=Path, required=True, help="输出 docx 路径")

    args = parser.parse_args()
    if args.command == "outline":
        return cmd_outline(args.template)
    return cmd_fill(args.template, args.payload, args.output)


if __name__ == "__main__":
    sys.exit(main())
