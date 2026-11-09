#!/usr/bin/env python3
"""
合同涉税审查报告生成器 — JSON 进 HTML 出，占位符注入（json.dumps 自动转义）。
用法:
  方式一（命令行参数）:
    python generate_tax_report.py --output 报告.html \
      --contract-info '{"type":"服务合同","stance":"买方","review_date":"2026-09-06"}' \
      --score '{"tier":3,"basis":"4 条弱触发未覆盖"}' \
      --risk-items '[{"level":"major","title":"示例","description":"描述"}]' \
      ...
  方式二（读取 JSON 文件）:
    python generate_tax_report.py --output 报告.html \
      --contract-info-file info.json \
      --risk-items-file risks.json \
      ...
  方式三（单个合并 JSON 文件，键名 = 占位符小写下划线）:
    python generate_tax_report.py --output 报告.html --all-data-file all.json
"""

import json
import argparse
from pathlib import Path

PLACEHOLDERS = [
    "CONTRACT_INFO",   # 立场与基本信息: type/stance/parties/tax_background/review_date/contract_name
    "SUMMARY",         # 审查摘要（一句话）
    "H15_ITEMS",       # H15 硬风险命中: [{code:"H15-1", name:"阴阳合同", clause, evidence, note, law_ref}]
    "SCORE",           # 评分: {tier:1-5, basis, short_circuit:bool}
    "TAX_PROFILE",     # 税种画像: [{tax, rate, taxpayer, withholding, timing, invoice}]
    "RISK_ITEMS",      # 风险清单: [{level:critical|major|minor, title, clause, description, original, suggestion, law_ref, tag, card_id}]
    "COMPARISON_ITEMS",# 节税修改建议: [{title, clause_ref, original, suggested, reason, card_id}]
    "CASE_SNIPPETS",   # 判例转译: [{tags:[...], point}]
    "PROBE_STATUS",    # 卡库探测: {rc:{reachable,hits,note}, tc:{...}, law:{...}}
    "DIM_SCAN",        # 分维度扫描明细: [{dim, scanned, hits, status}]——税域×扫描×命中×状态（含「不触发」留痕），无第二套分数
    "DECISION",        # 条款对比修改建议: {must_fix:[{clause,item,original,suggested,reason}], could_fix:[同构]}——不给签/不签结论，风险等级在 SCORE.tier
    "TIMELINE_DATA",   # 纳税义务时间线: [{timing, tax, duty, note}]——义务时点×税种×义务人（如「合同签订之日/印花税/双方各缴」）
    "NEGOTIATION",     # 谈判要点（涉税立场）: {overview, items:[{tactic, priority(must/should/could), detail}]}——不给签/不签结论
    "LAW_REFS",        # 法规依据汇总: [{law, article, content}]——全文法规引用去重汇总（与各风险项 law_ref 同源）
]

TEMPLATE_PATH = Path(__file__).parent.parent / "assets" / "report_template.html"

# ── 术语规范：报告面向业务读者，禁止内部术语直接出片 ─────────────────────
# 这些字段由 agent 填写，最容易带出内部表述；出片前脚本统一拦截。
# 命中即报错退出（exit 2），提示改写为「说明原因」的白话表述。
JARGON_FIELDS = {
    "SUMMARY": "审查摘要",
    "SCORE": "评分（basis 字段）",
    "H15_ITEMS": "严重问题（name/note 字段）",
    "RISK_ITEMS": "风险清单（title/description/original/suggestion/law_ref 字段）",
    "COMPARISON_ITEMS": "修改建议（reason 字段）",
    "NEGOTIATION": "谈判要点（tactic/detail 字段）",
    "TIMELINE_DATA": "纳税时间线（duty/note 字段）",
    "DECISION": "条款对比修改建议（item/reason 字段）",
    "DIM_SCAN": "分维度扫描明细（note 字段）",
    "LAW_REFS": "法规依据汇总（law/article 字段）",
    "CASE_SNIPPETS": "判例转译（point 字段）",
}
# 内部术语 → 白话替换建议（正则 → 修改建议提示）
JARGON_PATTERNS = [
    (r"H15[-‐–—]?\d*", "「H15-X」是内部编号——写问题名称和原因，如「阴阳合同：同一标的出现两个价格」"),
    (r"短路", "「短路」是内部流程词——写「查出严重问题，直接判拒签级」"),
    (r"判\s*\d+\s*档", "「判 N 档」读不懂——写档位名称，如「判拒签级」「判中等风险」"),
    (r"\d+\s*档(?!\（|级\)|（)", "不要只报档位数字——用「合规/轻微瑕疵/中等风险/重大风险/拒签级」的名称"),
    (r"弱触发", "「弱触发」是内部词——写「普通问题」，如「4 处普通涉税问题未处理」"),
    (r"命中", "「命中」偏内部——写「查出/发现」，如「查出 2 类严重问题」"),
    (r"RC[-‑]?\d+|TC[-‑]?\d+", "卡 ID 不展示给业务读者——写结论本身，卡 ID 留在 probe 留痕即可"),
    (r"单轨", "「单轨」是内部降级词——写「仅按法规条文判定」"),
    (r"留痕", "「留痕」是内部词——写「记录」或「查证过程」"),
    (r"转译", "「转译」是内部词——写「案例要点」"),
    (r"探测", "「探测」是内部词——写「查证」"),
]


