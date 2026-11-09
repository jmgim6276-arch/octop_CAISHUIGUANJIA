#!/usr/bin/env python3
"""卡片层 → 合同审查工作台 playbook YAML 编译器。

设计对齐（合同审查-wuwen-design.md §6.6/§9.2）：playbook 只是编译缓存，源在 skill 卡片层。
本脚本把 references/cards/*.md 的每张风险卡编译为工作台 DSL 规则：

  卡片字段          → YAML 字段
  ─────────────────────────────────────────
  ### CAP-001 · 标题 → id / title
  🔴🟡🟢            → severity_policy 默认档（🔴→A/A · 🟡→B/B · 🟢→C/C，可逐卡覆盖）
  维:法律合规       → dimension
  型:合伙·股权      → contract_types[]
  - 触发: `regex`   → detector.any_of[].regex
  - 法条: 要旨      → legal_basis（工作台 cite_check 再对 laws.md 白名单精确校验）
  - 修改: 模板      → fallbacks.balanced（strong/soft 留待律师审校沉淀）
  - 谈判: P0/P1/P2  → priority
  - 风险:/判定:     → risk_note / scoring_hint（LLM 引擎消费）

用法:
  python cards_to_playbook.py --out playbook.yaml [--laws-out law_articles.json]

law_articles.json 同步导出 references/laws.md 的条文（供工作台 law_articles 表做种子，
含 status='current' 占位——时效字段以 MCP 在线核验为准）。
"""

import re
import argparse
import json
import pathlib

CARDS_DIR = pathlib.Path(__file__).parent.parent / "references" / "cards"
LAWS_PATH = pathlib.Path(__file__).parent.parent / "references" / "laws.md"

GROUP_TO_CLAUSE_TYPE = {
    "capital": "equity", "governance": "governance", "payment": "payment",
    "exit": "exit", "breach": "liability", "dispute": "dispute",
    "ip": "ip", "compliance": "compliance", "formal": "formation",
}
LEVEL_TO_SEVERITY = {"🔴": ("A", "A"), "🟡": ("B", "B"), "🟢": ("C", "C")}
FIELD_KEYS = ("触发", "风险", "判定", "法条", "修改", "谈判", "深读")


def parse_cards():
    cards = []
    for md in sorted(CARDS_DIR.glob("*.md")):
        if md.name.startswith("_"):
            continue
        group = md.stem
        text = md.read_text(encoding="utf-8")
        for block in re.split(r"\n(?=### )", text):
            m = re.match(r"### ([A-Z]{3}-\d{3})\s*·\s*(.+)", block)
            if not m:
                continue
            cid, rest = m.group(1), m.group(2)
            title = re.split(r"\s*[🔴🟡🟢]|$", rest)[0].strip()
            level = next((lv for lv in "🔴🟡🟢" if lv in rest), "🟢")
            dim = re.search(r"维[:：]\s*([^\|]+)", rest)
            types = re.search(r"型[:：]\s*([^\|\n]+)", rest)
            fields = {}
            for key in FIELD_KEYS:
                fm = re.search(rf"^- {key}[:：]\s*(.+?)(?=\n- |\n\Z|\Z)", block, re.M | re.S)
                if fm:
                    fields[key] = re.sub(r"\s+", " ", fm.group(1)).strip()
            cards.append({
                "id": cid, "title": title, "level": level,
                "dimension": dim.group(1).strip() if dim else "",
                "types": [t.strip() for t in re.split(r"[·、,，/]", types.group(1)) if t.strip() and t.strip() != "通用"] if types else [],
                "group": group, "fields": fields,
            })
    return cards


