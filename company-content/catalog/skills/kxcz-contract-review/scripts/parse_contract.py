#!/usr/bin/env python3
"""
合同文本解析工具 — 从 docx/pdf/txt 文件中提取文本内容。
用法: python parse_contract.py <file_path> [--type auto|docx|pdf|txt]
"""

import sys
import argparse
import json
from pathlib import Path


def load_registry() -> dict:
    """从 data/contract_types.json 加载类型注册表（单一数据源）。"""
    registry_path = Path(__file__).parent.parent / 'data' / 'contract_types.json'
    with open(registry_path, encoding='utf-8') as f:
        return json.load(f)


def extract_txt(filepath: str) -> str:
    """Extract text from .txt file."""
    with open(filepath, 'r', encoding='utf-8') as f:
        return f.read()


def extract_docx(filepath: str) -> str:
    """Extract text from .docx file using python-docx."""
    try:
        from docx import Document
    except ImportError:
        sys.exit("ERROR: python-docx not installed. Run: pip install python-docx")

    doc = Document(filepath)
    paragraphs = []
    for para in doc.paragraphs:
        if para.text.strip():
            paragraphs.append(para.text.strip())

    # Also extract tables
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                paragraphs.append(' | '.join(cells))

    return '\n\n'.join(paragraphs)


def extract_pdf(filepath: str) -> str:
    """Extract text from .pdf file."""
    try:
        import pdfplumber
    except ImportError:
        try:
            from PyPDF2 import PdfReader
        except ImportError:
            sys.exit("ERROR: Need pdfplumber or PyPDF2. Run: pip install pdfplumber")

    # Try pdfplumber first (better text extraction)
    try:
        import pdfplumber
        with pdfplumber.open(filepath) as pdf:
            pages = []
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    pages.append(text.strip())
            return '\n\n'.join(pages)
    except ImportError:
        pass

    # Fallback to PyPDF2
    from PyPDF2 import PdfReader
    reader = PdfReader(filepath)
    pages = []
    for page in reader.pages:
        text = page.extract_text()
        if text:
            pages.append(text.strip())
    return '\n\n'.join(pages)


def identify_contract_type(text: str) -> str:
    """Identify contract type from keywords (registry-driven)."""
    text_lower = text.lower()

    keywords = {t['name']: t['keywords'] for t in load_registry()['types']}

    # 标题命中权重最高：合同首部 200 字内直接出现的类型词 ×3
    head = text_lower[:200]
    scores = {}
    for ctype, kws in keywords.items():
        score = 0
        for kw in kws:
            if kw in text_lower:
                score += 3 if kw in head else 1
        scores[ctype] = score

    if not scores or max(scores.values()) == 0:
        return '通用合同'

    return max(scores, key=scores.get)


def main():
    parser = argparse.ArgumentParser(description='合同文本解析工具')
    parser.add_argument('filepath', help='合同文件路径 (.txt/.docx/.pdf)')
    parser.add_argument('--type', choices=['auto', 'docx', 'pdf', 'txt'], default='auto',
                        help='文件类型（默认自动检测）')
    parser.add_argument('--identify', action='store_true', help='尝试识别合同类型')

    args = parser.parse_args()
    filepath = Path(args.filepath)

    if not filepath.exists():
        sys.exit(f"ERROR: File not found: {args.filepath}")

    # Determine file type
    if args.type == 'auto':
        suffix = filepath.suffix.lower()
        if suffix == '.docx':
            file_type = 'docx'
        elif suffix == '.pdf':
            file_type = 'pdf'
        else:
            file_type = 'txt'
    else:
        file_type = args.type

    # Extract text
    extractors = {
        'txt': extract_txt,
        'docx': extract_docx,
        'pdf': extract_pdf,
    }

    text = extractors[file_type](str(filepath))

    print(f"=== 合同文本提取成功 ({file_type.upper()}) ===")
    print(f"=== 文件: {filepath.name} ===")
    print(f"=== 字符数: {len(text)} ===")

    if args.identify:
        ctype = identify_contract_type(text)
        print(f"=== 识别合同类型: {ctype} ===")

    print("\n--- 合同内容 ---\n")
    print(text)


if __name__ == '__main__':
    main()