def lint_jargon(all_data: dict) -> list:
    """扫描 agent 填写字段中的内部术语，返回问题描述列表。"""
    problems = []
    for ph, field_desc in JARGON_FIELDS.items():
        data = all_data.get(ph)
        if data is None:
            continue
        # SCORE 只查 basis；NEGOTIATION/DECISION 查嵌套结构；列表类型查 name/note/title/description/reason
        texts = []
        if isinstance(data, dict):
            texts.append(str(data.get("basis") or data.get("overview") or ""))
            for item in data.get("items") or []:
                if isinstance(item, dict):
                    for key in ("tactic", "detail"):
                        texts.append(str(item.get(key) or ""))
            for key in ("must_fix", "could_fix"):
                for item in data.get(key) or []:
                    if isinstance(item, dict):
                        texts.append(str(item.get("item") or ""))
                        texts.append(str(item.get("reason") or ""))
        elif isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                for key in ("name", "note", "title", "description", "reason", "item", "duty", "law_ref", "original", "suggestion", "point"):
                    texts.append(str(item.get(key) or ""))
        blob = "\n".join(texts)
        for pattern, hint in JARGON_PATTERNS:
            import re
            for m in re.finditer(pattern, blob):
                problems.append(f"  [{field_desc}] 出现「{m.group(0)}」→ {hint}")
    # 去重（同一术语多处出现只提示一次）
    seen, uniq = set(), []
    for p in problems:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq



def load_json_arg(value: str):
    """解析命令行传入的 JSON 字符串。"""
    if value is None:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON 解析失败: {e}\n传入值: {value[:200]}...") from e


def load_json_file(filepath: str):
    """从文件读取 JSON。"""
    if filepath is None:
        return None
    p = Path(filepath)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {filepath}")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser(
        description="合同涉税审查报告生成器（模板占位符注入）"
    )
    parser.add_argument("--output", required=True, help="输出 HTML 文件路径")
    parser.add_argument("--template", default=str(TEMPLATE_PATH), help="模板文件路径（默认使用内置模板）")

    for ph in PLACEHOLDERS:
        flag = "--" + ph.lower().replace("_", "-")
        parser.add_argument(flag, help=f"{ph} JSON 字符串")

    for ph in PLACEHOLDERS:
        flag = "--" + ph.lower().replace("_", "-") + "-file"
        parser.add_argument(flag, help=f"{ph} JSON 文件路径")

    parser.add_argument("--all-data-file", help="包含所有数据的合并 JSON 文件路径")
    parser.add_argument("--validate-js", action="store_true", help="生成后用 node 验证 JS 语法")

    args = parser.parse_args()

    # 加载模板
    template_path = Path(args.template)
    if not template_path.exists():
        print(f"ERROR: 模板文件不存在: {template_path}")
        return 1

    with open(template_path, encoding="utf-8") as f:
        template = f.read()

    # 收集所有数据
    all_data = {}

    if args.all_data_file:
        all_data_raw = load_json_file(args.all_data_file)
        for ph in PLACEHOLDERS:
            key = ph.lower()
            if key in all_data_raw:
                all_data[ph] = all_data_raw[key]

    for ph in PLACEHOLDERS:
        if ph in all_data:
            continue
        attr_str = ph.lower().replace("-", "_")
        attr_file = attr_str + "_file"

        val_str = getattr(args, attr_str, None)
        val_file = getattr(args, attr_file, None)

        if val_str is not None:
            all_data[ph] = load_json_arg(val_str)
        elif val_file is not None:
            all_data[ph] = load_json_file(val_file)

    # 替换占位符（使用 json.dumps 确保正确转义）
    missing = []
    for ph in PLACEHOLDERS:
        placeholder = "{{" + ph + "}}"
        if ph in all_data:
            json_str = json.dumps(all_data[ph], ensure_ascii=False)
            template = template.replace(placeholder, json_str)
        else:
            # 留空避免 JS 报错
            template = template.replace(placeholder, "null")
            missing.append(ph)

    if missing:
        print(f"WARNING: 以下占位符未提供数据，已替换为 null: {', '.join(missing)}")

    # 术语规范检查：agent 填的数据里不允许内部术语直接出片
    jargon_problems = lint_jargon(all_data)
    if jargon_problems:
        print("ERROR: 报告数据含内部术语，出片前须改为面向业务读者的白话表述：")
        print("\n".join(jargon_problems))
        return 2

    # 写入输出文件
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(template)

    print(f"报告已生成: {output_path}")

    # 可选：验证 JS 语法
    if args.validate_js:
        import subprocess
        result = subprocess.run(
            [
                "node", "-e",
                "const fs=require('fs');"
                f"const c=fs.readFileSync('{output_path}','utf-8');"
                "const m=c.match(/<script>\\n([\\s\\S]*?)<\\/script>/);"
                "try{new Function(m[1]);console.log('JS syntax OK')}"
                "catch(e){console.log('JS ERROR:',e.message)}"
            ],
            capture_output=True, text=True
        )
        print(result.stdout.strip())
        if result.stderr.strip():
            print("STDERR:", result.stderr.strip())

    return 0


if __name__ == "__main__":
    exit(main())
