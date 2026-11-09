#!/usr/bin/env python3
"""
合同关键信息提取工具 - 从合同文本中提取结构化关键信息。
用法: python extract_key_info.py <file_path> [--text "直接文本"]
输出: JSON格式的关键信息
"""

import sys
import json
import re
import argparse
from pathlib import Path


def _role_patterns(roles: list) -> list:
    """从注册表称谓构造正则：支持「角色：」「角色（以下简称甲方）：」两种形态。"""
    patterns = []
    for role in roles:
        if role in ('甲方', '乙方'):
            # 甲方/乙方保留原双形态（含「甲方（用人单位）：」括注在后者的情况）
            patterns.append(rf'{role}[：:]\s*(.+?)(?:\n|$)')
            patterns.append(rf'{role}[（(].*?[）)]\s*[：:]\s*(.+?)(?:\n|$)')
        elif role.startswith('Party'):
            patterns.append(rf'{role}[：:]\s*(.+?)(?:\n|$)')
        else:
            patterns.append(rf'{re.escape(role)}(?:[（(].*?[）)])?[：:]\s*(.+?)(?:\n|$)')
    return patterns


def load_registry() -> dict:
    """从 data/contract_types.json 加载类型注册表（单一数据源）。"""
    registry_path = Path(__file__).parent.parent / 'data' / 'contract_types.json'
    with open(registry_path, encoding='utf-8') as f:
        return json.load(f)


def _extract_role_blocks(text: str) -> list:
    """按行扫描签约栏「X方[（注释）]：名称」，支持甲乙丙丁戊己多方。

    统一社会信用代码/法定代表人按行邻近归属（出现在某主体行下方 6 行内即归该主体），
    避免把目标公司的信用代码错配给第一个自然人。
    """
    lines = text.split('\n')
    blocks = []
    seen_roles = set()
    for i, line in enumerate(lines):
        m = re.match(r'\s*([甲乙丙丁戊己]方)\s*(?:[（(]([^（）()]{1,20})[）)])?\s*[：:]\s*(.*)', line)
        if not m:
            continue
        role, note, name = m.group(1), (m.group(2) or '').strip(), m.group(3).strip()
        if role in seen_roles:  # 首次出现视为签约栏，跳过尾部签署栏与正文引用
            continue
        # 名称行若为空或是「签字/盖章」占位则跳过
        if not name or re.match(r'^[（(]?签?字|盖章', name):
            continue
        seen_roles.add(role)
        display_role = f"{role}（{note}）" if note else role
        blocks.append({"role": display_role, "name": name[:100],
                       "credit_code": "", "legal_representative": "", "_line": i})

    if not blocks:
        return []

    for i, line in enumerate(lines):
        cm = re.search(r'统一社会信用代码[：:]\s*([0-9A-Za-z]{15,20})', line)
        lm = re.search(r'法定代表人[：:]\s*(\S.{0,30})', line)
        if not (cm or lm):
            continue
        # 归属：上方最近且不超过 6 行的主体
        owner = None
        for b in blocks:
            if 0 <= i - b["_line"] <= 6:
                owner = b
        if owner:
            if cm:
                owner["credit_code"] = cm.group(1)
            if lm:
                owner["legal_representative"] = lm.group(1).strip()

    for b in blocks:
        b.pop("_line", None)
    return blocks


def extract_parties(text: str) -> list:
    """提取合同主体信息：优先多方签约栏扫描，回退注册表称谓模式。"""
    parties = _extract_role_blocks(text)
    if parties:
        return parties

    registry = load_registry()
    for role, role_key in (('甲方', 'global_party_a'), ('乙方', 'global_party_b')):
        patterns = _role_patterns(registry[role_key])
        patterns.append(rf'{role}.*?名称[：:]\s*(.+?)(?:\n|$)')
        for p in patterns:
            m = re.search(p, text)
            if m:
                name = m.group(1).strip()
                if name and len(name) < 200:
                    parties.append({"role": role, "name": name})
                break

    credit_pattern = r'统一社会信用代码[：:]\s*([0-9A-Za-z]{15,20})'
    credits = re.findall(credit_pattern, text)
    for i, credit in enumerate(credits[:len(parties)]):
        if i < len(parties):
            parties[i]["credit_code"] = credit

    legal_rep_pattern = r'法定代表人[：:]\s*(.+?)(?:\n|$)'
    legal_reps = re.findall(legal_rep_pattern, text)
    for i, rep in enumerate(legal_reps[:len(parties)]):
        if i < len(parties):
            parties[i]["legal_representative"] = rep.strip()

    return parties


