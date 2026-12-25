"""Replace only malformed, model-generated deduplication summaries."""

from __future__ import annotations

import re

from octop.infra.agents.threads.business_checks import supporting_facts

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_RULE = re.compile(r":?-+:?")
_EVIDENCE = re.compile(r"证据|凭证原件|核查|核验|审批|流水|附件|备注|建议|下一步")


def _row(line: str) -> list[str]:
    # Require an unambiguous pipe table. Leave escaped separators, quoted
    # material, inline code and indented blocks alone.
    if not line.startswith("|") or not line.endswith("|") or "`" in line or "\\" in line:
        return []
    return [cell.strip() for cell in line[1:-1].split("|")]


def _misaligned(lines: list[str]) -> bool:
    rows = [_row(line.rstrip()) for line in lines]
    if len(rows) < 3 or not all(rows):
        return False
    header, rule, *body = rows
    if not (
        len(header) >= 3
        and re.search("组别|分组|组号|编号", header[0])
        and "金额" in lines[0]
        and re.search("重复|剔除|去除|保留|去重|多余", lines[0])
        and not any(_EVIDENCE.search(line) for line in lines)
        and all(_RULE.fullmatch(cell) for cell in rule)
        and all(re.search(r"组|合计|总计|小计|编号", row[0]) for row in body)
    ):
        return False
    return any(len(row) != len(header) for row in rows[1:])


def check_answer_tables(question: str, text: str) -> str:
    """Keep surrounding evidence and never infer a missing cell's position."""
    if "|" not in text or "去重" not in question or "|" in question:
        return text
    facts = supporting_facts(question)
    if not facts or "暂去重后" not in facts:
        return text
    summary = facts.partition("。")[0] + "。"
    lines = text.splitlines(keepends=True)
    result: list[str] = []
    fence = ""
    index = 0
    while index < len(lines):
        line = lines[index]
        marker = _FENCE.match(line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end() :].strip():
                fence = ""
        if fence or not line.startswith("|"):
            result.append(line)
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end].startswith("|"):
            end += 1
        table = lines[index:end]
        if _misaligned(table):
            newline = table[-1][len(table[-1].rstrip("\r\n")) :]
            result.append(summary + newline)
        else:
            result.extend(table)
        index = end
    return "".join(result)
