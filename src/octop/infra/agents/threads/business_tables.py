"""Recompute supported business comparisons, never mark an unknown layout verified."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path


class TableMismatch(ValueError):
    """A generated result contradicts its figures or omits a required comparison."""


def _number(value: str) -> Decimal | None:
    # Reject units, exponents, unexpected grouping and prose instead of guessing.
    value = value.strip().replace("−", "-")
    if re.fullmatch(r"[+-]?(?:\d{1,15}|\d{1,3}(?:,\d{3}){1,4})(?:\.\d{1,4})?", value):
        return Decimal(value.replace(",", ""))
    return None


def _source_amounts(question: str) -> tuple[Decimal, Decimal, Decimal] | None:
    """Use only an unambiguous, explicitly yuan-denominated three-figure question."""
    amounts = re.findall(r"(?<![\d.])(?:[+-]?[\d,]+(?:\.\d+)?)\s*元", question)
    if len(amounts) != 3 or re.search(
        "更正|更改|上月|上期|不是|不含[这该]|冲销|作废|[万亿美港欧日]元|负|−", question
    ):
        return None
    data = []
    for field in (r"已开票|开票清单", r"未开票(?:销售明细)?", r"申报(?:表)?(?:销售额|金额|数)?"):
        hits = re.findall(rf"(?:{field})[为是：: ]*([+-]?[\d,]+(?:\.\d+)?)\s*元", question)
        if len(hits) != 1 or (amount := _number(hits[0])) is None:
            return None
        data.append(amount)
    return data[0], data[1], data[2]


def _sales_conflict(clause: str, difference: Decimal, unit: str, *, cell: bool = False) -> bool:
    """Compare a standalone assertion with subtotal minus declaration."""
    text = re.sub(r"[ \t*]", "", clause)
    book = r"(?:(?:核对|明细|账面)?合计|应核对金额|账面(?:金额)?)"
    tax = r"申报(?:销售额|金额|数)?"
    if text in {"申报数与核对合计一致", "申报数与核对合计持平"}:
        return difference != 0
    if cell and text in {"持平", "一致", "无差额"}:
        return difference != 0
    for subject, other, expected in ((tax, book, -difference), (book, tax, difference)):
        comparison = rf"比{other}([高低多少])|([高低大小多少]于){other}"
        # A direction cell has an implicit benchmark, ordinary prose may not.
        if cell:
            comparison += r"|([偏较]?[高低多少])"
        match = re.fullmatch(rf"{subject}(?:{comparison})(?:了?([\d,.]+)元)?", text)
        if match:
            *relations, amount = match.groups()
            relation = next(value for value in relations if value)
            higher = any(word in relation for word in ("高", "大", "多"))
            if (higher and expected <= 0) or (not higher and expected >= 0):
                return True
            if amount and unit == "元" and (value := _number(amount)) is not None:
                return value != abs(difference)
    return False


def _sales_statements(text: str, *, cell: bool = False) -> Iterator[tuple[int, int]]:
    """Yield standalone sales claims without consuming labels, punctuation or follow-up steps."""
    for part in re.finditer(r"[^。；;！？!?\r\n]+", text):
        sentence = part[0]
        if cell:
            sentence = re.split(r"[，(（]|,(?!\d)", sentence, maxsplit=1)[0]
        # A quote, conditional or change of scope can carry over to the next line.
        if re.search(
            r'["“”‘’「」]|~~~|```|^\s*>|原文|引用|假设|若|如果|假如|如按|如以|假定|一旦|当.+时|'
            r"公司|企业|另一户|其他主体|客户[甲乙丙丁]|上月|上期|去年|同期",
            sentence,
        ):
            return
        if text[part.end() : part.end() + 1] in ("?", "？"):
            continue
        claim = re.sub(
            r"^(?:结论|核对结果|复核结果|复核后确认|差额方向)[：:]", "", sentence.strip().strip("*")
        ).strip(" \t*")
        if claim:
            start = part.start() + sentence.index(claim)
            yield start, start + len(claim)


def check_sales_reply(text: str, summary: str) -> str:
    """Scope the correction to explicit claims about a single reviewed yuan table."""
    if summary == "申报数与核对合计一致":
        difference = Decimal(0)
    elif match := re.fullmatch(r"申报数比核对合计(少|多)(\d+(?:\.\d+)?)元", summary):
        difference = Decimal(match[2]) * (1 if match[1] == "少" else -1)
    else:
        return text
    pieces: list[str] = []
    cursor = 0
    for start, end in _sales_statements(text):
        if _sales_conflict(text[start:end], difference, "元"):
            pieces.extend((text[cursor:start], f"按表内数字复算，{summary}"))
            cursor = end
    return "".join(pieces) + text[cursor:]


def _evidence_total(
    columns: list[str],
    rows: list[list[str]],
    question: str,
    pairs: list[tuple[Decimal | None, Decimal | None]],
    source: tuple[Decimal, Decimal, Decimal] | None,
) -> int | None:
    """Identify one unambiguous comparison, leaving independent scopes alone."""
    evidence = next((i for i, c in enumerate(columns) if c in {"证据编号", "来源编号"}), None)
    if (
        evidence is None
        or re.search(
            r"分别|分开|逐户|逐月|各自|每家|各家|各期|分月|分期|逐期|多期|跨期比较|"
            r"(?:分|多|不同|两|各|另有|另一|[2-9])(?:家|个|名|种|户)?"
            r"(?:企业|公司|客户|主体|月份|期间|申报期|业务|口径|税期|纳税人)",
            question,
        )
        or any(
            re.search(
                "期间|所属期|税期|月份|年月|季度|年度|主体|企业|公司|纳税人|客户|项目|口径|业务类型|业务线",
                c,
            )
            for c in columns
        )
    ):
        return None
    if all(x is not None and y is not None for x, y in pairs):
        if len(pairs) == 2 and pairs[0] == pairs[1][::-1] and pairs[0][0] != pairs[0][1]:
            raise TableMismatch("同一比较出现反向行。只保留一次明细合计减申报数，标明双方来源。")
        if (
            len({y for _, y in pairs}) == 1
            and len({x for x, _ in pairs}) > 1
            and any(x == y for x, y in pairs)
        ):
            raise TableMismatch("各分项重复对比同一申报数。请先合计同口径明细，再与总数比较一次。")
    # Require explicit same-scope source amounts before interpreting a multi-row layout.
    if source is None:
        return None
    totals = [i for i, r in enumerate(rows) if re.search("合计|总计|汇总", r[evidence])]
    compared = [i for i, (x, y) in enumerate(pairs) if x is not None and y is not None]
    if not totals and len(compared) == 1 and pairs[compared[0]][0] == source[0] + source[1]:
        totals = compared
    for i in compared:
        x, y = pairs[i]
        if (
            i not in totals
            and x in source[:2]
            and y == source[2]
            and any(
                re.search("差额|方向|合计减申报", c) and v.strip() not in {"", "-", "—"}
                for c, v in zip(columns, rows[i], strict=True)
            )
        ):
            raise TableMismatch(
                "不要用分项分别对比同一申报总额。请合并为一行，保留双方证据编号，"
                "列出核对合计、申报金额、合计减申报数、差额方向及复核步骤。"
            )
    if len(totals) != 1:
        return None
    index = totals[0]
    parts = [x for i, (x, y) in enumerate(pairs) if i != index and x is not None and y is None]
    if len(parts) == 2 and sorted(parts) != sorted(source[:2]):
        raise TableMismatch("核对合计的两项明细与本轮金额不符，请按证据复核。")
    filed = [y for i, (x, y) in enumerate(pairs) if i != index and x is None and y is not None]
    if len(filed) == 1 and filed[0] != source[2]:
        raise TableMismatch("申报金额的来源行与本轮申报数不一致，请核对证据。")
    return index


def _sales(
    columns: list[str], rows: list[list[str]], question: str, unit: str, header: list[str]
) -> str:
    book = next(
        (i for i, c in enumerate(columns) if c in {"应核对金额", "核对合计", "明细合计"}), None
    )
    tax = next(
        (i for i, c in enumerate(columns) if c in {"申报金额", "申报数", "对应申报数"}), None
    )
    if book is None or tax is None:
        return ""
    pairs = [(_number(r[book]), _number(r[tax])) for r in rows]
    labels = (
        set(re.findall(r"证据([甲乙丙丁戊己庚辛壬癸])", question))
        if "按证据编号" in question
        else set()
    )
    if labels and "金额按元列示" in question:
        unit = "元"
    source = _source_amounts(question) if unit == "元" else None
    index = 0
    if len(rows) > 1:
        total = _evidence_total(columns, rows, question, pairs, source if labels else None)
        if total is None:
            return ""
        index = total
    subtotal, declared = pairs[index]
    if subtotal is None or declared is None:
        return ""
    row = rows[index]
    if labels:
        sources = "".join(
            c + v
            for detail in rows
            for c, v in zip(header, detail, strict=True)
            if re.search("来源|证据|明细|申报|开票", c)
        )
        if not labels.issubset(sources):
            raise TableMismatch("请补齐核对明细与申报数两边的来源编号。")
    if source and (source[0] + source[1], source[2]) != (subtotal, declared):
        raise TableMismatch("表内合计或申报数与本轮给出的金额不一致，请回到原始明细核对。")
    if "已开票" in columns and "未开票" in columns:
        billed, unbilled = (_number(row[columns.index(key)]) for key in ("已开票", "未开票"))
        if billed is None or unbilled is None:
            return ""
        if source and (billed, unbilled) != source[:2]:
            raise TableMismatch("已开票、未开票明细与本轮原始金额不一致。")
        if billed + unbilled != subtotal:
            raise TableMismatch("已开票与未开票金额之和不等于核对合计，请复核口径和明细。")
    difference = subtotal - declared
    signed = {"合计减申报数", "合计减申报", "核对合计减申报数"}.intersection(columns)
    for key in signed:
        if _number(row[columns.index(key)]) != difference:
            raise TableMismatch("差额与合计减申报数不一致，请核对两边金额和正负号。")
    if "差额" in columns:
        delta = _number(row[columns.index("差额")])
        if delta is None and not (source and labels):
            return ""
        if delta is not None and abs(delta) != abs(difference):
            raise TableMismatch("差额的绝对值与核对合计、申报数不符。")
    titles = ("差额方向", "方向与复核动作", "差额方向与复核步骤")
    if (
        not signed
        and "差额" not in columns
        and not (source and labels and any(c in columns for c in titles))
    ):
        return ""
    for title in titles:
        if title not in columns:
            continue
        direction = row[columns.index(title)]
        for start, end in _sales_statements(direction, cell=True):
            if _sales_conflict(direction[start:end], difference, unit, cell=True):
                raise TableMismatch("差额方向或金额与核对金额不一致。")
    if not difference:
        return "申报数与核对合计一致"
    return f"申报数比核对合计{'少' if difference > 0 else '多'}{abs(difference):f}{unit}"


def _coverage(columns: list[str], rows: list[list[str]], question: str) -> str:
    if not {"分类", "份数", "完整率"}.issubset(columns):
        return ""
    label = columns.index("分类")
    total_rows = [
        r for r in rows if r[label].strip() in {"总体", "总体汇总", "合计", "总计", "汇总"}
    ]
    if not total_rows:
        if re.search("总体|整体|汇总|合计|共几份|总样本|总完整率", question):
            raise TableMismatch("请补总体份数、完整份数和总体完整率，不能用分组比例代替。")
        return ""
    if len(total_rows) != 1 or "完整份数" not in columns:
        return ""
    total_row = total_rows[0]
    for col in ("份数", "完整份数"):
        idx = columns.index(col)
        if not all(re.fullmatch(r"\d{1,9}", r[idx]) for r in rows):
            return ""
        if len(rows) > 1 and sum(int(r[idx]) for r in rows if r is not total_row) != int(
            total_row[idx]
        ):
            raise TableMismatch("总体与各组份数不符。请核对重复分类、缺件和完整份数。")
    for row in [r for r in rows if r is not total_row] + [total_row]:
        count = int(row[columns.index("份数")])
        complete = int(row[columns.index("完整份数")])
        rate = row[columns.index("完整率")].strip().replace("％", "%")
        if complete > count:
            raise TableMismatch("完整份数不能大于该组份数。")
        if "不完整份数" in columns:
            missing = _number(row[columns.index("不完整份数")])
            if missing is not None and missing != count - complete:
                raise TableMismatch("不完整份数与该组总份数减完整份数不符。")
        if not count:
            if rate.endswith("%"):
                raise TableMismatch("份数为零时不能计算完整率。")
            if row is total_row:
                return ""
            continue
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,4})?%", rate):
            return ""
        value = Decimal(rate[:-1])
        expected = Decimal(complete * 100) / count
        if expected.quantize(value, rounding=ROUND_HALF_UP) != value:
            raise TableMismatch("完整率应按本行完整份数除以本行份数计算，请同时复核总体。")
    return (
        f"总体{count}份，完整{complete}份，不完整{count - complete}份，完整率{value.normalize():f}%"
    )


def _comparison(columns: list[str], rows: list[list[str]], metric: str, unit: str) -> str:
    label = "方案" if metric == "首年净收益" else "服务类型"
    if label not in columns or metric not in columns or len(rows) not in (2, 3):
        return ""
    index = columns.index(metric)
    name = columns.index(label)
    first, second = rows[0][name].strip(), rows[1][name].strip()
    left, right = _number(rows[0][index]), _number(rows[1][index])
    if left is None or right is None or not first or not second or first == second:
        return ""
    costs = ("首年减少支出", "一次性实施费", "首年维护费")
    if metric == "首年净收益" and all(c in columns for c in costs):
        for row, net in zip(rows[:2], (left, right), strict=True):
            saving, initial, upkeep = (_number(row[columns.index(c)]) for c in costs)
            if saving is None or initial is None or upkeep is None:
                return ""
            if saving - initial - upkeep != net:
                raise TableMismatch("首年净收益应等于减少支出减去实施费和首年维护费。")
    if len(rows) == 2:
        if not any("差额" in c for c in columns) and not any(
            "差额" in cell for row in rows for cell in row
        ):
            raise TableMismatch(f"请在表内补列两项{metric}的差额和比较方向。")
        return ""
    delta = rows[2][name]
    amount = rows[2][index].strip()
    if f"{second}减{first}" in delta:
        expected = right - left
    elif f"{first}减{second}" in delta:
        expected = left - right
    elif delta == "建议" and (match := re.match(r"总毛利差额([+-]?[\d.]+)元", amount)):
        higher, lower = (first, second) if left > right else (second, first)
        for subject, other in ((higher, lower), (lower, higher)):
            claim = re.search(
                rf"{re.escape(subject)}比{re.escape(other)}([高低多少])(?:([\d,.]+)元)?",
                amount,
            )
            if claim:
                if left == right or (claim[1] in "高多") != (subject == higher):
                    raise TableMismatch("建议的比较方向与表中总毛利相反。")
                if claim[2] and _number(claim[2]) != abs(left - right):
                    raise TableMismatch("建议的差额与表中总毛利不符。")
        expected = abs(left - right)
        amount = match[1]
    else:
        return ""
    if _number(amount) != expected:
        raise TableMismatch(f"{metric}差额与表内比较方向不符，请按所写顺序重算。")
    if left == right:
        return f"两项{metric}持平"
    return (
        f"按表内顺序，第{'一' if left > right else '二'}项{metric}较高，相差{abs(expected):f}{unit}"
    )


def review_snapshot(path: Path, suffix: str, question: str) -> str:
    if not question or suffix.lower() not in {".csv", ".tsv"} or path.stat().st_size > 256 * 1024:
        return ""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError:
            return ""
    return review_table(text, suffix, question)


def _check_profit_bridge(columns: list[str], rows: list[list[str]], question: str) -> None:
    """Check the margin numerator only for a single simple yuan profit bridge."""
    if (
        columns[0] not in {"指标", "项目", "指标名称"}
        or not all(term in question for term in ("毛利率", "经营利润", "现金流"))
        or re.search(
            "分期|同期|各月|各期|分别|去年|上月|上期|合并|调整|冲销|不含|更正|[万亿美港欧日]元|"
            "只列|仅列|仅需|无需|不要|限定|不列|固定格式|模板|原文|规定列",
            question,
        )
        or not any(row[0].strip() == "毛利率" for row in rows)
    ):
        return
    data = []
    for field in ("收入", "营业成本"):
        hits = re.findall(rf"{field}[为是：: ]*([\d,]+(?:\.\d+)?)\s*元", question)
        if question.count(field) != 1 or len(hits) != 1 or (value := _number(hits[0])) is None:
            return
        data.append(value)
    expected = data[0] - data[1]
    amounts = [row for row in rows if row[0].strip() in {"毛利", "毛利额", "营业毛利"}]
    if not amounts:
        # A calculation note can state the numerator without requiring another row.
        if any(
            _number(token) == expected
            for row in rows
            if row[0].strip() == "毛利率"
            for cell in row[1:]
            for token in re.findall(r"(?<![\d.])[+-]?[\d,]+(?:\.\d+)?(?![\d.%％])", cell)
        ):
            return
        raise TableMismatch("请在毛利率计算说明或独立行列明收入减营业成本所得的毛利额。")
    if (
        len(amounts) == 1
        and len(columns) > 1
        and columns[1] in {"金额", "数值", "金额或比率"}
        and (given := _number(amounts[0][1])) is not None
        and given != expected
    ):
        raise TableMismatch("毛利额与本次提供的收入减营业成本不一致。")


def review_table(text: str, suffix: str, question: str) -> str:
    """Return only computed facts for the next answer, or nothing if unrecognized."""
    if suffix.lower() not in {".csv", ".tsv"} or not question or len(text) > 256 * 1024:
        return ""
    if re.search("原样|原封不动|逐字|照抄|保留原文|不改动", question):
        return ""
    rectangular = re.search(
        r"(?:列数|字段数)(?:保持|必须|须|要|需)?(?:相同|一致|相等|统一)|每行同列|与表头对齐",
        question,
    )
    try:
        reader = csv.reader(
            io.StringIO(text.lstrip("\ufeff")),
            delimiter="," if suffix.lower() == ".csv" else "\t",
            strict=True,
        )
        rows = [row for row in reader if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        if rectangular:
            raise TableMismatch("表格分隔符或引号未闭合，请核对各行列数。") from exc
        return ""
    if rectangular and rows:
        width = len(rows[0])
        for n, row in enumerate(rows[1:], 2):
            if len(row) != width:
                raise TableMismatch(
                    f"表头{width}列，第{n}条记录有{len(row)}列。请按表头逐列检查，"
                    "没有数据的列也要保留空字段，含分隔符的单元格要用双引号括起。"
                )
    if re.search("不做计算|不(?:用|要)?汇总|只列(?:明细|各组)|不列合计|无需比较", question):
        return ""
    if len(rows) < 2 or len(rows) > 256:
        return ""
    header = rows.pop(0)
    if any(re.search("万元|亿元|美元|港元|币种|单位", c) for c in header):
        return ""
    columns = [re.sub(r"[(（](?:元|[甲乙丙丁戊己庚辛壬癸])[）)]$", "", c.strip()) for c in header]
    monetary = [
        h
        for h, c in zip(header, columns, strict=True)
        if c
        in {
            "应核对金额",
            "核对合计",
            "明细合计",
            "申报金额",
            "申报数",
            "对应申报数",
            "首年净收益",
            "总毛利",
        }
    ]
    unit = (
        "元"
        if monetary and all(re.search(r"[(（]元[）)]$", h.strip()) for h in monetary)
        else "（沿用表中单位）"
    )
    if len(set(columns)) != len(columns) or any(len(r) != len(columns) for r in rows):
        return ""
    _check_profit_bridge(columns, rows, question)
    if "申报" in question and "差额" in question:
        return _sales(columns, rows, question, unit, header)
    if "完整率" in question and not re.search("(?<!没)有重叠|可能重叠|不互斥|交叉分类", question):
        return _coverage(columns, rows, question)
    if re.search("差额|高多少|多多少|相差", question):
        for metric in ("首年净收益", "总毛利"):
            if metric in question:
                return _comparison(columns, rows, metric, unit)
    return ""