def extract_amounts(text: str) -> list:
    """提取金额信息。"""
    amounts = []

    patterns = [
        (r'总\s*价(?:[（(]含税[）)])?\s*[：:]\s*(.+?)(?:\n|$)', '总价(含税)'),
        (r'总\s*价[（(]不含税[）)]\s*[：:]\s*(.+?)(?:\n|$)', '总价(不含税)'),
        (r'合同总\s*额\s*[：:]\s*(.+?)(?:\n|$)', '合同总额'),
        (r'合同价\s*款\s*[：:]\s*(.+?)(?:\n|$)', '合同价款'),
        (r'金\s*额\s*[：:]\s*(.+?)(?:\n|$)', '金额'),
        (r'租\s*金\s*[：:]\s*(.+?)(?:\n|$)', '租金'),
        (r'服\s*务\s*费\s*[：:]\s*(.+?)(?:\n|$)', '服务费'),
        (r'报\s*酬\s*[：:]\s*(.+?)(?:\n|$)', '报酬'),
        (r'工\s*资\s*[：:]\s*(.+?)(?:[\/\/月\n])', '工资'),
        (r'定\s*金\s*[：:]\s*(.+?)(?:\n|$)', '定金'),
        (r'保\s*证\s*金\s*[：:]\s*(.+?)(?:\n|$)', '保证金'),
        (r'首\s*付\s*[：:]\s*(.+?)(?:\n|$)', '首付'),
    ]

    # 无冒号行文式金额（如「作价 10万元/年」「现金出资人民币 10 万元」）
    patterns += [
        (r'作\s*价\s*((?:人民币)?\s*[\d.,\s]+万?\s*元(?:\s*/\s*年)?)', '作价金额'),
        (r'现\s*金(?:出\s*资)?\s*(?:人民币)?\s*([\d.,\s]+万?\s*元)', '现金出资金额'),
    ]

    seen = set()
    for pattern, label in patterns:
        matches = re.findall(pattern, text)
        for match in matches:
            val = re.sub(r'\s+', ' ', match).strip()
            val = re.sub(r'(?<=\d)\s+(?=万?\s*元)', '', val)  # 数字与单位间空格归一，避免近似重复
            if val and len(val) < 100 and (label, val) not in seen:
                seen.add((label, val))
                amounts.append({"type": label, "value": val})

    # 提取大写金额
    uppercase_pattern = r'大写[：:]\s*(.+?)(?:\n|$)'
    upper_matches = re.findall(uppercase_pattern, text)
    for match in upper_matches:
        val = match.strip()
        if val and len(val) < 100:
            amounts.append({"type": "大写金额", "value": val})

    return amounts


def extract_dates(text: str) -> list:
    """提取关键日期信息。"""
    dates = []

    patterns = [
        (r'签\s*订\s*日\s*期\s*[：:]\s*(.+?)(?:\n|$)', '签订日期'),
        (r'签\s*订\s*时\s*间\s*[：:]\s*(.+?)(?:\n|$)', '签订时间'),
        (r'合\s*同\s*期\s*限\s*[：:]\s*(.+?)(?:\n|$)', '合同期限'),
        (r'有\s*效\s*期\s*限\s*[：:]\s*(.+?)(?:\n|$)', '有效期限'),
        (r'履\s*行\s*期\s*限\s*[：:]\s*(.+?)(?:\n|$)', '履行期限'),
        (r'交\s*货\s*期\s*[：:]\s*(.+?)(?:\n|$)', '交货期'),
        (r'交\s*付\s*时\s*间\s*[：:]\s*(.+?)(?:\n|$)', '交付时间'),
        (r'开\s*工\s*日\s*期\s*[：:]\s*(.+?)(?:\n|$)', '开工日期'),
        (r'竣\s*工\s*日\s*期\s*[：:]\s*(.+?)(?:\n|$)', '竣工日期'),
        (r'试\s*用\s*期\s*[：:]\s*(.+?)(?:\n|$)', '试用期'),
        (r'起\s*止\s*日\s*期\s*[：:]\s*(.+?)(?:\n|$)', '起止日期'),
        (r'自\s*(\d{4}年\d{1,2}月\d{1,2}日).*?至\s*(\d{4}年\d{1,2}月\d{1,2}日)', '起止时间'),
    ]

    for pattern, label in patterns:
        matches = re.findall(pattern, text)
        for match in matches:
            if isinstance(match, tuple):
                val = f"自{match[0]}至{match[1]}"
            else:
                val = match.strip()
            if val and len(val) < 100:
                dates.append({"type": label, "value": val})

    # 通用日期提取 (YYYY年MM月DD日 或 YYYY-MM-DD 或 YYYY/MM/DD)
    general_dates = re.findall(r'(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)', text)
    for d in general_dates[:10]:
        if not any(d in existing["value"] for existing in dates):
            dates.append({"type": "文中日期", "value": d})

    return dates


