"""Compute depreciation under the explicitly supplied policy and cite checked sources."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input, verified_sources


def calculate(data):
    cost = number(data, "cost")
    residual = number(data, "residual")
    years = number(data, "years", positive=True)
    if cost < 0 or residual < 0 or residual > cost:
        raise ValueError("残值须在0与成本之间")
    return {"annual_depreciation": (cost - residual) / years, "monthly_depreciation": (cost - residual) / years / 12,
            "payment_account": data.get("payment_account"), "expense_account": data.get("expense_account")}


def build(data, output):
    metrics = calculate(data)
    sources = verified_sources(Path(__file__).parents[1], ["cas-04", "cas-04-depreciation"])
    book = new_book("折旧测算", [["项目", "金额/期限", "来源"], ["成本", data["cost"], "用户给定"],
        ["残值", data["residual"], "用户给定"], ["年限", data["years"], "用户给定政策"],
        ["年折旧", "=(B2-B3)/B4", "直线法"], ["月折旧", "=B5/12", "按月测算"]])
    entries = book.create_sheet("条件分录")
    entries.append(["阶段", "借方", "贷方", "金额", "待确认事项"])
    entries.append(["初始确认", "固定资产（符合确认条件时）", data.get("payment_account") or "付款/应付科目待确认", data["cost"], "付款方式、用途、完整成本构成"])
    entries.append(["按给定政策开始计提", data.get("expense_account") or "费用/成本科目待确认", "累计折旧", metrics["monthly_depreciation"], "用途、可用日期及实际期间"])
    book.save(output / "depreciation.xlsx")
    return finish(output, "kxcz-accounting-standards", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["按用户已给政策测算；不虚构设备用途、付款方式、具体起算日期或企业适用制度", "官方问答仅用于核对折旧起算规则；其民非旧制度段落不作为2026年民非依据", "本地快照有读取日期，业务适用性及后续解释仍须按交易日期核对"],
        scripts=[{"script": "build_depreciation.py", "exit_code": 0}], sources=sources, facts=["以会计准则咨询框架提供辅助分析，不冒充任何具体执业者。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
