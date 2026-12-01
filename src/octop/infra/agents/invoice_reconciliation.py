"""Reconcile an uploaded single-currency invoice ledger using exact decimal arithmetic."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Any
from zipfile import BadZipFile, ZipFile

from langchain_core.tools import StructuredTool
from langgraph.config import get_config
from octop_harness.backends.workspace import BackendWorkspace
from openpyxl import load_workbook

from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy

MAX_ROWS = 20000
MAX_SIZE = 8 * 1024 * 1024


def _rows(name: str, data: bytes) -> list[tuple[Any, ...]]:
    if len(data) > MAX_SIZE:
        raise ValueError("请按同一口径拆分台账")
    rows: list[tuple[Any, ...]] = []
    if name.lower().endswith(".csv"):
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
        for row in reader:
            if len(rows) > MAX_ROWS or len(row) > 100:
                raise ValueError("表格超出逐行核对范围")
            rows.append(tuple(row))
    elif name.lower().endswith(".xlsx"):
        with ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 32 * 1024 * 1024:
                raise ValueError("工作簿解压后过大")
        workbook = load_workbook(
            io.BytesIO(data), read_only=True, data_only=False, keep_links=False
        )
        try:
            if len(workbook.worksheets) != 1:
                raise ValueError("请先确定需核对的工作表")
            sheet = workbook.worksheets[0]
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > 100:
                raise ValueError("表格超出逐行核对范围")
            for values in sheet.values:
                if len(rows) > MAX_ROWS or len(values) > 100:
                    raise ValueError("表格超出逐行核对范围")
                rows.append(tuple(values))
        finally:
            workbook.close()
    else:
        raise ValueError("仅支持 CSV 与 XLSX 台账")
    return rows


def _amount(value: Any) -> Decimal:
    text = str(value).strip()
    if not re.fullmatch(r"[+-]?(?:\d{1,15}|\d{1,3}(?:,\d{3}){1,4})(?:\.\d{1,2})?", text):
        raise ValueError("金额缺失、含公式或精度超出分位")
    return Decimal(text.replace(",", ""))


def _period(value: Any) -> str:
    if isinstance(value, date):
        return value.strftime("%Y-%m")
    text = str(value).strip()
    if re.fullmatch(r"P[1-9]\d*", text):
        return text
    if re.fullmatch(r"\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?", text):
        parts = [int(x) for x in re.split("[-/]", text)]
        return date(parts[0], parts[1], parts[2] if len(parts) == 3 else 1).strftime("%Y-%m")
    raise ValueError("需确认台账期间或开票日期")


def reconcile_ledger(name: str, data: bytes) -> str:
    rows = _rows(name, data)
    if len(rows) < 2:
        raise ValueError("缺少表头或明细")
    headings = [str(v or "").strip() for v in rows[0]]

    def column(*aliases: str, required: bool = True) -> int | None:
        matched = [i for i, value in enumerate(headings) if value in aliases]
        if len(matched) == 1:
            return matched[0]
        if matched or required:
            raise ValueError("需确认列名：" + "/".join(aliases))
        return None

    period_col = column("期间", "匿名期间", "开票日期", "所属期间")
    amounts = [column("金额", "不含税金额"), column("税额"), column("价税合计", "含税金额")]
    line_col = column("源行号", "原始行号", required=False)
    currency_col = column("币种", "货币", "币别", "货币代码", required=False)
    assert period_col is not None
    totals: dict[str, list[Decimal]] = {}
    counts: dict[str, int] = {}
    differences: list[str] = []
    lines: list[int] = []
    currencies: set[str] = set()
    for index, row in enumerate(rows[1:], 2):
        if all(v is None or v == "" for v in row):
            continue
        if len(row) != len(headings):
            raise ValueError("明细列数与表头不一致")
        line = str(row[line_col]).strip() if line_col is not None else str(index)
        if not re.fullmatch(r"[1-9]\d{0,8}", line):
            raise ValueError("源行号不完整")
        lines.append(int(line))
        period = _period(row[period_col])
        if currency_col is not None:
            currency = str(row[currency_col] or "").strip()
            if not currency:
                raise ValueError("币种信息不完整")
            currencies.add(currency)
        net, tax, gross = [_amount(row[c]) for c in amounts if c is not None]
        total = totals.setdefault(period, [Decimal(0)] * 3)
        for col, number in enumerate((net, tax, gross)):
            total[col] += number
        counts[period] = counts.get(period, 0) + 1
        if net + tax != gross:
            differences.append(
                f"| {line} | {period} | {net + tax:.2f} | {gross:.2f} | {gross - net - tax:.2f} |"
            )
    if not lines or len(set(lines)) != len(lines) or len(currencies) > 1:
        raise ValueError("需确认重复行号、空表或多币种口径")
    result = [
        "# 发票台账核对",
        "",
        f"逐行核对 {len(lines)} 条明细；差异 {len(differences)} 行。金额单位沿用原表。",
        "",
        "| 期间 | 行数 | 金额 | 税额 | 价税合计 |",
        "|---|---:|---:|---:|---:|",
    ]
    for period, (net, tax, gross) in sorted(totals.items()):
        result.append(f"| {period} | {counts[period]} | {net:.2f} | {tax:.2f} | {gross:.2f} |")
    result += [
        "",
        "核对依据为上传台账的金额、税额和价税合计列。源行号：" + "、".join(map(str, lines)) + "。",
    ]
    if differences:
        result += [
            "",
            "| 源行号 | 期间 | 金额加税额 | 原表价税合计 | 差额 |",
            "|---:|---|---:|---:|---:|",
            *differences,
        ]
    return "\n".join(result) + "\n"


def build_invoice_tool(workspace: BackendWorkspace, policy: WorkspaceFilePolicy) -> StructuredTool:
    async def reconcile_invoice_ledger(source_path: str, output_path: str) -> str:
        """Reconcile a single uploaded CSV/XLSX invoice ledger, group by period, verify each source row, write and verify the requested Markdown. Pass literal inbound and outputs paths. Success includes artifact and summary. No shell or second read needed."""
        source = PurePosixPath(source_path.replace("\\", "/").removeprefix("/"))
        target = PurePosixPath(output_path.replace("\\", "/").removeprefix("/"))
        if (
            (get_config().get("configurable") or {}).get("conversation_mode", "craft") != "craft"
            or source.parts[:1] != ("inbound",)
            or target.parts[:1] != ("outputs",)
            or target.suffix.lower() != ".md"
            or any(
                s.startswith(".") or ":" in s or s.endswith(" ")
                for s in (*source.parts, *target.parts)
            )
            or not all(
                policy.allowed(op, str(path))
                for op, path in (
                    ("read_file", source),
                    ("write_file", target),
                    ("read_file", target),
                )
            )
        ):
            return json.dumps({"status": "permission_denied"})
        try:
            content = await workspace.adownload_bytes(str(source))
            if content is None:
                raise ValueError("附件无法读取")
            report = await asyncio.to_thread(reconcile_ledger, source.name, content)
            await workspace.awrite_text(str(target), report, force=False)
            if await workspace.aread_text(str(target)) != report:
                raise ValueError("结果文件未通过回读验证")
            return json.dumps(
                {
                    "status": "completed",
                    "artifacts": [str(target)],
                    "summary": report.split("核对依据")[0].strip(),
                    **(
                        {"differences": report.split("| 源行号 |", 1)[1][:3000]}
                        if "| 源行号 |" in report
                        else {}
                    ),
                },
                ensure_ascii=False,
            )
        except (OSError, ValueError, KeyError, BadZipFile, csv.Error) as exc:
            return json.dumps(
                {"status": "needs_review", "reason": str(exc)[:160]}, ensure_ascii=False
            )

    return StructuredTool.from_function(coroutine=reconcile_invoice_ledger)