def card_to_rule(card):
    severity = LEVEL_TO_SEVERITY.get(card["level"], ("C", "C"))
    regexes = []
    for tok in re.findall(r"`([^`]+)`", card["fields"].get("触发", "")):
        tok = tok.strip()
        if tok and "^" not in tok and "\\" not in tok and "(" not in tok:
            regexes.append(re.escape(tok) if tok.isascii() is False and len(tok) < 25 else tok)
        elif tok:
            regexes.append(tok)
    # 无反引号时的裸关键词
    if not regexes:
        regexes = [re.escape(w) for w in re.split(r"[、|，,]", card["fields"].get("触发", "")) if w.strip()][:5]
    rule = {
        "id": f"R-{card['id'].split('-')[0]}-{card['id'].split('-')[1]}",
        "src_card": card["id"],
        "title": card["title"],
        "clause_type": GROUP_TO_CLAUSE_TYPE.get(card["group"], card["group"]),
        "dimension": card["dimension"],
        "contract_types": card["types"],
        "detector": {"any_of": [{"regex": r} for r in regexes]},
        "severity_policy": {"demand": severity[0], "supply": severity[1], "note": f"编译默认档（源卡 {card['level']}），律师审校可覆盖"},
        "legal_basis": card["fields"].get("法条", ""),
        "priority": (re.search(r"P[012]", card["fields"].get("谈判", "")) or [None]) and (re.search(r"P[012]", card["fields"].get("谈判", "")).group(0) if re.search(r"P[012]", card["fields"].get("谈判", "")) else None),
        "fallbacks": {"balanced": card["fields"].get("修改", "")},
        "risk_note": card["fields"].get("风险", ""),
        "scoring_hint": card["fields"].get("判定", ""),
        "deep_read": card["fields"].get("深读", ""),
    }
    return rule


def parse_laws():
    articles = []
    law = ""
    for line in LAWS_PATH.read_text(encoding="utf-8").splitlines():
        lm = re.match(r"##\s*[一二三四五六七八九十]+[、.]?\s*《(.+?)》", line)
        if lm:
            law = lm.group(1)
            continue
        am = re.match(r"####\s*(第[\d一二三四五六七八九十百千\.（）()、]+条[^ ]*)\s*[—-]{1,2}\s*(.*)", line)
        if am and law:
            articles.append({"law": f"《{law}》", "article": am.group(1).strip(),
                             "title": am.group(2).strip(), "status": "current",
                             "source": "合同审查-wuwen/references/laws.md"})
    return articles


def yaml_dump(obj, indent=0):
    """零依赖 YAML 序列化（结构受控，够用即可）。"""
    pad = "  " * indent
    if isinstance(obj, dict):
        out = []
        for k, v in obj.items():
            if v is None or v == "" or v == []:
                continue
            if isinstance(v, (dict, list)):
                out.append(f"{pad}{k}:")
                out.append(yaml_dump(v, indent + 1))
            else:
                s = str(v).replace('"', "'")
                out.append(f'{pad}{k}: "{s}"' if ("\n" not in s and len(s) > 0) else f"{pad}{k}: {s}")
        return "\n".join(out)
    if isinstance(obj, list):
        out = []
        for item in obj:
            if isinstance(item, dict):
                body = yaml_dump(item, indent + 1)
                out.append(f"{pad}- " + body.lstrip())
            else:
                out.append(f'{pad}- "{item}"')
        return "\n".join(out)
    return f'{pad}"{obj}"'


def main():
    ap = argparse.ArgumentParser(description="卡片 → 工作台 playbook 编译器")
    ap.add_argument("--out", default="playbook.yaml")
    ap.add_argument("--laws-out", default="law_articles.json")
    args = ap.parse_args()

    cards = parse_cards()
    rules = [card_to_rule(c) for c in cards]
    playbook = {
        "playbook": "合同审查-wuwen-cards-v1",
        "source": "合同审查/.claude/skills/合同审查-wuwen/references/cards",
        "version": "2026.10.01",
        "compile_note": "本文件是编译缓存，源在卡片层——修改规则请改卡片后重编译，勿直接编辑",
        "rules": rules,
    }
    pathlib.Path(args.out).write_text(yaml_dump(playbook), encoding="utf-8")

    laws = parse_laws()
    pathlib.Path(args.laws_out).write_text(
        json.dumps(laws, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"编译完成: {len(rules)} 规则 -> {args.out}")
    print(f"法条种子: {len(laws)} 条 -> {args.laws_out}")
    lv = {"A": 0, "B": 0, "C": 0}
    for r in rules:
        lv[r["severity_policy"]["demand"]] += 1
    print(f"严重度分布: A档(致命) {lv['A']} / B档(重大) {lv['B']} / C档(一般) {lv['C']}")


if __name__ == "__main__":
    main()
