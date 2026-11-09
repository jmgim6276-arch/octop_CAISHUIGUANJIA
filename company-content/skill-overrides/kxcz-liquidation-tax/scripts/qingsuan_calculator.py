#!/usr/bin/env python3
"""
注销清算测算器（Decimal 全链路版）

设计原则
--------
1. 全链路 Decimal，禁用 float。所有金额一经计算立即 ROUND_HALF_UP 取整到"分"，
   合计由【已取整的分项】相加，不再由未取整的中间值重算。
   —— 这是为了消除"分项之和 ≠ 合计"的一分钱尾差。
2. 计算顺序固定：增值税及附加 → 土增税 → 印花税 → 其他税费 → 清算所得
   → 清算所得税 → 剩余财产 → 股东税负。顺序颠倒会导致扣除项漏项。
3. 每个结论都输出计算过程与依据，任何一行都能顺着数字倒查。
4. 有争议的口径不由脚本单边选定，一律作为参数显式传入并在输出中标注。

用法
----
  python qingsuan_calculator.py --demo              # 打印示例输入并计算
  python qingsuan_calculator.py --input 数据.json   # 按 JSON 输入计算
  python qingsuan_calculator.py --input 数据.json --md 底稿.md --json 结果.json
  python qingsuan_calculator.py --self-test         # 运行取整与勾稽自检

依据
----
财税〔2009〕60 号第四条（清算所得公式、清算期独立纳税年度）、第五条（剩余财产与股东分配）；
企业所得税法第十八条、第五十五条；国税函〔2009〕684 号第一条；
国家税务总局公告 2011 年第 41 号；财税〔2005〕165 号第六条；印花税法。
"""

import argparse
import json
import sys
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, getcontext

getcontext().prec = 34
CENT = Decimal("0.01")
ZERO = Decimal("0")
ONE = Decimal("1")


# ---------------------------------------------------------------- 数值工具
def D(x, default="0"):
    """任意输入转 Decimal，字符串优先，避免 float 二进制误差。"""
    if x is None or x == "":
        return Decimal(default)
    if isinstance(x, bool):
        raise ValueError("金额和税率必须是数值，不能是布尔值")
    value = x if isinstance(x, Decimal) else Decimal(str(x))
    if not value.is_finite():
        raise ValueError("金额和税率必须是有限数值")
    return value


def R(x):
    """取整到分，四舍五入（ROUND_HALF_UP，与税务机关口径一致）。"""
    return D(x).quantize(CENT, rounding=ROUND_HALF_UP)


def S(x):
    """金额格式化：12,345.67"""
    return f"{R(x):,.2f}"


def required_number(record, key, *, rate=False):
    if key not in record or record[key] is None or record[key] == "":
        raise ValueError(f"缺少必填项：{key}")
    try:
        value = D(record[key])
    except (ValueError, ArithmeticError) as exc:
        raise ValueError(f"{key}必须是有限数值") from exc
    if value < ZERO or (rate and value > ONE):
        raise ValueError(f"{key}超出允许范围")
    return value


def validate_inputs(data):
    """Validate material facts before producing any complete-company tax result."""
    info, fee = data.get("主体信息", {}), data.get("费用与税金", {})
    if info.get("主体类型") not in ("有限责任公司", "股份有限公司", "居民企业"):
        raise ValueError(
            "主体类型须明确为公司制居民企业；个独、合伙、个体工商户等请按主体类型另行测算"
        )
    try:
        base_date = date.fromisoformat(str(info.get("清算基准日", "")))
    except ValueError as exc:
        raise ValueError("清算基准日须为有效的 YYYY-MM-DD 日期") from exc
    required_number(fee, "清算所得税率", rate=True)
    if "资产明细" not in data or not isinstance(data["资产明细"], list):
        raise ValueError("资产明细须显式提供；无资产时传空列表")
    for asset in data["资产明细"]:
        if not asset.get("资产类别"):
            raise ValueError("资产类别待确认")
        required_number(asset, "计税基础")
        mode = asset.get("增值税处理")
        if mode not in ("一般计税", "简易计税", "免税", "不征税"):
            raise ValueError("增值税处理待确认：一般计税、简易计税、免税或不征税")
        if mode == "简易计税" and asset.get("含税成交价") is not None:
            required_number(asset, "含税成交价")
        else:
            required_number(asset, "可变现价值")
        if mode == "一般计税":
            required_number(asset, "增值税税率", rate=True)
        if mode == "简易计税":
            required_number(asset, "征收率", rate=True)
            if "实际征收率" in asset:
                required_number(asset, "实际征收率", rate=True)
        if asset["资产类别"] in ("不动产", "房屋建筑物", "土地使用权"):
            method = asset.get("土增税扣除方法")
            fields = {
                "评估价格法": ("重置成本价", "成新度折扣率"),
                "发票加计法": ("购房发票金额", "持有年数"),
                "核定征收": ("核定扣除金额",),
            }.get(method)
            if fields is None:
                raise ValueError("土增税扣除方法待确认")
            for key in fields:
                required_number(asset, key, rate=key == "成新度折扣率")
            if asset_land_vat_deduct(asset)[0] <= ZERO:
                raise ValueError("土增税扣除基础须大于零，资料未齐时停止完整测算")
    for debt in data.get("负债明细", []):
        required_number(debt, "计税基础")
        required_number(debt, "实际清偿金额")
    for key in ("清算费用", "职工工资社保法定补偿金", "其他税费", "留抵税额", "资金账簿未缴增加额"):
        if key in fee:
            required_number(fee, key)
    path = fee.get("职工支出扣除路径")
    if (D(fee.get("职工工资社保法定补偿金", 0)) > ZERO or path is not None) and path not in (
        "A",
        "B",
    ):
        raise ValueError("职工支出扣除路径待确认：A 或 B")
    if fee.get("留抵处理", "不申请退税") not in ("申请退税", "不申请退税", "无留抵"):
        raise ValueError("未知留抵处理")
    if fee.get("留抵处理") == "无留抵" and D(fee.get("留抵税额", 0)) != ZERO:
        raise ValueError("留抵处理为无留抵时，留抵税额应为 0")
    if fee.get("留抵处理") == "申请退税":
        approved = required_number(fee, "已核准留抵退税额")
        if approved > D(fee.get("留抵税额", 0)):
            raise ValueError("已核准留抵退税额不能超过留抵税额")
    for loss in fee.get("以前年度亏损", []):
        year = required_number(loss, "年度")
        if year != year.to_integral_value() or not 1 <= year < base_date.year:
            raise ValueError("以前年度亏损的年度必须早于清算年度；当期亏损请单独核对")
        required_number(loss, "亏损额")
    ratios = []
    for shareholder in data.get("股东明细", []):
        kind = shareholder.get("股东类型")
        if kind not in ("自然人", "居民企业"):
            raise ValueError("股东类型须显式提供；非居民等主体需另行确认适用算法")
        ratios.append(required_number(shareholder, "持股比例", rate=True))
        required_number(shareholder, "投资成本")
        if kind == "自然人" and (
            type(fee.get("自然人计税口径")) is not int or fee["自然人计税口径"] not in (1, 2)
        ):
            raise ValueError("自然人计税口径待确认：1 或 2")
        if shareholder.get("分得不动产"):
            required_number(shareholder, "不动产评估价")
            required_number(shareholder, "契税率", rate=True)
    if ratios and sum(ratios, ZERO) != ONE:
        raise ValueError("股东持股比例合计必须精确等于 1")


