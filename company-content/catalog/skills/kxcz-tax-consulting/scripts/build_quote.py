"""Split a tax-inclusive quote using a supplied assumption, not an inferred tax rate."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input, verified_sources


def calculate(data):
    gross = number(data, "gross_price")
    rate = number(data, "assumed_rate")
    if gross < 0 or rate < 0:
        raise ValueError("报价和假设税率须非负")
    net = gross / (1 + rate)
    return {"net_price": net, "illustrative_tax": gross - net, "actual_rate_confirmed": False,
            "tax_liability_time": None}


def build(data, output):
    metrics = calculate(data)
    sources = verified_sources(Path(__file__).parents[1], ["vat-act", "vat-implementation"])
    book = new_book("报价测算", [["项目", "数值", "口径"], ["含税报价", data["gross_price"], "用户给定"],
        ["假设税率", data["assumed_rate"], "测算参数，不代表实际税率已核定"],
        ["不含税价", "=B2/(1+B3)", "假设测算"], ["测算税额", "=B2-B4", "假设测算"]])
    gaps = book.create_sheet("待核事实")
    gaps.append(["事项", "状态"])
    for key in ["主体和纳税人类型", "交易标的", "地区和跨境情况", "交易日期及适用期间", "合同/履约/收款/开票时点"]:
        gaps.append([key, "未提供，待确认"])
    book.save(output / "quote.xlsx")
    return finish(output, "kxcz-tax-consulting", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["实际税率、纳税义务时间及开票安排均未核定", "增值税法及实施条例自2026年1月1日施行；业务日期缺失时不假定新旧法适用", "未进行申报、开票或对外发送"],
        scripts=[{"script": "build_quote.py", "exit_code": 0}], sources=sources,
        facts=["合同、履约、收款与发票时点须分别核实，给定税率不作为法律适用结论。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
