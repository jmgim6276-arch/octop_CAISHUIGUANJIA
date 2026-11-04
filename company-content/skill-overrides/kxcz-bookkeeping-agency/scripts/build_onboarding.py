"""Generate an evidence-limited onboarding pipeline from supplied material states."""

import argparse
import csv
import json
from pathlib import Path


def plan(data):
    materials = data["materials"]
    missing = [name for name, state in materials.items() if state not in {"已收", "已确认", "已签"}]
    nodes = [
        ("交接与需求确认", "业务负责人", "合同及客户已提供资料", "交接清单", "范围、角色与交接状态明确", "C7-02 / C7-03"),
        ("资料收集与缺件跟进", "客户对接／会计", "逐项资料状态", "缺件清单", "缺件补齐或明确阻断事项", "C7-03 / C8-01"),
        ("核算处理准备", "主办会计", "已确认期初与完整业务资料", "待复核账务及处理记录", "资料及会计制度已确认，处理有依据", "C8-04 / C8-06 / C8-08"),
        ("合规及质量复核", "复核人员", "账务、凭证及资料索引", "复核意见及待修正项", "实际差异已复核并留痕", "C6-02 / C6-04 / C8-05"),
        ("客户确认与交付", "客户对接／客户有权人员", "经复核成果与未完成项", "交付清单与实际确认记录", "真实取得客户确认，办理动作另有授权", "C7-05 / C8-37"),
        ("归档与下期安排", "档案管理／主办会计", "成果、证据、确认及未完成项", "归档索引和下期待办", "可追溯且未完成事项有负责人", "C8-13"),
    ]
    return {"missing_materials": missing, "missing_count": len(missing), "taxpayer_type": None, "accounting_standard": None, "filing_cycle": None, "nodes": nodes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).read_text("utf-8"))
    result = plan(data)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "onboarding.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["节点", "角色", "输入", "输出", "完成条件", "业务单元定位", "执行状态"])
        for row in result["nodes"]:
            writer.writerow([*row, "待执行"])
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "analysis.md").write_text("# 代账接单与交付流程\n\n缺失或未确认资料：" + "、".join(result["missing_materials"]) + f"（{result['missing_count']}项）。\n\n会计制度、纳税人身份及申报周期待确认；未默认小规模或季度申报。所有流程节点为计划，未替用户申报或发送消息。节点单元编号仅作库内定位，实际单元配置按任务选用。\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