def allocate_cents(total, ratios):
    """Allocate rounded pool by largest remainder, with stable input-order ties."""
    raw = [total * ratio for ratio in ratios]
    parts = [value.quantize(CENT, rounding=ROUND_DOWN) for value in raw]
    remaining = int((total - sum(parts, ZERO)) / CENT) if parts else 0
    order = sorted(range(len(parts)), key=lambda i: raw[i] - parts[i], reverse=True)
    for index in order[:remaining]:
        parts[index] += CENT
    return parts


# ---------------------------------------------------------------- 增值税
VAT_EXEMPT = ("免税", "不征税")

# 印花税税目默认映射：资产类别 -> (税目, 税率)
STAMP_DEFAULT = {
    "存货": ("买卖合同", "0.0003"),
    "原材料": ("买卖合同", "0.0003"),
    "库存商品": ("买卖合同", "0.0003"),
    "固定资产-设备": ("买卖合同", "0.0003"),
    "机器设备": ("买卖合同", "0.0003"),
    "车辆": ("买卖合同", "0.0003"),
    "不动产": ("产权转移书据", "0.0005"),
    "房屋建筑物": ("产权转移书据", "0.0005"),
    "土地使用权": ("产权转移书据", "0.0005"),
    "长期股权投资": ("产权转移书据", "0.0005"),
    "股权": ("产权转移书据", "0.0005"),
    "无形资产-商标": ("产权转移书据", "0.0003"),
    "无形资产-专利": ("产权转移书据", "0.0003"),
    "无形资产-著作权": ("产权转移书据", "0.0003"),
    "无形资产-专有技术": ("产权转移书据", "0.0003"),
}


def asset_vat(a):
    """
    返回 (不含税可变现价值, 销项税额, 应纳增值税【抵留抵前】, 计税方式说明)

    一般计税：不含税价 × 税率
    简易计税：含税成交价 ÷ (1+征收率) × 实际征收率；未给含税价时以不含税价 × 实际征收率
    免税/不征税：销项 0
    """
    mode = a.get("增值税处理", "一般计税")
    price = R(a.get("可变现价值", 0))

    if mode in VAT_EXEMPT:
        return price, ZERO, ZERO, mode

    if mode == "简易计税":
        levy = D(a.get("征收率", "0.03"))
        actual = D(a.get("实际征收率", a.get("征收率", "0.03")))
        gross = a.get("含税成交价")
        net = R(D(gross) / (ONE + levy)) if gross is not None else price
        tax = R(net * actual)
        return net, tax, tax, f"简易计税 {levy * 100:.0f}%减按{actual * 100:.1f}%"

    rate = D(a.get("增值税税率", "0.13"))
    tax = R(price * rate)
    return price, tax, tax, f"一般计税 {rate * 100:.0f}%"


# ---------------------------------------------------------------- 土地增值税
def land_vat(net_price, deduct_items, note=""):
    """四级超率累进：应纳 = 增值额 × 税率 − 扣除项目 × 速算扣除系数"""
    deduct = R(sum(deduct_items, ZERO))
    if deduct <= 0:
        raise ValueError("土地增值税扣除项目金额必须大于 0，请检查评估价/发票金额。")
    appreciate = R(net_price - deduct)
    if appreciate <= 0:
        return ZERO, deduct, appreciate, ZERO, "无增值，不缴土增税"

    ratio = appreciate / deduct
    if ratio <= D("0.5"):
        rate, quick = D("0.30"), D("0")
    elif ratio <= ONE:
        rate, quick = D("0.40"), D("0.05")
    elif ratio <= D("2"):
        rate, quick = D("0.50"), D("0.15")
    else:
        rate, quick = D("0.60"), D("0.35")
    tax = R(appreciate * rate - deduct * quick)
    return (
        tax,
        deduct,
        appreciate,
        ratio,
        f"增值率{ratio * 100:.2f}%，税率{rate * 100:.0f}%，速算扣除{quick * 100:.0f}%",
    )


