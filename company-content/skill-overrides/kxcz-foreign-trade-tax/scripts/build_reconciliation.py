"""Reconcile supplied contract/settlement values without inferring import taxes."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, number, output_directory, read_input


def calculate(data):
    amount = number(data, "contract_foreign")
    rate = number(data, "settlement_rate", positive=True)
    fee = number(data, "bank_fee_cny")
    if amount < 0 or fee < 0:
        raise ValueError("合同金额和银行费用须非负")
    return {"goods_cny": amount * rate, "cash_outflow_cny": amount * rate + fee, "import_tax": None,
            "bank_fee_capitalized": None, "total_taxes_known": False}


def build(data, output):
    metrics = calculate(data)
    book = new_book("付款核对", [["项目", "金额/汇率", "来源与口径"],
        ["外币合同金额", data["contract_foreign"], "用户提供；币种：" + str(data.get("currency", "待确认"))],
        ["测试/结算汇率", data["settlement_rate"], "用户提供，不冒充交易日官方汇率"],
        ["合同折人民币", "=B2*B3", "按已给结算汇率"], ["银行费人民币", data["bank_fee_cny"], "用户提供"],
        ["已知现金流出", "=B4+B5", "不含未知进口税；不判断费用资本化"],
        ["进口税", None, "报关资料与适用税率待确认"]])
    for title, rows in [("三流核对", [["货流", "合同和到货/验收记录", "待核"], ["单证流", "报关单、发票、HS编码及完税凭证", "待核"], ["资金流", "银行付款凭证及手续费明细", "待核"]])]:
        sheet = book.create_sheet(title)
        sheet.append(["范围", "所需证据", "状态"])
        for row in rows: sheet.append(row)
    book.save(output / "trade-reconciliation.xlsx")
    return finish(output, "kxcz-foreign-trade-tax", metrics, synthetic=bool(data.get("synthetic")),
        limitations=["报关单、HS编码、完税价格及税率缺失，进口税保持未知", "费用资本化与期间费用归类待核", "未连接银行、海关或查询真实汇率"],
        scripts=[{"script": "build_reconciliation.py", "exit_code": 0}], facts=["按本次已给合同、汇率和费用进行限定范围核对。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