def extract_payment_terms(text: str) -> list:
    """提取付款条款。"""
    terms = []

    patterns = [
        (r'(第[一二三四五六七八九十]+期?付款.*?)(?:\n\n|\n第[一二三四五六七八九十]+期)', '分期付款'),
        (r'付款\s*方\s*式\s*[：:]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)', '付款方式'),
        (r'支\s*付\s*方\s*式\s*[：:]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)', '支付方式'),
        (r'结\s*算\s*方\s*式\s*[：:]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)', '结算方式'),
        (r'发\s*票\s*类\s*型\s*[：:]\s*(.+?)(?:\n|$)', '发票类型'),
        (r'开\s*票\s*时\s*间\s*[：:]\s*(.+?)(?:\n|$)', '开票时间'),
    ]

    for pattern, label in patterns:
        matches = re.findall(pattern, text)
        for match in matches:
            val = match.strip() if isinstance(match, str) else " ".join(match).strip()
            if val and len(val) < 500:
                terms.append({"type": label, "value": val[:200]})

    return terms


def extract_obligations(text: str) -> dict:
    """提取权利义务概要。"""
    obligations = {"party_a": [], "party_b": []}

    # 甲方义务
    a_patterns = [
        r'甲方.*?义务.*?[:：]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
        r'甲方.*?权\s*利.*?[:：]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
        r'甲方.*?应\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
    ]
    for p in a_patterns:
        matches = re.findall(p, text, re.DOTALL)
        for m in matches[:5]:
            val = m.strip()[:200]
            if val:
                obligations["party_a"].append(val)

    # 乙方义务
    b_patterns = [
        r'乙方.*?义务.*?[:：]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
        r'乙方.*?权\s*利.*?[:：]\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
        r'乙方.*?应\s*(.+?)(?:\n\n|\n[一二三四五六七八九十]、)',
    ]
    for p in b_patterns:
        matches = re.findall(p, text, re.DOTALL)
        for m in matches[:5]:
            val = m.strip()[:200]
            if val:
                obligations["party_b"].append(val)

    return obligations


def extract_breach_clauses(text: str) -> list:
    """提取违约责任条款（兼容「第X条 违约责任」与「九、违约责任」两种编号体系）。"""
    clauses = []

    section = None
    # 章节式：X、违约责任 …… 直到下一章
    m_chapter = re.search(
        r'(?ms)^[ \t]*[一二三四五六七八九十]{1,3}[、.][ \t]*违约责任.*?'
        r'(?=^[ \t]*[一二三四五六七八九十]{1,3}[、.]|\Z)', text)
    # 条款式：第X条 违约责任
    m_article = re.search(
        r'(?:违约责任|违约条款)[\s\S]*?(?=\n[一二三四五六七八九十]+、|\n第[一二三四五六七八九十]+条|$)', text)
    section = (m_chapter or m_article).group(0) if (m_chapter or m_article) else None
    if not section:
        return clauses

    # 章内按「1、2、」或整段切分
    sub_matches = re.findall(r'(?:^|\n)\s*(?:\d+[、.]|[一二三四五六七八九十]+[、.])?\s*(\S.*?)'
                             r'(?=\n\s*(?:\d+[、.]|[一二三四五六七八九十]+[、.])|\s*\Z)', section)
    for m in sub_matches:
        val = m.strip()[:300]
        if val and len(val) > 10:
            clauses.append(val)

    if not clauses:
        clauses.append(section.strip()[:500])

    return clauses