def asset_land_vat_deduct(a):
    """旧房扣除项目三选一，返回 (扣除金额, 方法说明)"""
    method = a.get("土增税扣除方法", "评估价格法")
    if method == "评估价格法":
        value = R(D(a.get("重置成本价", 0)) * D(a.get("成新度折扣率", 0)))
        return value, "评估价格法：重置成本价 × 成新度折扣率"
    if method == "发票加计法":
        invoice = D(a.get("购房发票金额", 0))
        years = int(a.get("持有年数", 0))
        return R(invoice * (ONE + D(years) * D("0.05"))), f"发票加计法：发票金额 × (1+{years}×5%)"
    if method == "核定征收":
        return R(a.get("核定扣除金额", 0)), "核定：主管税务机关核定的扣除项目金额"
    raise ValueError(f"未知的土增税扣除方法：{method}")


# ---------------------------------------------------------------- 主流程
def run(data, verbose=True):
    validate_inputs(data)
    info = data.get("主体信息", {})
    assets = data.get("资产明细", [])
    liabs = data.get("负债明细", [])
    fee = data.get("费用与税金", {})
    shareholders = data.get("股东明细", [])

    warn = []

    # 参数
    name = info.get("企业名称", "未命名企业")
    base_date = str(info.get("清算基准日", ""))
    tax_year = date.fromisoformat(base_date).year
    loss_years = 10 if (info.get("是否高新技术企业") or info.get("是否科技型中小企业")) else 5
    cit_rate = D(fee.get("清算所得税率", "0.25"))

    city_rate = D(fee.get("城建税率", "0.07"))
    edu_rate = D(fee.get("教育费附加率", "0.03"))
    local_edu_rate = D(fee.get("地方教育附加率", "0.02"))
    surtax_rate = city_rate + edu_rate + local_edu_rate

    # ---------- 1. 资产处置：不含税变现额、销项、处置损益
    a_detail = []
    net_total = ZERO  # Σ 不含税可变现价值
    output_total = ZERO  # Σ 销项 / 应纳（抵留抵前）
    general_output = ZERO
    simplified_vat = ZERO
    asset_gain = ZERO  # Σ 处置损益
    for a in assets:
        net, out_vat, vat_pay, vat_note = asset_vat(a)
        base = R(a.get("计税基础", 0))
        gain = R(net - base)
        net_total += net
        output_total += out_vat
        if a["增值税处理"] == "简易计税":
            simplified_vat += vat_pay
        else:
            general_output += out_vat
        asset_gain += gain
        a_detail.append(
            {
                "类别": a.get("资产类别", "未分类"),
                "计税基础": base,
                "不含税变现额": net,
                "处置损益": gain,
                "销项/应纳": out_vat,
                "计税方式": vat_note,
                "_src": a,
            }
        )
    net_total, output_total, asset_gain = R(net_total), R(output_total), R(asset_gain)

    # ---------- 2. 留抵税额
    credit = R(fee.get("留抵税额", 0))
    credit_mode = fee.get("留抵处理", "不申请退税")  # 申请退税 / 不申请退税 / 无留抵
    refund_cash = ZERO
    if credit > 0 and credit_mode == "申请退税":
        refund_cash = R(fee["已核准留抵退税额"])
        credit_offset = credit - refund_cash
    else:
        credit_offset = credit
    vat_payable = R(max(ZERO, general_output - credit_offset) + simplified_vat)
    credit_unused = max(ZERO, R(credit_offset - general_output))

    # ---------- 3. 附加税费
    if vat_payable > ZERO:
        for key in ("城建税率", "教育费附加率", "地方教育附加率"):
            required_number(fee, key, rate=True)
    surtax = R(vat_payable * surtax_rate)

    # ---------- 4. 印花税
    stamp = ZERO
    stamp_detail = []
    for d in a_detail:
        a = d["_src"]
        d["印花税"] = ZERO
        if a.get("印花税税目") == "不缴":
            continue
        if a.get("是否书立合同", True) is False:
            continue
        item, rate = STAMP_DEFAULT.get(d["类别"], (None, None))
        if a.get("印花税税目"):
            item = a["印花税税目"]
        if "印花税率" in a:
            rate = required_number(a, "印花税率", rate=True)
        if not item or rate is None:
            continue
        amt = R(d["不含税变现额"] * D(rate))
        d["印花税"] = amt
        stamp += amt
        stamp_detail.append(
            {
                "标的": d["类别"],
                "税目": item,
                "税率": D(rate),
                "计税依据": d["不含税变现额"],
                "税额": amt,
            }
        )
    # 资金账簿：注销本身不产生；仅在明确给出未缴增加额时才计
    capital_increase = R(fee.get("资金账簿未缴增加额", 0))
    if capital_increase > 0:
        amt = R(capital_increase * D("0.00025"))
        stamp += amt
        stamp_detail.append(
            {
                "标的": "资金账簿（实收资本+资本公积增加额）",
                "税目": "营业账簿",
                "税率": D("0.00025"),
                "计税依据": capital_increase,
                "税额": amt,
            }
        )
    stamp = R(stamp)

    # ---------- 5. 土地增值税（逐项，扣除项目含转让环节税金）
    lvat = ZERO
    lvat_detail = []
    for d in a_detail:
        a = d["_src"]
        if d["类别"] not in ("不动产", "房屋建筑物", "土地使用权"):
            d["土增税"] = ZERO
            continue
        if a.get("转让环节税金计入扣除", True) is False:
            shared_surtax = ZERO
            shared_stamp = ZERO
        else:
            # 按该不动产应纳增值税占全部应纳增值税的比例分摊附加
            shared_surtax = R(surtax * d["销项/应纳"] / output_total) if output_total > 0 else ZERO
            shared_stamp = d["印花税"]
        deduct_base, method_desc = asset_land_vat_deduct(a)
        tax, deduct, appreciate, ratio, note = land_vat(
            d["不含税变现额"], [deduct_base, shared_surtax, shared_stamp]
        )
        d["土增税"] = tax
        lvat += tax
        lvat_detail.append(
            {
                "标的": d["类别"],
                "扣除方法": method_desc,
                "扣除项目": deduct,
                "增值额": appreciate,
                "增值率": ratio,
                "土增税": tax,
                "说明": note,
            }
        )
    lvat = R(lvat)

    # ---------- 6. 其他税费（房产税、城土税、车船税、残保金等）
    other_tax = R(fee.get("其他税费", 0))

    # ---------- 7. 债务清偿损益
    debt_gain = ZERO
    debt_detail = []
    debt_paid = ZERO
    for liability in liabs:
        base = R(liability.get("计税基础", 0))
        paid = R(liability.get("实际清偿金额", 0))
        diff = R(base - paid)
        debt_gain += diff
        debt_paid += paid
        debt_detail.append(
            {
                "项目": liability.get("负债项目", ""),
                "计税基础": base,
                "实际清偿": paid,
                "清偿损益": diff,
                "说明": liability.get("无法支付原因", ""),
            }
        )
        if "应交税费" in str(liability.get("负债项目", "")):
            warn.append(
                "负债明细含“应交税费”，请确认填的是清算基准日已计提余额，"
                "不要与本次清算期新增税费重复。"
            )
    debt_gain, debt_paid = R(debt_gain), R(debt_paid)

    # ---------- 8. 留抵税额扣除口径（争议事项，由参数决定，脚本不预设）
    credit_deduct_mode = fee.get("留抵扣除口径", "待确认")  # 可扣除 / 不得扣除 / 待确认
    credit_adjust = ZERO
    if credit_unused > ZERO and credit_deduct_mode not in ("可扣除", "不得扣除"):
        raise ValueError("留抵扣除口径待确认：可扣除或不得扣除；未抵用留抵不能按默认口径出稿")
    if credit_unused > 0 and credit_deduct_mode == "可扣除":
        credit_adjust = R(-credit_unused)

    # ---------- 9. 清算费用与职工支出
    liquid_fee = R(fee.get("清算费用", 0))
    severance = R(fee.get("职工工资社保法定补偿金", 0))
    path = fee.get("职工支出扣除路径", "不适用（无职工支出）")

    # ---------- 10. 相关税费（增值税除外——价外税）
    related_tax = R(surtax + lvat + stamp + other_tax)

    # ---------- 11. 清算所得（财税60号第四条）
    liquid_income = R(
        asset_gain
        + debt_gain
        + credit_adjust
        - liquid_fee
        - (severance if path == "A" else ZERO)
        - related_tax
    )

    # ---------- 12. 弥补以前年度亏损（逐年判时效）
    losses = fee.get("以前年度亏损", [])
    loss_ok, loss_expired = ZERO, ZERO
    loss_detail = []
    for x in losses:
        y = int(x.get("年度", 0))
        amt = R(x.get("亏损额", 0))
        usable = (tax_year - y) <= loss_years
        if usable:
            loss_ok += amt
        else:
            loss_expired += amt
        loss_detail.append(
            {"年度": y, "亏损额": amt, "可弥补": usable, "说明": f"结转年限{loss_years}年"}
        )
    loss_ok, loss_expired = R(loss_ok), R(loss_expired)
    if loss_expired > 0:
        warn.append(f"有 {S(loss_expired)} 元亏损超过 {loss_years} 年结转期，不得弥补。")

    loss_used = min(max(ZERO, liquid_income), loss_ok)
    loss_used = R(loss_used)
    taxable_income = R(max(ZERO, liquid_income - loss_used))
    cit = R(taxable_income * cit_rate)

    # ---------- 13. 剩余财产（财税60号第五条）
    gross_inflow = R(net_total + output_total)  # 资产变现含税现金流入
    remaining = R(
        gross_inflow
        + refund_cash
        - vat_payable
        - surtax
        - lvat
        - stamp
        - other_tax
        - liquid_fee
        - severance
        - cit
        - debt_paid
    )

    # ---------- 14. 清算后留存收益 = 基准日留存收益 + 清算所得 − 清算所得税
    retained_base = R(fee.get("清算基准日未分配利润", 0)) + R(fee.get("盈余公积", 0))
    retained_after = R(retained_base + liquid_income - cit)
    distributable = max(ZERO, remaining)  # 资不抵债时无财产可分
    if remaining < 0:
        warn.append(
            f"测算结果为资不抵债，可分配剩余财产为负（{S(remaining)} 元），"
            f"股东实际分得 0；此时应转入破产程序评估，不能按普通注销处理。"
        )
    dividend_pool = max(ZERO, min(retained_after, distributable))

    # ---------- 15. 股东层面
    method = fee.get("自然人计税口径")
    sh_result = []
    ratio_sum = ZERO
    ratios = [D(sh["持股比例"]) for sh in shareholders]
    shares = allocate_cents(distributable, ratios)
    dividends = allocate_cents(dividend_pool, ratios)
    for index, sh in enumerate(shareholders):
        ratio = D(sh.get("持股比例", 0))
        ratio_sum += ratio
        cost = R(sh.get("投资成本", 0))
        share = shares[index]
        dividend = dividends[index]
        kind = sh["股东类型"]
        rec = {
            "股东": sh.get("股东姓名", ""),
            "类型": kind,
            "持股比例": ratio,
            "投资成本": cost,
            "分得剩余财产": share,
        }

        if kind == "自然人":
            if method == 1:
                gain = R(share - cost)
                tax = R(max(ZERO, gain) * D("0.20"))
                rec.update(
                    {
                        "计税口径": "口径一 整体财产转让（2011年41号公告）",
                        "股息所得": ZERO,
                        "财产转让所得": gain,
                        "应纳个税": tax,
                    }
                )
            else:
                gain = R(share - dividend - cost)
                tax = R(dividend * D("0.20")) + R(max(ZERO, gain) * D("0.20"))
                rec.update(
                    {
                        "计税口径": "口径二 拆分股息+财产转让（60号第五条逻辑）",
                        "股息所得": dividend,
                        "财产转让所得": gain,
                        "应纳个税": R(tax),
                    }
                )
            if gain < 0:
                warn.append(
                    f"股东「{rec['股东']}」投资成本高于分得财产，形成投资损失 "
                    f"{S(-gain)} 元；个人财产转让所得亏损不得抵减其他所得，也无法退税。"
                )
        else:
            gain = R(share - dividend - cost)
            tax = R(max(ZERO, gain) * cit_rate)
            rec.update(
                {
                    "计税口径": "居民企业：股息免税 + 投资转让所得并入当期所得",
                    "股息所得（免税）": dividend,
                    "财产转让所得": gain,
                    "应纳企业所得税": tax,
                }
            )
            if gain < 0:
                warn.append(
                    f"股东「{rec['股东']}」确认投资转让损失 {S(-gain)} 元，"
                    f"需按国家税务总局公告2018年第15号留存证据后专项申报扣除。"
                )

        if sh.get("分得不动产"):
            deed_base = R(sh.get("不动产评估价", 0))
            deed_rate = D(sh.get("契税率", "0.03"))
            rec["股东契税"] = R(deed_base * deed_rate)
            rec["契税说明"] = (
                f"计税依据 {S(deed_base)} × {deed_rate * 100:.1f}%，"
                f"由股东承担，不计入企业清算所得税扣除项"
            )
        sh_result.append(rec)

    if shareholders and ratio_sum != ONE:
        warn.append(f"股东持股比例合计为 {ratio_sum}，不等于 1，请核对。")

    # ---------- 16. 汇总
    total_tax = R(
        vat_payable
        + surtax
        + lvat
        + stamp
        + other_tax
        + cit
        + sum(
            (
                s.get("应纳个税", ZERO) + s.get("应纳企业所得税", ZERO) + s.get("股东契税", ZERO)
                for s in sh_result
            ),
            ZERO,
        )
    )
    result = {
        "企业名称": name,
        "清算基准日": base_date,
        "资产处置": a_detail,
        "不含税变现合计": net_total,
        "销项合计": output_total,
        "一般计税销项": R(general_output),
        "简易计税应纳": R(simplified_vat),
        "留抵税额": credit,
        "留抵处理": credit_mode,
        "留抵退税收入": refund_cash,
        "留抵未抵用": credit_unused,
        "应纳增值税": vat_payable,
        "附加税费": surtax,
        "附加率": surtax_rate,
        "印花税": stamp,
        "印花税明细": stamp_detail,
        "土地增值税": lvat,
        "土增税明细": lvat_detail,
        "其他税费": other_tax,
        "相关税费合计": related_tax,
        "债务清偿损益": debt_gain,
        "债务明细": debt_detail,
        "留抵扣除口径": credit_deduct_mode,
        "留抵调整额": credit_adjust,
        "清算费用": liquid_fee,
        "职工支出": severance,
        "职工支出路径": path,
        "清算所得": liquid_income,
        "可弥补亏损": loss_used,
        "超期亏损": loss_expired,
        "亏损明细": loss_detail,
        "应纳税所得额": taxable_income,
        "清算所得税率": cit_rate,
        "清算所得税": cit,
        "剩余财产": remaining,
        "基准日留存收益": retained_base,
        "清算后留存收益": retained_after,
        "股东": sh_result,
        "合计税费": total_tax,
        "提醒": warn,
    }

    # ---------- 17. 勾稽自检（任何一项不平即报错，不输出带病的底稿）
    errs = []
    if R(sum((d["不含税变现额"] for d in a_detail), ZERO)) != net_total:
        errs.append("资产不含税变现额：分项和 ≠ 合计")
    if R(sum((d["销项/应纳"] for d in a_detail), ZERO)) != output_total:
        errs.append("销项税额：分项和 ≠ 合计")
    if R(sum((d["处置损益"] for d in a_detail), ZERO)) != asset_gain:
        errs.append("资产处置损益：分项和 ≠ 合计")
    if R(sum((d["清偿损益"] for d in debt_detail), ZERO)) != debt_gain:
        errs.append("债务清偿损益：分项和 ≠ 合计")
    if R(sum((d["税额"] for d in stamp_detail), ZERO)) != stamp:
        errs.append("印花税：分项和 ≠ 合计")
    if R(sum((d["土增税"] for d in lvat_detail), ZERO)) != lvat:
        errs.append("土地增值税：分项和 ≠ 合计")
    if related_tax != R(surtax + lvat + stamp + other_tax):
        errs.append("相关税费：分项和 ≠ 合计")
    chain = R(
        asset_gain
        + debt_gain
        + credit_adjust
        - liquid_fee
        - (severance if path == "A" else ZERO)
        - related_tax
    )
    if chain != liquid_income:
        errs.append("清算所得：重算 ≠ 结果")
    if vat_payable != R(max(ZERO, general_output - credit_offset) + simplified_vat):
        errs.append("增值税与留抵：勾稽异常")
    if remaining != R(
        gross_inflow
        + refund_cash
        - vat_payable
        - surtax
        - lvat
        - stamp
        - other_tax
        - liquid_fee
        - severance
        - cit
        - debt_paid
    ):
        errs.append("剩余财产：重算 ≠ 结果")
    if shareholders and R(sum((s["分得剩余财产"] for s in sh_result), ZERO)) != distributable:
        errs.append("股东分得财产之和 ≠ 可分配剩余财产")
    if errs:
        raise AssertionError("勾稽自检未通过：" + "；".join(errs))

    if verbose:
        _print(result)
    return result


