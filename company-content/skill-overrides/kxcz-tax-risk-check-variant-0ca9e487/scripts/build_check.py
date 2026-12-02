"""Check supplied book/declaration differences without inventing confirmed risks."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input


def build(data, output):
    values = {k: number(data, k, optional=True) for k in ["book_revenue", "declared_revenue", "book_payroll", "declared_payroll"]}
    metrics = {"revenue_difference": None, "payroll_difference": None, "coverage_complete": False}
    native_input = {k: data[k] for k in ["company", "confirmed_risks", "amounts", "assessed_modules"] if k in data}
    (output / "native-input.json").write_text(json.dumps(native_input, ensure_ascii=False), encoding="utf-8")
    native = Path(__file__).with_name("risk_score.py")
    command = [sys.executable, str(native), "--json", str(output / "native-input.json"), "--result-json", str(output / "native-score.json")]
    run = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=30)
    if run.returncode:
        raise ValueError(run.stderr)
    score = read_input(output / "native-score.json")
    book = new_book("数据核对", [["项目", "账面", "申报", "差额（账面减申报）", "性质"],
        ["收入", values["book_revenue"], values["declared_revenue"], None, "核查线索，原因待核"],
        ["工资", values["book_payroll"], values["declared_payroll"], None, "方向保留，不能自动认定虚列工资"]])
    for row, metric, pair in [(2, "revenue_difference", ("book_revenue", "declared_revenue")), (3, "payroll_difference", ("book_payroll", "declared_payroll"))]:
        a, b = [values[k] for k in pair]
        if a is not None and b is not None:
            book.active[f"D{row}"] = f"=B{row}-C{row}"
            metrics[metric] = a - b
    cards = book.create_sheet("风险卡片定位")
    cards.append(["主题", "本版本资源", "使用边界"])
    for title, file in [("收入核对", "vat-risks.md"), ("所得税/工资", "cit-risks.md"), ("发票资料", "invoice-compliance.md")]:
        text = (Path(__file__).parents[1] / "references" / file).read_text("utf-8")
        cards.append([title, "references/" + file, "已读取卡片；事实不足不自动确认其风险代码"])
        assert text.strip()
    notes = book.create_sheet("资料缺口")
    notes.append(["资料", "状态"])
    for item in ["主体及纳税人身份", "申报税种及期间口径", "差额原因及凭证", "发票/个税/优惠覆盖证据"]:
        notes.append([item, "待提供/待核实"])
    native_sheet = book.create_sheet("原生评分")
    native_sheet.append(["模块", "已完成核查", "局部评分", "状态"])
    for module, value in score["modules"].items():
        native_sheet.append([module, "是" if value.get("assessed") else "否，待核", value["score"], value["level"]])
    metrics["coverage_complete"] = not bool(score["overall"].get("missing_modules"))
    native_sheet.append(["综合", "是" if metrics["coverage_complete"] else "否，资料不足", score["overall"]["score"], score["overall"]["level"]])
    book.save(output / "risk-check.xlsx")
    return finish(output, "kxcz-tax-risk-check-variant-0ca9e487", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["差额仅为待核线索，不自动映射为已确认违法或补税", score["overall"]["level"], "缺口未补全时不提供完整风险结论"],
        scripts=[{"script": native.name, "exit_code": 0}], facts=["原生评分已运行，本版本风险卡片已读取，未填造已确认风险项。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
