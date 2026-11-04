"""Run the original full workpaper generator and check every generated workbook."""
import argparse
import contextlib
import io
import json
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input


def build(data, output):
    fields = ["approved_budget", "construction_cost", "funds_received", "paid", "delivered_assets", "tail_cost"]
    values = {key: number(data, key) for key in fields}
    if values["approved_budget"] <= 0 or any(value < 0 for value in values.values()):
        raise ValueError("概算须大于0；其余金额须非负")
    native = Path(__file__).with_name("generate_workpapers.py")
    sys.path.insert(0, str(native.parent))
    module = runpy.run_path(str(native))
    info = module["default_project_info"]()
    supplied = data.get("project_info", {})
    info.update({key: supplied.get(key, "待确认") for key in ["unit_name", "project_name", "report_date"]})
    info.update({key: supplied.get(key, "") for key in ["preparer", "reviewer", "preparer_date", "reviewer_date", "firm_name", "partner"]})
    # Aggregate amounts do not establish the fund type, asset class or audit adjustments.
    native_data = {"budget_items": [{"category": "建设成本合计（分类待核）", "budget": values["approved_budget"], "actual": values["construction_cost"], "variance_reason": "原因待核"}]}
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        generated = module["generate_all_workpapers"](info, native_data, str(output / "original-workpapers"))
    (output / "native-generation.log").write_text(log.getvalue(), encoding="utf-8")
    if generated["errors"]:
        raise ValueError("原生底稿生成失败：" + json.dumps(generated["errors"], ensure_ascii=False))
    metrics = {"budget_overrun": values["construction_cost"] - values["approved_budget"],
        "overrun_rate": (values["construction_cost"] - values["approved_budget"]) / values["approved_budget"],
        "funds_balance": values["funds_received"] - values["paid"],
        "unpaid_cost": values["construction_cost"] - values["paid"],
        "asset_tail_difference": values["delivered_assets"] + values["tail_cost"] - values["construction_cost"]}
    book = new_book("审核指标", [["项目", "金额/比例", "性质"], *[[key, values[key], "用户提供"] for key in fields],
        ["概算超额", "=B3-B2", "原因与合规性待核"], ["超额比例", "=B8/B2", "比例"],
        ["资金结余", "=B4-B5", "只做给定数据核对"], ["未付成本", "=B3-B5", "只做给定数据核对"],
        ["交付加尾工与成本差额", "=B6+B7-B3", "为0仅表示该项数字相符"]])
    book.save(output / "final-accounts.xlsx")
    metrics["native_files"] = len(list((output / "original-workpapers").rglob("*.xlsx"))) + len(list((output / "original-workpapers").rglob("*.docx")))
    metrics["native_workbooks"] = len(list((output / "original-workpapers").rglob("*.xlsx")))
    return finish(output, "kxcz-construction-final-accounts-audit", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["原生全套底稿为待填/待执行模板；空表与模板0不代表审定金额或已执行程序", "批复、竣工结算、交付、尾工、资金证据待提供", "未提供资产分类、资金性质和审核调整，未自动分摊或推定", "公式重算检查不替代全部审计程序与证据复核"],
        scripts=[{"script": native.name, "exit_code": 0, "errors": []}], facts=["运行原生全套底稿生成器；对本次全部Excel重算并验证缓存和错误值。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