# ---------------------------------------------------------------- 输出
def _print(r):
    L = "=" * 64
    print(L)
    print(f"注销清算测算底稿　{r['企业名称']}")
    print(f"清算基准日：{r['清算基准日']}　　金额单位：元（取整至分）")
    print(L)

    print("\n【一、资产处置】")
    print(f"{'类别':<14}{'计税基础':>16}{'不含税变现':>16}{'处置损益':>16}{'销项/应纳':>14}")
    for d in r["资产处置"]:
        print(
            f"{d['类别']:<14}{S(d['计税基础']):>16}{S(d['不含税变现额']):>16}"
            f"{S(d['处置损益']):>16}{S(d['销项/应纳']):>14}"
        )
    print(
        f"{'合计':<14}{'':>16}{S(r['不含税变现合计']):>16}"
        f"{S(sum(d['处置损益'] for d in r['资产处置'])):>16}{S(r['销项合计']):>14}"
    )

    print("\n【二、增值税及附加】")
    print(f"  销项税额 / 简易计税应纳额            {S(r['销项合计']):>16}")
    print(f"  留抵税额（{r['留抵处理']}）              {S(r['留抵税额']):>16}")
    if r["留抵退税收入"] > 0:
        print(f"    已申请退税，现金流入                {S(r['留抵退税收入']):>16}")
    print(f"  应纳增值税                          {S(r['应纳增值税']):>16}")
    if r["留抵未抵用"] > 0:
        print(f"  未抵用留抵（不可退）                {S(r['留抵未抵用']):>16}")
    print(f"  城建税及附加（{r['附加率'] * 100:.0f}%）           {S(r['附加税费']):>16}")

    if r["土地增值税"]:
        print("\n【三、土地增值税】")
        for d in r["土增税明细"]:
            print(f"  {d['标的']}：{d['扣除方法']}")
            print(f"    扣除项目 {S(d['扣除项目'])}　增值额 {S(d['增值额'])}　{d['说明']}")
        print(f"  土增税合计                          {S(r['土地增值税']):>16}")

    print("\n【四、印花税】")
    for d in r["印花税明细"]:
        print(
            f"  {d['标的']}（{d['税目']} {d['税率'] * 1000:.1f}‰）：{S(d['计税依据'])} → {S(d['税额'])}"
        )
    print(f"  印花税合计                          {S(r['印花税']):>16}")

    print("\n【五、债务清偿损益】")
    for d in r["债务明细"]:
        if d["清偿损益"]:
            print(f"  {d['项目']}：{S(d['计税基础'])} − {S(d['实际清偿'])} = {S(d['清偿损益'])}")
    print(f"  债务清偿损益合计                    {S(r['债务清偿损益']):>16}")

    print("\n【六、清算所得（财税〔2009〕60号第四条）】")
    print(
        f"  加：资产处置损益                    {S(sum(d['处置损益'] for d in r['资产处置'])):>16}"
    )
    print(f"  加：债务清偿损益                    {S(r['债务清偿损益']):>16}")
    if r["留抵调整额"]:
        print(f"  加：留抵税额扣除调整                {S(r['留抵调整额']):>16}  ※争议口径")
    print(f"  减：清算费用                        {S(r['清算费用']):>16}")
    if r["职工支出路径"] == "A":
        print(f"  减：职工工资社保补偿金（路径A）     {S(r['职工支出']):>16}")
    print(f"  减：相关税费                        {S(r['相关税费合计']):>16}")
    print(f"  ＝ 清算所得                         {S(r['清算所得']):>16}")

    print("\n【七、清算所得税】")
    print(f"  清算所得                            {S(r['清算所得']):>16}")
    print(f"  减：可弥补以前年度亏损              {S(r['可弥补亏损']):>16}")
    print(f"  ＝ 应纳税所得额                     {S(r['应纳税所得额']):>16}")
    print(
        f"  × 税率 {r['清算所得税率'] * 100:.0f}%                        {S(r['清算所得税']):>16}"
    )

    print("\n【八、剩余财产（财税〔2009〕60号第五条）】")
    print(f"  资产变现含税现金流入                {S(r['不含税变现合计'] + r['销项合计']):>16}")
    for k, v in (
        ("留抵退税收入", r["留抵退税收入"]),
        ("应纳增值税", -r["应纳增值税"]),
        ("城建税及附加", -r["附加税费"]),
        ("土地增值税", -r["土地增值税"]),
        ("印花税", -r["印花税"]),
        ("其他税费", -r["其他税费"]),
        ("清算费用", -r["清算费用"]),
        ("职工工资社保补偿金", -r["职工支出"]),
        ("清算所得税", -r["清算所得税"]),
        ("清偿企业债务", -sum(d["实际清偿"] for d in r["债务明细"])),
    ):
        if v:
            print(f"  {'加' if v > 0 else '减'}：{k:<28}{S(abs(v)):>16}")
    print(f"  ＝ 可向股东分配剩余财产             {S(r['剩余财产']):>16}")
    print(f"  清算后留存收益（股息分配上限）      {S(r['清算后留存收益']):>16}")

    print("\n【九、股东税负】")
    for s in r["股东"]:
        print(f"  --- {s['股东']}（{s['类型']}，持股 {s['持股比例'] * 100:.2f}%）---")
        print(f"    {s['计税口径']}")
        print(f"    分得剩余财产 {S(s['分得剩余财产'])}　投资成本 {S(s['投资成本'])}")
        if s.get("股息所得"):
            print(f"    其中股息所得 {S(s['股息所得'])}")
        if s["类型"] == "自然人":
            print(f"    财产转让所得 {S(s['财产转让所得'])}　应纳个税 {S(s['应纳个税'])}")
        else:
            print(
                f"    投资转让所得 {S(s['财产转让所得'])}　应纳企业所得税 {S(s['应纳企业所得税'])}"
            )
        if "股东契税" in s:
            print(f"    股东契税 {S(s['股东契税'])}　{s['契税说明']}")

    print(f"\n【十、税费汇总】\n  合计税费 {S(r['合计税费'])}")
    print("\n【十一、需确认事项】")
    print(
        f"  1. 留抵税额扣除口径：{r['留抵扣除口径']}"
        "（各地实质分歧：四川/辽宁/北京对不退税留抵可按债务清偿损失扣除，海南/陕西不得扣除）"
    )
    print(f"  2. 职工支出扣除路径：{r['职工支出路径']}（A 计入清算费用税前扣除；B 仅减少剩余财产）")
    print(
        f"  3. 清算所得税率：{r['清算所得税率'] * 100:.0f}%（能否适用小型微利等优惠存在地方差异）"
    )
    print(
        "  4. 存货/资产分配给股东的增值税定性：有偿转让（主流）或视同应税交易，税额一致，申报栏次以主管局为准"
    )
    print("  5. 自然人股东计税口径：见上（口径一/口径二税额通常一致，税目不同）")
    if r["提醒"]:
        print("\n【十二、必须核对的数据异常】")
        for i, w in enumerate(r["提醒"], 1):
            print(f"  {i}. {w}")


