#!/usr/bin/env python3
"""合同预处理管线 — 一条命令完成 文本提取 + 类型识别 + 关键信息提取，输出单一 JSON。

将原先 parse_contract.py 与 extract_key_info.py 的两次调用合并为一次，
并同步落盘纯文本副本，供审查时直接阅读。

用法:
  python pipeline.py <file_path> --output preprocessed.json [--workdir DIR]

输出 JSON 结构:
  {
    "file": "xx.docx",
    "text_length": 3493,
    "type_guess": "合伙合同",          # 仅是提示，LLM 应结合内容自行判断并可覆盖
    "key_info": { ...extract_key_info 全部字段... },
    "text": "合同全文..."
  }
stdout 打印紧凑摘要（类型/主体/条款数/字数），无需再读回 JSON 才能开始审查。
"""

import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from parse_contract import extract_docx, extract_pdf, extract_txt, identify_contract_type
from extract_key_info import (
    extract_contract_name, extract_parties, extract_amounts, extract_dates,
    extract_payment_terms, extract_obligations, extract_breach_clauses,
    extract_dispute_resolution, extract_confidentiality, extract_clauses,
    generate_summary,
)


def read_text(filepath: Path) -> str:
    suffix = filepath.suffix.lower()
    if suffix == '.docx' or filepath.read_bytes()[:2] == b"PK":
        return extract_docx(str(filepath))
    if suffix == '.pdf':
        return extract_pdf(str(filepath))
    return extract_txt(str(filepath))


def build_key_info(text: str) -> dict:
    key_info = {
        "contract_name": extract_contract_name(text),
        "parties": extract_parties(text),
        "amounts": extract_amounts(text),
        "dates": extract_dates(text),
        "payment_terms": extract_payment_terms(text),
        "obligations": extract_obligations(text),
        "breach_clauses": extract_breach_clauses(text),
        "dispute_resolution": extract_dispute_resolution(text),
        "confidentiality": extract_confidentiality(text),
        "clauses": extract_clauses(text),
    }
    key_info["summary"] = generate_summary(key_info)
    key_info["stats"] = {
        "clause_count": len(key_info["clauses"]),
        "party_count": len(key_info["parties"]),
        "amount_count": len(key_info["amounts"]),
        "date_count": len(key_info["dates"]),
        "text_length": len(text),
        "has_confidentiality": key_info["confidentiality"]["has_confidentiality"],
    }
    return key_info


def main():
    parser = argparse.ArgumentParser(description='合同预处理管线（提取+识别+关键信息，一步到位）')
    parser.add_argument('filepath', help='合同文件路径 (.txt/.md/.docx/.pdf)')
    parser.add_argument('--output', '-o', help='输出 JSON 路径（默认 <workdir>/preprocessed.json）')
    parser.add_argument('--workdir', default='.', help='工作目录（同时落盘 contract.txt 纯文本副本）')
    args = parser.parse_args()

    filepath = Path(args.filepath)
    if not filepath.exists():
        sys.exit(f"ERROR: File not found: {args.filepath}")

    text = read_text(filepath)
    if not text.strip():
        sys.exit("ERROR: 未能提取到任何文本")

    result = {
        "file": filepath.name,
        "text_length": len(text),
        "type_guess": identify_contract_type(text),
        "key_info": build_key_info(text),
        "text": text,
    }

    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.output) if args.output else workdir / "preprocessed.json"
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    txt_path = workdir / "contract.txt"
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(text)

    ki = result["key_info"]
    print(f"=== 预处理完成 ===")
    print(f"JSON: {out_path}\n文本副本: {txt_path}")
    print(f"类型提示: {result['type_guess']}（仅供参照，请结合内容判断）")
    print(f"名称: {ki['contract_name']} | 字数: {result['text_length']} | 条款数: {ki['stats']['clause_count']}")
    for p in ki['parties']:
        credit = f" | 信用代码 {p['credit_code']}" if p.get('credit_code') else ""
        print(f"  {p['role']}: {p['name']}{credit}")
    if ki['amounts']:
        print(f"金额 {len(ki['amounts'])} 项: " + "；".join(f"{a['type']} {a['value']}" for a in ki['amounts'][:6]))
    print(f"争议解决: {ki['dispute_resolution'].get('method') or '未识别'} "
          f"{ki['dispute_resolution'].get('jurisdiction') or ki['dispute_resolution'].get('arbitration') or ''}")
    print("提示: key_info 为正则骨架，主体归属/条款切分可能有误，审查时以 text 全文为准校正后再入报告。")


if __name__ == '__main__':
    main()