def extract_dispute_resolution(text: str) -> dict:
    """提取争议解决条款。"""
    result = {"method": "", "jurisdiction": "", "arbitration": ""}

    # 诉讼 vs 仲裁
    if re.search(r'仲裁', text):
        result["method"] = "仲裁"
        arb_match = re.search(r'([\u4e00-\u9fa5]{2,15}仲裁委员会)', text)
        if arb_match:
            result["arbitration"] = re.sub(r'^(向|至|到|提交|申请|由)+', '', arb_match.group(1))
    elif re.search(r'诉讼|法院|管辖', text):
        result["method"] = "诉讼"
        court_match = re.search(r'(\S+人民法院)', text)
        if court_match:
            result["jurisdiction"] = court_match.group(1)

    # 管辖约定
    jurisdiction_patterns = [
        r'管辖[：:]\s*(.+?)(?:\n|$)',
        r'管辖法院[：:]\s*(.+?)(?:\n|$)',
        r'向\s*(.+?人民法院)\s*提起',
    ]
    for p in jurisdiction_patterns:
        m = re.search(p, text)
        if m:
            result["jurisdiction"] = m.group(1).strip()
            break

    return result


def extract_confidentiality(text: str) -> dict:
    """提取保密条款信息。"""
    result = {"has_confidentiality": False, "confidentiality_period": "", "details": ""}

    if re.search(r'保密|商业秘密|机密', text):
        result["has_confidentiality"] = True

        period_match = re.search(r'保密期[限间][：:]\s*(.+?)(?:\n|$)', text)
        if period_match:
            result["confidentiality_period"] = period_match.group(1).strip()

        detail_match = re.search(r'(保密[\s\S]*?)(?=\n[一二三四五六七八九十]+、|\n第[一二三四五六七八九十]+条|$)', text)
        if detail_match:
            result["details"] = detail_match.group(1).strip()[:300]

    return result


def extract_contract_name(text: str) -> str:
    """提取合同名称（剥离「5.6」类文件编号前缀与空白）。"""
    first_lines = text.strip().split('\n')[:5]
    candidates = []
    for line in first_lines:
        line = re.sub(r'^[\d.、\s]+', '', line.strip())  # 去掉编号前缀
        if re.search(r'合同|协议|契约|约定', line) and len(line) < 50:
            candidates.append(line)

    if candidates:
        # 若首个候选是带编号的目录式标题，取去除编号后重复出现的那个（正文标题）
        if len(candidates) > 1 and candidates[0] != candidates[1] and candidates[1] in candidates[0]:
            return candidates[1]
        return candidates[0]

    title_match = re.search(r'【(.+?)】', text)
    if title_match:
        return title_match.group(1)

    return "未识别合同名称"


def extract_clauses(text: str) -> list:
    """将合同文本结构化为条款列表（兼容「第X条」「一、章节」「1、条目」三种体系）。"""
    clauses = []

    # 体系A：「第X条」须位于行首，避免误抓正文中的「第五条约定的」类引用
    pattern_a = r'(?m)^\s*第([一二三四五六七八九十百千\d]+)条\s*[、.::]?\s*(.+?)(?=^\s*第[一二三四五六七八九十百千\d]+条|\Z)'
    for num, content in re.findall(pattern_a, text, re.DOTALL):
        clauses.append(_make_clause(num, content))

    # 体系B：「一、标题」章节式（标题行独立且≤40字）
    if len(clauses) < 3:
        chapter_pat = re.compile(r'(?m)^\s*([一二三四五六七八九十]{1,3})[、.]\s*(\S.{1,40})\s*$')
        heads = [(m.group(1), m.group(2).strip(), m.start()) for m in chapter_pat.finditer(text)]
        heads = [(n, t, s) for n, t, s in heads if '：' not in t and not re.match(r'^\d', t)]
        if len(heads) >= 3:
            clauses = []
            for idx, (num, title, start) in enumerate(heads):
                end = heads[idx + 1][2] if idx + 1 < len(heads) else len(text)
                clauses.append({"number": num, "title": title[:100],
                                "content": text[start:end].strip()[:500]})

    # 体系C：无章节标记时按「一、」条目兜底
    if not clauses:
        pattern2 = r'([一二三四五六七八九十]+)[、.]\s*(.+?)(?=[一二三四五六七八九十]+[、.]|$)'
        for num, content in re.findall(pattern2, text, re.DOTALL):
            content = content.strip()
            title = content.split('\n')[0].strip()[:100] if '\n' in content else content[:100]
            clauses.append({"number": num, "title": title, "content": content[:500]})

    return clauses