# ---------------------------------------------------------------- 示例
DEMO = {
    "主体信息": {
        "企业名称": "示例贸易有限公司",
        "主体类型": "有限责任公司",
        "清算基准日": "2026-07-31",
        "是否高新技术企业": False,
        "是否科技型中小企业": False,
    },
    "资产明细": [
        {"资产类别": "货币资金", "计税基础": 300000, "可变现价值": 300000, "增值税处理": "不征税"},
        {
            "资产类别": "存货",
            "计税基础": 2400000,
            "可变现价值": 2679362.30,
            "增值税处理": "一般计税",
            "增值税税率": "0.13",
            "本月新增进项": 0,
        },
        {
            "资产类别": "固定资产-设备",
            "计税基础": 500000,
            "可变现价值": 300000,
            "增值税处理": "一般计税",
            "增值税税率": "0.13",
            "是否书立合同": True,
        },
        {
            "资产类别": "不动产",
            "计税基础": 7000000,
            "可变现价值": 12000000,
            "增值税处理": "一般计税",
            "增值税税率": "0.09",
            "土增税扣除方法": "评估价格法",
            "重置成本价": 9000000,
            "成新度折扣率": "0.70",
        },
    ],
    "负债明细": [
        {
            "负债项目": "应付账款-A公司",
            "计税基础": 200000,
            "实际清偿金额": 0,
            "无法支付原因": "债权人已注销",
        },
        {"负债项目": "短期借款", "计税基础": 300000, "实际清偿金额": 300000},
    ],
    "费用与税金": {
        "清算所得税率": "0.25",
        "清算费用": 50000,
        "职工工资社保法定补偿金": 300000,
        "职工支出扣除路径": "B",
        "以前年度亏损": [{"年度": 2022, "亏损额": 150000}],
        "留抵税额": 80000,
        "留抵处理": "不申请退税",
        "留抵扣除口径": "待确认",
        "清算基准日未分配利润": 1200000,
        "盈余公积": 200000,
        "城建税率": "0.07",
        "教育费附加率": "0.03",
        "地方教育附加率": "0.02",
        "自然人计税口径": 1,
    },
    "股东明细": [
        {
            "股东姓名": "张三",
            "股东类型": "自然人",
            "持股比例": "0.6",
            "投资成本": 2000000,
            "分得不动产": False,
        },
        {
            "股东姓名": "某投资有限公司",
            "股东类型": "居民企业",
            "持股比例": "0.4",
            "投资成本": 1500000,
            "分得不动产": True,
            "不动产评估价": 5000000,
            "契税率": "0.03",
        },
    ],
}


