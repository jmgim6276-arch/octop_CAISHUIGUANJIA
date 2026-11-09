#!/usr/bin/env python3
"""
合同审查报告生成器 — 使用 json.dumps 自动转义，避免手动拼接 JSON 导致的引号错误。
用法:
  方式一（命令行参数）:
    python generate_report.py --output report.html \
      --contract-info '{"type":"买卖合同","parties":"甲/乙","review_date":"2026-01-01"}' \
      --radar-data '{"labels":["主体资格"],"scores":[80],"benchmark":[75]}' \
      --risk-items '[{"level":"major","title":"示例","description":"描述"}]' \
      ...
  方式二（读取 JSON 文件）:
    python generate_report.py --output report.html \
      --contract-info-file data.json \
      --radar-data-file radar.json \
      ...
  方式三（单个合并 JSON 文件）:
    python generate_report.py --output report.html --all-data-file all.json
"""

import json
import argparse
from pathlib import Path

PLACEHOLDERS = [
    "CONTRACT_INFO",
    "RADAR_DATA",
    "RISK_ITEMS",
    "COMPARISON_ITEMS",
    "NEGOTIATION_STRATEGY",
    "SCORE_CARD",
    "LAW_REFERENCES",
    "HEATMAP_DATA",
    "KEY_INFO",
    "TIMELINE_DATA",
    "CLAUSE_TREE",
]

TEMPLATE_PATH = Path(__file__).parent.parent / "assets" / "report_template.html"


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
        description="合同审查报告生成器（自动 JSON 转义）"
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
