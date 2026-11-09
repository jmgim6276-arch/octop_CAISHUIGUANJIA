"""Shared file delivery for bounded company-skill calculations."""

import hashlib
import json
import math
import runpy
import sys
from pathlib import Path

from openpyxl import Workbook


def read_input(path):
    data = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("输入须为JSON对象")
    return data


def number(data, key, *, optional=False, positive=False):
    value = data.get(key)
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(key + " 须为已提供的有限数值")
    if positive and value <= 0:
        raise ValueError(key + " 须大于0")
    return value


def new_book(title, rows):
    book = Workbook()
    sheet = book.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    return book


def output_directory(relative):
    root = Path.cwd().resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise ValueError("输出目录须在本用户工作区内")
    target.mkdir(parents=True, exist_ok=True)
    return target


def verified_sources(skill, required):
    """Read provenance-checked local official-source snapshots, not model recollection."""
    directory = Path(skill) / "references/official"
    index = json.loads((directory / "index.json").read_text("utf-8"))
    sources = []
    for key in required:
        item = index[key]
        path = directory / (key + ".json")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != item["cache_sha256"]:
            raise ValueError("Official source cache changed: " + key)
        record = json.loads(raw)
        sources.append(
            {
                "reference": key,
                "url": record["url"],
                "retrieved_at": record["retrieved_at"],
                "raw_sha256": record["sha256"],
                "scope": "已读取所列官方来源的本地摘录/摘要与元数据；业务日期适用性另核",
            }
        )
    return sources


def finish(
    output, slug, metrics, *, limitations, scripts=(), facts=(), sources=(), synthetic=False
):
    root = Path.cwd().resolve()
    output = output.resolve()
    if not output.is_relative_to(root):
        raise ValueError("输出目录须在本用户工作区内")
    books = sorted(output.rglob("*.xlsx"))
    recalculate = runpy.run_path(str(root / "tools/recalculate_workbook.py"))["recalculate_many"]
    checks = recalculate([p.relative_to(root).as_posix() for p in books]) if books else []
    result = {
        "data_nature": "虚构验收数据" if synthetic else "用户给定、未经独立验证的数据",
        "selected_skill": slug,
        "status": "completed",
        "assessment_scope": "已给数据的限定范围计算与资料缺口检查",
        "metrics": metrics,
        "limitations": list(limitations),
        "script_runs": list(scripts),
        "sources": list(sources),
        "workbooks": checks,
        "evidence_files": [p.relative_to(root).as_posix() for p in books],
    }
    text = (
        "# 限定范围业务分析\n\n"
        + ("虚构验收数据。\n\n" if synthetic else "用户给定数据。\n\n")
        + "\n".join(f"- {item}" for item in facts)
    )
    text += "\n\n## 实际计算\n\n" + "\n".join(f"- {key}: {value}" for key, value in metrics.items())
    text += "\n\n## 资料缺口与未执行事项\n\n" + "\n".join(f"- {item}" for item in limitations)
    if sources:
        text += "\n\n## 依据与出处\n\n" + "\n".join(f"- {item}" for item in sources)
    (output / "analysis.md").write_text(text + "\n", encoding="utf-8")
    (output / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(result, ensure_ascii=False))
    return result