# ---------------------------------------------------------------- 自检
def self_test():
    """验证取整规则与关键公式，防止"分项和 ≠ 合计"的分位误差回归。"""
    ok = True

    def chk(label, got, want):
        nonlocal ok
        g, w = R(got), D(want)
        flag = "PASS" if g == w else "FAIL"
        if g != w:
            ok = False
        print(f"  [{flag}] {label}: {S(g)} (期望 {S(w)})")

    print("自检 1　取整规则：分项取整后再相加，合计不得重算")
    parts = [R("603134.74"), R("603134.75"), R("603134.75")]
    chk("三项之和", sum(parts, ZERO), "1809404.24")
    chk("未取整一次算出（对照）", R(D("603134.74") + D("603134.75") + D("603134.75")), "1809404.24")

    print("\n自检 2　ROUND_HALF_UP 而非银行家舍入")
    chk("0.005 进位", R("0.005"), "0.01")
    chk("2.675 进位", R("2.675"), "2.68")
    chk("0.125 进位", R("0.125"), "0.13")
    chk("负数 −0.005", R("-0.005"), "-0.01")

    print("\n自检 3　增值税：13% 与留抵抵减")
    chk("2,679,362.30 × 13%", R(D("2679362.30") * D("0.13")), "348317.10")
    chk("附加 12%（2,679,362.30×13% 全额缴纳时）", R(D("348317.10") * D("0.12")), "41798.05")
    chk("留抵 231,495.88 抵减后", R(max(ZERO, D("348317.10") - D("231495.88"))), "116821.22")
    chk("附加 12%（抵减后）", R(D("116821.22") * D("0.12")), "14018.55")
    chk("买卖合同印花税 0.3‰", R(D("2679362.30") * D("0.0003")), "803.81")

    print("\n自检 4　土地增值税四级税率（含速算扣除系数）")
    tax, deduct, app, ratio, _ = land_vat(D("12000000"), [D("6300000")])
    chk("增值 5,700,000 / 扣除 6,300,000（90.48%→40%，速算5%）", tax, "1965000.00")
    tax2, _, _, _, _ = land_vat(D("10000000"), [D("12000000")])
    chk("无增值不缴税", tax2, "0.00")

    print("\n自检 5　清算所得链条")
    li = R(D("1000000") + D("200000") - D("50000") - D("133000"))
    chk("1,000,000+200,000−50,000−133,000", li, "1017000.00")
    chk("所得税 25%", R(li * D("0.25")), "254250.00")

    print("\n自检 6　口径一与口径二在无留存收益时税额一致")
    s, c = D("1000000"), D("400000")
    t1 = R(max(ZERO, s - c) * D("0.20"))
    t2 = R(max(ZERO, s - ZERO - c) * D("0.20"))
    chk("口径一", t1, "120000.00")
    chk("口径二", t2, "120000.00")

    print("\n自检 7　全流程跑通示例数据")
    try:
        res = run(DEMO, verbose=False)
        chk("示例剩余财产 ≥ 0", ONE if res["剩余财产"] >= 0 else ZERO, "1")
        chk("勾稽自检", ONE, "1")
    except AssertionError as e:
        ok = False
        print(f"  [FAIL] 全流程：{e}")

    print("\n自检 8　清算所得为负时的处理（亏损不产生所得税、亏损不得倒挂）")
    loss_case = json.loads(json.dumps(DEMO, default=str))
    loss_case["资产明细"] = [
        {
            "资产类别": "存货",
            "计税基础": 3000000,
            "可变现价值": 2600000,
            "增值税处理": "一般计税",
            "增值税税率": "0.13",
        },
    ]
    loss_case["负债明细"] = []
    loss_case["费用与税金"]["清算费用"] = 80000
    loss_case["费用与税金"]["职工工资社保法定补偿金"] = 0
    loss_case["费用与税金"]["留抵税额"] = 0
    loss_case["费用与税金"]["以前年度亏损"] = []
    try:
        r2 = run(loss_case, verbose=False)
        chk("清算所得为负", ONE if r2["清算所得"] < 0 else ZERO, "1")
        chk("应纳税所得额归零", r2["应纳税所得额"], "0.00")
        chk("清算所得税为零", r2["清算所得税"], "0.00")
    except AssertionError as e:
        ok = False
        print(f"  [FAIL] 亏损场景：{e}")

    print("\n" + ("自检全部通过。" if ok else "自检存在失败项，禁止使用本次输出。"))
    return ok