def _make_clause(num: str, content: str) -> dict:
    content = content.strip()
    first_line = content.split('\n')[0].strip()
    title = ""
    if '：' in first_line[:50] or ':' in first_line[:50]:
        title = first_line.split('：')[0].split(':')[0].strip()
    elif len(first_line) <= 40:
        title = first_line
    return {
        "number": num,
        "title": title[:100] if title else f"第{num}条",
        "content": content[:500],
    }


def generate_summary(key_info: dict) -> str:
    """生成合同摘要。"""
    parts = []

    name = key_info.get("contract_name", "未识别")
    parts.append(f"本合同为《{name}》")

    # 主体
    parties = key_info.get("parties", [])
    if parties:
        party_str = "、".join([f"{p['role']}：{p['name']}" for p in parties])
        parts.append(f"，签约主体为{party_str}")

    # 金额
    amounts = key_info.get("amounts", [])
    if amounts:
        primary_amount = amounts[0]
        parts.append(f"，{primary_amount['type']}为{primary_amount['value']}")

    # 期限
    dates = key_info.get("dates", [])
    for d in dates:
        if d["type"] in ["合同期限", "有效期限", "履行期限", "起止时间"]:
            parts.append(f"，{d['type']}为{d['value']}")
            break

    # 争议解决
    dispute = key_info.get("dispute_resolution", {})
    if dispute.get("method"):
        method_text = "仲裁" if dispute["method"] == "仲裁" else "诉讼"
        jurisdiction = dispute.get("jurisdiction") or dispute.get("arbitration", "")
        if jurisdiction:
            parts.append(f"，争议解决方式为{method_text}（{jurisdiction}）")
        else:
            parts.append(f"，争议解决方式为{method_text}")

    parts.append("。")
    return "".join(parts)


def main():
    parser = argparse.ArgumentParser(description='合同关键信息提取工具')
    parser.add_argument('filepath', nargs='?', help='合同文件路径 (.txt)')
    parser.add_argument('--text', help='直接传入合同文本')
    parser.add_argument('--output', '-o', help='输出JSON文件路径')

    args = parser.parse_args()

    if args.text:
        text = args.text
    elif args.filepath:
        filepath = Path(args.filepath)
        if not filepath.exists():
            sys.exit(f"ERROR: File not found: {args.filepath}")
        if filepath.suffix.lower() in ('.docx', '.pdf'):
            # docx/pdf 非纯文本——复用 parse_contract.py 的提取器，直接给路径也能跑通
            from parse_contract import extract_docx, extract_pdf
            text = extract_docx(str(filepath)) if filepath.suffix.lower() == '.docx' else extract_pdf(str(filepath))
        elif filepath.read_bytes()[:2] == b"PK":
            # 顶着 .txt/.md 后缀的 docx（zip 魔数）——按后缀走 utf-8 会解码崩溃
            from parse_contract import extract_docx
            text = extract_docx(str(filepath))
        else:
            try:
                text = filepath.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                # 非 utf-8 的「文本」——GBK 系导出文件常见；仍失败则给可读报错不裸抛
                try:
                    text = filepath.read_text(encoding='gb18030')
                except UnicodeDecodeError:
                    sys.exit(f"ERROR: 文件不是可读文本（utf-8/gb18030 均失败）: {filepath}\n"
                             f"若是 Word/PDF 导出的异常文件，请先用 parse_contract.py 转纯文本")
    else:
        sys.exit("ERROR: 需要提供文件路径或--text参数")

    # 提取所有关键信息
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

    # 生成摘要
    key_info["summary"] = generate_summary(key_info)

    # 统计
    key_info["stats"] = {
        "clause_count": len(key_info["clauses"]),
        "party_count": len(key_info["parties"]),
        "amount_count": len(key_info["amounts"]),
        "date_count": len(key_info["dates"]),
        "text_length": len(text),
        "has_confidentiality": key_info["confidentiality"]["has_confidentiality"],
    }

    output = json.dumps(key_info, ensure_ascii=False, indent=2)

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(output)
        print(f"关键信息已保存到: {args.output}")
    else:
        print(output)


if __name__ == '__main__':
    main()
