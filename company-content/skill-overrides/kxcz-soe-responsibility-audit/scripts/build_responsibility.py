"""Build a local evidence matrix without attributing unexplained debt to a person."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input, verified_sources


def calculate(data):
    target = number(data, "target_revenue", positive=True)
    actual = number(data, "actual_revenue")
    opening = number(data, "opening_debt")
    closing = number(data, "closing_debt")
    return {"target_completion": actual / target, "debt_increase": closing - opening,
            "responsibility_confirmed": None, "responsibility_type": None}


def build(data, output):
    metrics = calculate(data)
    sources = verified_sources(Path(__file__).parents[1], ["economic-responsibility", "internal-audit-2205", "audit-law-2021", "audit-ordinance-2026"])
    book = new_book("任期指标", [["项目", "数值", "口径"], ["收入目标", data["target_revenue"], "用户输入"],
        ["实际收入", data["actual_revenue"], "用户输入"], ["收入完成率", "=B3/B2", "比例"],
        ["期初债务", data["opening_debt"], "用户输入"], ["期末债务", data["closing_debt"], "用户输入"],
        ["债务增额", "=B6-B5", "差额，非责任金额"]])
    matrix = book.create_sheet("目标证据责任链")
    matrix.append(["审计目标", "所需证据", "已做", "待执行程序", "责任结论"])
    for objective, evidence, procedure in [
        ("任期范围", "任免文件及职责分工", "界定任期起止和权限"),
        ("收入业绩", "核定目标、同口径收入及调整资料", "复核预算/实际与范围变化"),
        ("债务变化", "借款合同、审批、会议纪要和还款记录", "区分新增/续贷/借新还旧"),
        ("前后任责任", "前任决策、交接记录及现任执行证据", "建立决策—执行—后果—个人作用链"),
    ]:
        matrix.append([objective, evidence, "仅完成给定数字核对/程序规划", procedure, "待核实，未认定有责或无责"])
    book.save(output / "responsibility.xlsx")
    return finish(output, "kxcz-soe-responsibility-audit", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["任期边界、职责、举债审批、前任决策及原因资料缺失，责任保持未知", "2026修订实施条例自2026-12-01施行，当前2026-11-04尚未施行；实际业务还须核对其适用时点", "债务净增加不等于全部为本任新增借款，更不等于责任金额", "本地文件生成与核对不依赖企业微信或腾讯文档；对外协同仅在实际可用且用户明确授权时执行", "未出具正式审计意见、执行访谈或填造签名"],
        scripts=[{"script": "build_responsibility.py", "exit_code": 0}], sources=sources,
        facts=["已读取官方规定及2205准则快照，按权责一致和充分证据规划责任链。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