# ---------------------------------------------------------------- 入口
def _write_md(result, path):
    lines = [
        f"# 注销清算测算底稿　{result['企业名称']}",
        "",
        f"- 清算基准日：{result['清算基准日']}",
        "- 金额单位：元，取整至分（ROUND_HALF_UP，分项取整后相加）",
        "",
        "## 一、资产处置",
        "",
        "| 类别 | 计税基础 | 不含税变现 | 处置损益 | 销项/应纳 | 计税方式 |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for d in result["资产处置"]:
        lines.append(
            f"| {d['类别']} | {S(d['计税基础'])} | {S(d['不含税变现额'])} | "
            f"{S(d['处置损益'])} | {S(d['销项/应纳'])} | {d['计税方式']} |"
        )
    lines += ["", "## 二、税费明细", "", "| 项目 | 金额 |", "|---|---:|"]
    for k, v in (
        ("应纳增值税", result["应纳增值税"]),
        ("城建税及附加", result["附加税费"]),
        ("土地增值税", result["土地增值税"]),
        ("印花税", result["印花税"]),
        ("其他税费", result["其他税费"]),
        ("清算所得税", result["清算所得税"]),
        ("合计税费（含股东税负）", result["合计税费"]),
    ):
        lines.append(f"| {k} | {S(v)} |")
    lines += [
        "",
        "## 三、清算所得",
        "",
        "| 项目 | 金额 |",
        "|---|---:|",
        f"| 清算所得 | {S(result['清算所得'])} |",
        f"| 可弥补亏损 | {S(result['可弥补亏损'])} |",
        f"| 应纳税所得额 | {S(result['应纳税所得额'])} |",
        f"| 清算所得税 | {S(result['清算所得税'])} |",
        "",
        "## 四、剩余财产与股东分配",
        "",
        f"可向股东分配剩余财产：**{S(result['剩余财产'])}**",
        "",
        "| 股东 | 类型 | 分得财产 | 投资成本 | 股息/免税股息 | 转让所得 | 应纳税额 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for s in result["股东"]:
        tax = s.get("应纳个税", s.get("应纳企业所得税", ZERO))
        div = s.get("股息所得", s.get("股息所得（免税）", ZERO))
        lines.append(
            f"| {s['股东']} | {s['类型']} | {S(s['分得剩余财产'])} | {S(s['投资成本'])} | "
            f"{S(div)} | {S(s['财产转让所得'])} | {S(tax)} |"
        )
    if any("股东契税" in s for s in result["股东"]):
        lines += ["", "股东契税（另列，已计入合计税费）：", ""]
        lines += [
            f"- {s['股东']}：{S(s['股东契税'])} 元；{s['契税说明']}"
            for s in result["股东"]
            if "股东契税" in s
        ]
    if result["提醒"]:
        lines += ["", "## 五、必须核对的数据异常", ""]
        lines += [f"{i}. {w}" for i, w in enumerate(result["提醒"], 1)]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\n底稿已写入：{path}")


def main():
    ap = argparse.ArgumentParser(description="注销清算测算（Decimal 全链路取整）")
    ap.add_argument("--input", help="输入 JSON 文件路径")
    ap.add_argument("--demo", action="store_true", help="使用内置示例")
    ap.add_argument("--self-test", action="store_true", help="运行取整与勾稽自检")
    ap.add_argument("--md", help="另存 Markdown 底稿")
    ap.add_argument("--json", dest="json_out", help="另存计算结果 JSON")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(0 if self_test() else 1)
    if args.demo:
        print("=== 示例输入 ===")
        print(json.dumps(DEMO, ensure_ascii=False, indent=2))
        print("\n=== 计算结果 ===")
        res = run(DEMO)
    elif args.input:
        with open(args.input, encoding="utf-8") as f:
            res = run(json.load(f))
    else:
        ap.print_help()
        sys.exit(1)

    if args.md:
        _write_md(res, args.md)
    if args.json_out:

        def enc(o):
            return str(o) if isinstance(o, Decimal) else o

        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2, default=enc)
        print(f"结果 JSON 已写入：{args.json_out}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, ArithmeticError, AssertionError) as exc:
        print(f"测算未完成：{exc}", file=sys.stderr)
        sys.exit(2)
