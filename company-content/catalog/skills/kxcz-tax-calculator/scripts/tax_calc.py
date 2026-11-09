#!/usr/bin/env python3
"""税费计算-wuwen 计算引擎——数值唯一出口（铁律 1）。

用法：tax_calc.py <command> < input.json > output.json
命令：
  vat-output            一般纳税人单笔销项/价税分离
  vat-general-period    一般纳税人期间（销项汇总-进项，可选不得抵扣/转出，留抵）
  vat-small-scale       小规模单笔或期间（起征点判定 + 1% 减征/3% 全额）
  vat-export-rebate     出口免抵退税（财政部 税务总局公告2026年第11号·第五条公式）
  vat-retention-refund  留抵退税（财政部 税务总局公告2025年第7号·第七条三档公式）
  surtax                附加税费（城建税+教育费附加+地方教育附加，六税两费减半）
  cit-prepay            企税预缴（小微四条件 → 5% / 25%；高新 15% 择优）
  cit-annual            企税汇算清缴年度口径（应纳税所得额公式 + 小微/高新择优 + 已预缴结算）
  iit-cumulative-withholding  居民工资薪金累计预扣法（61号公告第六条）
  iit-classified-prepay       居民分类所得按次预扣/按次：劳务报酬/稿酬/特许权（61号第八条）+财产租赁/财产转让/利息股息红利/偶然所得（个税法第三条第三项+第六条第四至六项，20%比例税率）
  iit-annual-recon      综合所得年度汇算（个税法第六条第一项+税率表一，输出应退/补）
  stamp-duty            印花税（印花税法附表全表；六税两费减半不含证券交易）
  disability-fund       残保金（72号文第八条+8号公告分档）
  property-tax          房产税（从价1.2%余值扣除省级；从租12%；六税两费联动）
  land-use-tax          城镇土地使用税（暂行条例三/四/五条，省定必传，六税两费联动）
  vehicle-purchase-tax  车辆购置税（10% + 新能源减免 2026-2027 减半 ≤1.5万/辆）
  vehicle-vessel-tax    车船税（法定幅度校验+省定必传；挂车/拖船50%联动）
  consumption-tax       消费税（三种计税+受托加工组价+已纳税款扣除；税率必传，禁默认）
  land-vat              土地增值税（四级超率累进+速算扣除，普通标准住宅 20% 免征判定）
输入字段与输出 schema 见 SKILL.md。规则有效期硬校验（铁律 3）。
"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

RATES = json.loads((Path(__file__).parent / "rates.json").read_text(encoding="utf-8"))
CENT = Decimal("0.01")


def d(x):
    return Decimal(str(x))


def money(x):
    return d(x).quantize(CENT, rounding=ROUND_HALF_UP)


def num(x):
    return float(x)


def rule(path):
    node = RATES
    for key in path.split("."):
        node = node[key]
    return node


def check_valid(r, path, period_date):
    """过期规则禁用（铁律 3）。返回告警文案或 None。"""
    vu = r.get("valid_until", "permanent")
    if period_date and vu != "permanent" and period_date > vu:
        return f"规则 {path}（{r['doc_no']}·{r['article']}）已过有效期 valid_until={vu}，禁止按旧口径计算——需人工核实现行规则"
    return None


def basis_of(r):
    return {"doc_no": r["doc_no"], "article": r["article"]}


def err(msg, missing=None):
    return {"ok": False, "error": msg, "missing": missing or []}


def split_tax(amount, rate):
    """含税→不含税+税额。金额按精确值算税后再取两位（四舍五入）。"""
    net = d(amount) / (1 + d(rate))
    return net, money(net * d(rate))


# ---------------------------------------------------------------- commands

def cmd_vat_output(inp):
    for field in ("amount", "category"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    category = inp["category"]
    if category not in rule("vat.general_rates"):
        return err(f"category 须为 {sorted(rule('vat.general_rates'))} 之一，拿到「{category}」", ["category"])
    r = rule(f"vat.general_rates.{category}")
    warn = check_valid(r, f"vat.general_rates.{category}", inp.get("period_date"))
    if warn:
        return err(warn)
    tax_included = inp.get("tax_included", True)
    amount = d(inp["amount"])
    rate = d(r["value"])
    basis = [basis_of(r)]
    warnings = []

    # 跨境零税率13类校验（实施条例第九条）
    if category == "zero":
        cb_type = inp.get("cross_border_service_type")
        if not cb_type:
            return err("category=zero 时必须传 cross_border_service_type（实施条例第九条13类之一），禁止泛用零税率", ["cross_border_service_type"])
        cb_list = rule("vat.zero_rate_cross_border_categories")
        if cb_type not in cb_list:
            return err(f"cross_border_service_type 须为 {cb_list} 之一（实施条例第九条列示13类）", ["cross_border_service_type"])
        basis.append(basis_of(rule("vat.zero_rate_cross_border_doc")))
        warnings.append("跨境零税率须配套出口退（免）税申报（增值税法第三十三条），具体办法见财政部 税务总局公告2026年第11号")

    # 差额征税：先扣除价款/费用，再以余额计算销售额
    allowance = inp.get("allowance")
    allowance_amount = Decimal("0")
    if allowance is not None:
        if not isinstance(allowance, dict):
            return err("allowance 须为 dict（{category: ..., amount: ..., voucher: ...}）", ["allowance"])
        acat = allowance.get("category")
        aamt = allowance.get("amount")
        avoucher = allowance.get("voucher", "")
        if acat is None or aamt is None:
            return err("allowance 必传 category 与 amount", ["allowance"])
        if acat not in rule("vat.allowance_categories"):
            return err(f"allowance.category 须为 {rule('vat.allowance_categories')} 之一（财政部 税务总局公告 2026 年销售额计算口径·第一条）", ["allowance"])
        if d(aamt) < 0:
            return err("allowance.amount 须 ≥0", ["allowance"])
        allowance_amount = d(aamt)
        basis.append(basis_of(rule("vat.allowance_sales_doc")))
        warnings.append(f"差额征税：按取得全部价款扣除{acat}价款 {num(money(allowance_amount))} 元后的余额计算销售额；扣除凭证「{avoucher}」须合法有效保存")
        # 特定类别的开票/抵扣规则（财政部 税务总局公告销售额口径·第一条·各款）
        if acat == "financial_instruments_transfer":
            warnings.append("金融商品转让不得开具增值税专用发票（销售额计算口径·第一条第一款）；负差结转下一纳税期相抵，年末负差不得跨年（一次性事项）")
        elif acat in ("passenger_station",):
            warnings.append("客运场站服务：支付给承运方的运费对应的进项税额不得从销项税额中抵扣（销售额计算口径·第一条第二款）")
        elif acat in ("air_ticket_agent_domestic", "air_ticket_agent_overseas"):
            warnings.append("航空运输销售代理：合法有效凭证为 IATA BSP 对账单/航空运输企业签收单据；境外航段代付境外单位以签收单据为凭证，税务机关有疑义可要求境外公证机构确认")
        elif acat == "visa_agent":
            warnings.append("签证代理：扣除支付给外交部和外国驻华使（领）馆的签证费/认证费，凭转付凭证")
        elif acat == "exam_service":
            warnings.append("考试服务：教育部教育考试院及直属单位代收境外考试费，凭境外结算凭证")

    # 5% 征收率通道（仅当 caller 显式 override 时启用，覆盖默认 rate）
    override_rate_5 = inp.get("apply_5pct_levy_rate", False)
    if override_rate_5:
        basis.append(basis_of(rule("vat.levy_rate_5pct_doc")))
        warnings.append("5%征收率通道：按适用场景判断（销售/出租不动产/劳务派遣差额等），按属地口径与文件原文确认")
        rate = d("0.05")

    # 免税通道（增值税法第二十四条9类）——税额0但保留含税/不含税分录能力
    exempt = inp.get("exempt", False)
    exempt_category = inp.get("exempt_category")
    if exempt:
        if not exempt_category:
            return err("exempt=True 时必须传 exempt_category（增值税法第二十四条9类之一）", ["exempt_category"])
        exempt_list = rule("vat.exempt_categories")
        if exempt_category not in exempt_list:
            return err(f"exempt_category 须为 {exempt_list} 之一（增值税法第二十四条9类细分）", ["exempt_category"])
        basis.append(basis_of(rule("vat.exempt_doc")))
        warnings.append(f"免税项目「{rule(f'vat.exempt_categories_label.{exempt_category}')}」——增值税法第二十四条第二款规定具体标准由国务院规定，涉具体范围判定（如'自产农产品'认定/医疗服务范围）走主管税务机关确认")

    effective_amount = amount - allowance_amount
    if effective_amount < 0:
        return err("allowance.amount 超过 amount，差额扣除后销售额为负，金额异常", ["allowance"])

    if tax_included:
        if rate == 0:
            net = effective_amount
            tax = Decimal("0")
        else:
            net, tax = split_tax(effective_amount, rate)
    else:
        net = effective_amount
        tax = money(net * rate)
    scheme = ("5pct_levy_rate" if override_rate_5 else
              "zero_rate_cross_border" if category == "zero" else
              "exempt_vat_law_24" if exempt else
              "allowance_after_deduction" if allowance else "general_rate")
    if exempt:
        tax = Decimal("0")
        if tax_included:
            net = effective_amount
    return {
        "ok": True,
        "result": {
            "amount_given": num(amount),
            "allowance_amount": num(money(allowance_amount)),
            "net_sales": num(money(net)),
            "tax_included": tax_included,
            "category": category,
            "rate": num(rate),
            "output_tax": num(tax),
            "scheme": scheme,
            "exempt": exempt,
            "exempt_category": exempt_category if exempt else None,
        },
        "basis": basis,
        "warnings": warnings,
    }


def cmd_vat_general_period(inp):
    if "output_amounts" not in inp:
        return err("缺少必填字段 output_amounts", ["output_amounts"])
    period_date = inp.get("period_date")
    total_output = Decimal("0")
    items = []
    basis = []
    for i, item in enumerate(inp["output_amounts"]):
        sub = cmd_vat_output({**item, "period_date": period_date})
        if not sub["ok"]:
            return err(f"output_amounts[{i}]: {sub['error']}")
        total_output += d(sub["result"]["output_tax"])
        items.append(sub["result"])
        for b in sub["basis"]:
            if b not in basis:
                basis.append(b)
    input_vat = d(inp.get("input_vat", 0))
    non_creditable = d(inp.get("input_vat_non_creditable", 0))
    if non_creditable < 0:
        return err("input_vat_non_creditable 须 ≥0", ["input_vat_non_creditable"])
    effective_input = max(input_vat - non_creditable, Decimal("0"))
    payable = total_output - effective_input
    retained = Decimal("0")
    if payable < 0:
        retained = -payable
        payable = Decimal("0")
    basis_extra = []
    warnings = []
    if non_creditable > 0:
        basis_extra = [basis_of(rule("vat.non_creditable_doc")),
                       basis_of(rule("vat.input_transfer_out_doc"))]
        warnings.append("非抵扣/转出进项对应增值税法第二十二条情形或实施条例第二十四条操作，由调用方按交易实质分类归集")
    if retained > 0:
        warnings.append("城建税计税依据应扣除期末留抵退税退还的增值税税额（城市维护建设税法第二条）")
    return {
        "ok": True,
        "result": {
            "items": items,
            "total_output_tax": num(money(total_output)),
            "input_vat": num(money(input_vat)),
            "input_vat_non_creditable": num(money(non_creditable)),
            "effective_input_vat": num(money(effective_input)),
            "payable": num(money(payable)),
            "retained_credit": num(money(retained)),
        },
        "basis": basis + basis_extra,
        "warnings": warnings,
    }


def cmd_vat_export_rebate(inp):
    """出口免抵退（财政部 税务总局公告2026年第11号·第五条）：不得免征和抵扣税额/免抵退税额/应退与免抵两段比较。

    调用方提供 levy_rate（征税率）、rebate_rate（退税率，按现行出口退税率文库）、fob_cny；
    免税购进原材料价（含保税料件组成价）可触发不得免征和抵扣税额抵减额及免抵退税额抵减额。
    退税率不得默认——查现行税则。
    """
    for field in ("domestic_output_tax", "input_vat", "export_fob_cny", "levy_rate", "rebate_rate"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    domestic = d(inp["domestic_output_tax"])
    input_vat = d(inp["input_vat"])
    fob = d(inp["export_fob_cny"])
    levy = d(inp["levy_rate"])
    rebate = d(inp["rebate_rate"])
    exempt_purchase = d(inp.get("exempt_purchase_materials_price", 0))
    period_date = inp.get("period_date")
    fd = rule("vat.export_rebate.formula_doc")
    warn = check_valid(fd, "vat.export_rebate.formula_doc", period_date)
    if warn:
        return err(warn)
    if levy < 0 or rebate < 0 or levy < rebate:
        return err("levy_rate 不得 < rebate_rate（出口退税率不得高于征税率）", ["levy_rate", "rebate_rate"])
    diff = levy - rebate
    # 不得免征和抵扣税额抵减额 = exempt_purchase × diff，封顶=fob×diff
    non_deductible_offset = exempt_purchase * diff
    cap_diff = fob * diff
    if non_deductible_offset > cap_diff:
        non_deductible_offset = cap_diff
    non_deductible = max(cap_diff - non_deductible_offset, Decimal("0"))
    # 应纳税额 = 内销销项 − (进项 − 不得免征和抵扣)
    payable = domestic - (input_vat - non_deductible)
    # 免抵退税额抵减额 = exempt_purchase × rebate（无封顶——公告条文未明示，按字面实施）
    rebate_offset = exempt_purchase * rebate
    rebate_quota = fob * rebate - rebate_offset
    if rebate_quota < 0:
        rebate_quota = Decimal("0")
    if payable >= 0:
        refund_due = Decimal("0")
        rebate_credit = rebate_quota
        retained = Decimal("0")
    else:
        retained = -payable
        if retained <= rebate_quota:
            refund_due = retained
            rebate_credit = rebate_quota - retained
        else:
            refund_due = rebate_quota
            rebate_credit = Decimal("0")
    basis = [basis_of(rule("vat.export_rebate.method_doc")), basis_of(fd)]
    return {
        "ok": True,
        "result": {
            "domestic_output_tax": num(money(domestic)),
            "input_vat": num(money(input_vat)),
            "export_fob_cny": num(money(fob)),
            "levy_rate": num(levy), "rebate_rate": num(rebate),
            "exempt_purchase_materials_price": num(money(exempt_purchase)),
            "non_deductible_offset_capped": num(money(non_deductible_offset)),
            "non_deductible_input_vat": num(money(non_deductible)),
            "payable_before_export": num(money(payable if payable >= 0 else Decimal("0"))),
            "retained_credit": num(money(retained)),
            "rebate_quota": num(money(rebate_quota)),
            "refund_due": num(money(refund_due)),
            "rebate_credit": num(money(rebate_credit)),
            "verdict": ("tax_payable" if payable >= 0 else
                        "refund_partial" if refund_due < rebate_quota else "refund_full"),
        },
        "basis": basis,
        "warnings": ["levy_rate 与 rebate_rate 必须由调用方查现行出口退税率文库提供（动态调整），引擎不默认（增值税法第三十三条+11号公告）",
                     "免抵税额是否并入附加税费计税依据，按属地口径确认（涉财税〔2005〕25号 [无来源·需人工核实]）",
                     "已纳消费税连续生产扣除（实施细则第七条）未接入本命令——涉及领用扣除由调用方归集"],
    }


def cmd_vat_retention_refund(inp):
    """留抵退税（财政部 税务总局公告2025年第7号·第七条三档公式）。

    调用方提供期末留抵税额、进项构成比例、policy_tier；
    资格条件（信用等级/行业/36个月合规）见公告第一条——资格判定不在引擎域内。
    """
    for field in ("retained_credit", "input_composition_ratio", "policy_tier"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    retained = d(inp["retained_credit"])
    ratio = d(inp["input_composition_ratio"])
    tier = inp["policy_tier"]
    period_date = inp.get("period_date")
    fd = rule("vat.retention_refund.formula_doc")
    warn = check_valid(fd, "vat.retention_refund.formula_doc", period_date)
    if warn:
        return err(warn)
    if retained < 0:
        return err("retained_credit 须 ≥0", ["retained_credit"])
    if not (Decimal("0") <= ratio <= Decimal("1")):
        return err("input_composition_ratio 须在 0-1 区间", ["input_composition_ratio"])
    if tier == "full":
        allowed = money(retained * ratio * Decimal("1"))
        formula_label = "期末留抵×进项构成比例×100%"
    elif tier == "incremental_60":
        if "incremental_base" not in inp:
            return err("tier=incremental_60 时须传 incremental_base（2025-7号第二条第二项·比较基期期末留抵）", ["incremental_base"])
        base = d(inp["incremental_base"])
        incremental = max(retained - base, Decimal("0"))
        allowed = money(incremental * ratio * d("0.6"))
        formula_label = "增量×进项构成比例×60%（2025-7号第二条第二项）"
    else:
        return err("policy_tier 须为 full / incremental_60；其他档位（如大额增量分档30%）不在本命令域内", ["policy_tier"])
    return {
        "ok": True,
        "result": {
            "retained_credit": num(money(retained)),
            "input_composition_ratio": num(ratio),
            "policy_tier": tier,
            "formula": formula_label,
            "allowed_refund": num(money(allowed)),
        },
        "basis": [basis_of(rule("vat.retention_refund.method_doc")), basis_of(fd)],
        "warnings": ["资格条件（信用A/B级/行业范围/36个月合规/未享即征即退等）见2025-7号公告第一条——资格判定不在引擎域内",
                     "取得退还留抵税额后若发现适用有误须在次月申报期结束前缴回（2025-7号第十条）",
                     "骗取留抵退税按税收征管法有关规定处理（2025-7号第十条）"],
    }


def cmd_vat_small_scale(inp):
    if "sales" not in inp:
        return err("缺少必填字段 sales", ["sales"])
    period = inp.get("period", "month")
    period_date = inp.get("period_date")
    threshold_key = {"month": "monthly", "quarter": "quarterly", "per_transaction": "per_transaction_daily"}.get(period)
    if threshold_key is None:
        return err("period 须为 month / quarter / per_transaction", ["period"])
    tr = rule(f"vat.threshold_small_scale.{threshold_key}")
    warn_t = check_valid(tr, f"vat.threshold_small_scale.{threshold_key}", period_date)
    if warn_t:
        return err(warn_t)
    rr = rule("vat.small_scale_relief")
    waive = bool(inp.get("waive_relief", False))
    warn_r = check_valid(rr, "vat.small_scale_relief", period_date) if not waive else None
    if not waive and warn_r:
        return err(warn_r)
    tax_included = inp.get("tax_included", True)
    sales = d(inp["sales"])
    applied_rate = d(rr["base_levy_rate"]) if waive else d(rr["value"])
    net = sales / (1 + applied_rate) if tax_included else sales
    threshold = d(tr["value"])
    if net < threshold:  # 未达到起征点→免征；达到→全额（增值税法第二十三条）
        return {
            "ok": True,
            "result": {
                "sales_given": num(sales), "tax_included": tax_included, "period": period,
                "net_sales": num(money(net)), "threshold": num(threshold),
                "verdict": "exempt_below_threshold", "applied_rate": 0.0, "tax": 0.0,
            },
            "basis": [basis_of(tr), {"doc_no": "中华人民共和国增值税法", "article": "第二十三条"}],
            "warnings": [],
        }
    tax = money(net * applied_rate)
    return {
        "ok": True,
        "result": {
            "sales_given": num(sales), "tax_included": tax_included, "period": period,
            "net_sales": num(money(net)), "threshold": num(threshold),
            "verdict": "full_tax_at_or_above_threshold",
            "applied_rate": num(applied_rate),
            "relief_waived": waive,
            "tax": num(tax),
        },
        "basis": [basis_of(tr), {"doc_no": "中华人民共和国增值税法", "article": "第二十三条"},
                  basis_of(rr)] if not waive else [basis_of(tr), {"doc_no": "中华人民共和国增值税法", "article": "第二十三条"},
                                                   {"doc_no": "中华人民共和国增值税法", "article": "第十一条"}],
        "warnings": [],
    }


def cmd_surtax(inp):
    for field in ("paid_vat", "location", "subject"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    location = inp["location"]
    subject = inp["subject"]
    if location not in rule("surtax.urban_construction.rates"):
        return err(f"location 须为 {sorted(rule('surtax.urban_construction.rates'))} 之一", ["location"])
    period_date = inp.get("period_date")
    red = rule("surtax.six_tax_two_fee_reduction")
    warn_red = check_valid(red, "surtax.six_tax_two_fee_reduction", period_date)
    if warn_red:
        return err(warn_red)
    half = subject in red["subjects"]
    paid_vat = d(inp["paid_vat"])
    uc = rule(f"surtax.urban_construction.rates.{location}")
    edu = rule("surtax.education_surcharge")
    ledu = rule("surtax.local_education_surcharge")
    factor = d(red["factor"]) if half else Decimal("1")

    def calc(r):
        return money(paid_vat * d(r["value"]) * factor)

    uc_t, edu_t, ledu_t = calc(uc), calc(edu), calc(ledu)
    return {
        "ok": True,
        "result": {
            "paid_vat_base": num(money(paid_vat)),
            "location": location,
            "subject": subject,
            "reduction_applied": half,
            "urban_construction": num(uc_t),
            "education_surcharge": num(edu_t),
            "local_education_surcharge": num(ledu_t),
            "total": num(uc_t + edu_t + ledu_t),
        },
        "basis": [b for b in [basis_of(uc), {"doc_no": "中华人民共和国城市维护建设税法", "article": "第二条"},
                              basis_of(edu), basis_of(ledu), basis_of(red) if half else None] if b is not None],
        "warnings": ["消费税未接入引擎：如主体另缴消费税，附加税费计税依据应并入其实缴额（城市维护建设税法第二条）"],
    }


def cmd_cit_prepay(inp):
    """企税预缴：小微判定（12号第五条三条件）→ 5% 或 25%。"""
    for field in ("actual_profit_cum", "employees_avg", "assets_avg"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    period_date = inp.get("period_date")
    smd = rule("cit.small_micro_definition")
    sm = rule("cit.small_micro")
    warn = check_valid(sm, "cit.small_micro", period_date)
    if warn:
        return err(warn)
    profit = d(inp["actual_profit_cum"])
    employees = d(inp["employees_avg"])
    assets = d(inp["assets_avg"])
    restricted = bool(inp.get("restricted_industry", False))
    conds = {
        "taxable_within_cap": profit <= d(smd["taxable_max"]),
        "employees_within_cap": employees <= d(smd["employees_max"]),
        "assets_within_cap": assets <= d(smd["assets_max"]),
        "industry_not_restricted": not restricted,
    }
    is_small_micro = all(conds.values())
    if is_small_micro:
        rate = d(sm["inclusion_factor"]) * d(sm["rate"])
        tax = money(profit * rate)
        applied = {"scheme": "small_micro_5pct", "rate": num(rate),
                   "formula": f"实际利润额×25%计入×20%税率（{sm['doc_no']}·{sm['article']}）"}
        basis = [basis_of(sm)]
    else:
        sr = rule("cit.standard_rate")
        tax = money(profit * d(sr["value"]))
        applied = {"scheme": "standard_25pct", "rate": num(sr["value"])}
        basis = [basis_of(sr)]
    failed = [k for k, v in conds.items() if not v]
    return {
        "ok": True,
        "result": {
            "actual_profit_cum": num(money(profit)),
            "small_micro_qualified": is_small_micro,
            "conditions": conds,
            "conditions_failed": failed,
            **applied,
            "tax": num(tax),
        },
        "basis": basis + [{"doc_no": "中华人民共和国企业所得税法", "article": "第五十四条"}],
        "warnings": ["小微判定以年度汇算清缴结果为准（12号公告第五条）；预缴口径为当期实际利润额（申报表规则，参考性）",
                     "优惠有效期至 2027-12-31，到期前请重核续期文件"],
    }


def cmd_cit_annual(inp):
    """企税汇算清缴年度口径：应纳税所得额=收入总额−不征税收入−免税收入−各项扣除−允许弥补的以前年度亏损（企税法第五条）。

    小微四条件（12号公告第五条）+ 高新 15%（企税法第二十八条第二款）择优；
    已预缴=预缴累计额 → 输出应补退税。
    调用方提供：annual 收入口径+各项扣除+亏损结转（≤5年，企税法第十八条）；研发加计扣除由调用方并入 deductions。
    """
    for field in ("income_total", "deductions", "employees_avg", "assets_avg"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    period_date = inp.get("period_date")
    smd = rule("cit.small_micro_definition")
    sm = rule("cit.small_micro")
    ht = rule("cit.high_tech_rate")
    af = rule("cit.annual_formula_doc")
    warn_sm = check_valid(sm, "cit.small_micro", period_date)
    if warn_sm:
        return err(warn_sm)
    income_total = d(inp["income_total"])
    non_taxable = d(inp.get("non_taxable_income", 0))
    exempt_income = d(inp.get("exempt_income", 0))
    deductions = d(inp["deductions"])
    loss_offset = d(inp.get("prior_loss_offset", 0))
    employees = d(inp["employees_avg"])
    assets = d(inp["assets_avg"])
    restricted = bool(inp.get("restricted_industry", False))
    high_tech = bool(inp.get("high_tech", False))
    already_prepaid = d(inp.get("already_prepaid", 0))
    if loss_offset < 0:
        return err("prior_loss_offset 须 ≥0", ["prior_loss_offset"])
    if loss_offset > 0:
        loss_max = d(inp.get("loss_years_used", 5))
        if loss_max > d(rule("cit.loss_carryforward.max_years")):
            return err(f"loss_years_used 不得 >{rule('cit.loss_carryforward.max_years')}（企税法第十八条结转年限上限）", ["loss_years_used"])
    taxable = income_total - non_taxable - exempt_income - deductions - loss_offset
    loss_carryforward_to_next = Decimal("0")
    if taxable < 0:
        loss_carryforward_to_next = -taxable
        taxable = Decimal("0")
    conds = {
        "taxable_within_cap": taxable <= d(smd["taxable_max"]),
        "employees_within_cap": employees <= d(smd["employees_max"]),
        "assets_within_cap": assets <= d(smd["assets_max"]),
        "industry_not_restricted": not restricted,
    }
    is_small_micro = all(conds.values())
    failed = [k for k, v in conds.items() if not v]
    if is_small_micro:
        rate = d(sm["inclusion_factor"]) * d(sm["rate"])
        scheme = "small_micro_5pct"
        basis = [basis_of(sm), basis_of(af)]
    elif high_tech:
        rate = d(ht["value"])
        scheme = "high_tech_15pct"
        basis = [basis_of(ht), basis_of(af)]
    else:
        sr = rule("cit.standard_rate")
        rate = d(sr["value"])
        scheme = "standard_25pct"
        basis = [basis_of(sr), basis_of(af)]
    tax = money(taxable * rate)
    settlement = tax - already_prepaid
    balance_verdict = ("refund_due" if settlement < 0 else
                       "payable" if settlement > 0 else "settled")
    return {
        "ok": True,
        "result": {
            "income_total": num(money(income_total)),
            "non_taxable_income": num(money(non_taxable)),
            "exempt_income": num(money(exempt_income)),
            "deductions": num(money(deductions)),
            "prior_loss_offset": num(money(loss_offset)),
            "taxable_income": num(money(taxable)),
            "loss_carryforward_to_next_year": num(money(loss_carryforward_to_next)),
            "small_micro_qualified": is_small_micro,
            "conditions": conds,
            "conditions_failed": failed,
            "scheme": scheme, "applied_rate": num(rate),
            "annual_tax": num(tax),
            "already_prepaid": num(money(already_prepaid)),
            "settlement_balance": num(money(settlement)),
            "verdict": balance_verdict,
        },
        "basis": basis + [{"doc_no": "中华人民共和国企业所得税法", "article": "第五十四条（年度终了5个月内汇算清缴）"}],
        "warnings": ["小微判定以年度汇算清缴结果为准（12号公告第五条）；小微与高新同时满足按低税率适用（本引擎5% < 15%）",
                     "研发费用加计扣除（如100%/120%）由调用方并入 deductions 后计算",
                     "高新资格须持有效认定证书，资格判定不在引擎域内",
                     "亏损结转年限最长5年（企税法第十八条），跨行业特殊性（如科技型中小企业 10 年）未接入——涉及按对应文号人工确认",
                     "小微优惠有效期至 2027-12-31，到期前重核续期文件"],
    }


def cmd_iit_annual_recon(inp):
    """综合所得年度汇算（个税法第六条第一项+税率表一）：应退税额/应补税额。"""
    for field in ("salary", "labor", "royalty", "chartright"):
        if field not in inp:
            return err(f"缺少必填字段 {field}（综合所得四大收入项，各分类合计金额）", [field])
    ar = rule("iit.annual_recon")
    period_date = inp.get("period_date")
    basic = ar["basic_deduction"]
    warn = check_valid(basic, "iit.annual_recon.basic_deduction", period_date)
    if warn:
        return err(warn)
    salary = d(inp["salary"])
    labor = d(inp["labor"])
    royalty = d(inp["royalty"])
    chartright = d(inp["chartright"])
    cum_special = d(inp.get("cum_special_deduction", 0))
    cum_special_additional = d(inp.get("cum_special_additional_deduction", 0))
    cum_other = d(inp.get("cum_other_deduction", 0))
    reliefs = d(inp.get("reliefs", 0))
    already_paid = d(inp.get("already_paid", 0))
    # 收入额：劳务/特许权×80%，稿酬×80%×70%；工资全额
    income_amount = salary + labor * d("0.8") + chartright * d("0.8") + royalty * d("0.8") * d("0.7")
    income_amount = money(income_amount)
    taxable = income_amount - d(basic["value"]) - cum_special - cum_special_additional - cum_other
    taxable = max(taxable, Decimal("0"))
    annual_tax = Decimal("0")
    bracket_used = None
    if taxable > 0:
        for b in rule("iit.cumulative_brackets"):
            if b["upper"] is None or taxable <= d(b["upper"]):
                bracket_used = b
                annual_tax = money(taxable * d(b["rate"]) - d(b["quick_deduction"]))
                break
    annual_tax = max(annual_tax - reliefs, Decimal("0"))
    balance = annual_tax - already_paid
    verdict = ("refund_due" if balance < 0 else
               "payable" if balance > 0 else "settled")
    return {
        "ok": True,
        "result": {
            "salary_given": num(money(salary)),
            "labor_given": num(money(labor)),
            "royalty_given": num(money(royalty)),
            "chartright_given": num(money(chartright)),
            "comprehensive_income_amount": num(income_amount),
            "basic_deduction": num(money(d(basic["value"]))),
            "cum_special_deduction": num(money(cum_special)),
            "cum_special_additional_deduction": num(money(cum_special_additional)),
            "cum_other_deduction": num(money(cum_other)),
            "annual_taxable_income": num(money(taxable)),
            "applied_rate": num(d(bracket_used["rate"])) if bracket_used else 0.0,
            "annual_tax": num(annual_tax),
            "reliefs": num(money(reliefs)),
            "already_paid": num(money(already_paid)),
            "settlement_balance": num(money(balance)),
            "verdict": verdict,
        },
        "basis": [basis_of(basic), basis_of(ar["method_doc"]), basis_of(ar["income_convention_doc"]),
                  basis_of(rule("iit.brackets_doc"))],
        "warnings": ["经营所得/利息股息红利/财产租赁/财产转让/偶然所得不在综合所得，本命令仅汇算四大综合所得（个税法第二条）",
                     "专项附加扣除标准判定不在引擎域内（个税法第六条第一项+专项附加扣除暂行办法），由调用方按年度合计提供",
                     "非居民个人不走综合所得（按月换算后按表一次第注2计算），不在本命令域内"],
    }


def cmd_iit_withholding(inp):
    """居民工资薪金累计预扣法（61号公告第六条）。"""
    for field in ("cum_income", "months"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    md = rule("iit.monthly_deduction")
    months = int(inp["months"])
    if months < 1:
        return err("months 须 ≥1", ["months"])
    cum_deduction = d(md["value"]) * months
    taxable = (d(inp["cum_income"])
               - d(inp.get("cum_tax_free_income", 0))
               - cum_deduction
               - d(inp.get("cum_special_deduction", 0))
               - d(inp.get("cum_special_additional_deduction", 0))
               - d(inp.get("cum_other_deduction", 0)))
    taxable = max(taxable, Decimal("0"))
    cum_reliefs = d(inp.get("cum_reliefs", 0))
    cum_withheld = d(inp.get("cum_withheld", 0))
    cumulative_tax = Decimal("0")
    bracket_used = None
    if taxable > 0:
        for b in rule("iit.cumulative_brackets"):
            if b["upper"] is None or taxable <= d(b["upper"]):
                bracket_used = b
                cumulative_tax = money(taxable * d(b["rate"]) - d(b["quick_deduction"]) - cum_reliefs)
                break
    current = cumulative_tax - cum_withheld
    if current < 0:
        return {
            "ok": True,
            "result": {"cum_taxable": num(money(taxable)), "cumulative_tax": num(cumulative_tax),
                       "cum_withheld": num(cum_withheld), "current_due": 0.0,
                       "negative_balance": num(-current),
                       "verdict": "negative_balance_no_refund",
                       "bracket_rate": num(bracket_used["rate"]) if bracket_used else 0.0},
            "basis": [basis_of(md), basis_of(rule("iit.brackets_doc")),
                      {"doc_no": "国家税务总局公告2018年第61号", "article": "第六条（余额负值暂不退税，年度汇算清缴多退少补）"}],
            "warnings": [],
        }
    return {
        "ok": True,
        "result": {"cum_taxable": num(money(taxable)), "cumulative_tax": num(cumulative_tax),
                   "cum_withheld": num(cum_withheld), "current_due": num(money(current)),
                   "bracket_rate": num(bracket_used["rate"]) if bracket_used else 0.0,
                   "quick_deduction": bracket_used["quick_deduction"] if bracket_used else 0},
        "basis": [basis_of(md), basis_of(rule("iit.brackets_doc"))],
        "warnings": [],
    }


def cmd_iit_classified_prepay(inp):
    """居民个人分类所得预扣：劳务/稿酬/特许权（61号第八条）+ 财产租赁/转让/利息股息红利/偶然（个税法三条三+六条四五六，20%）。

    输入 income=每次收入额、income_type 详见类型分支；
    归次规则见个税法实施条例第十四条/61号第十一条（调用方按月归集）；
    实习生/保险营销员证券经纪人佣金/互联网平台从业人员走累计预扣法，不在本命令域内。
    """
    if "income" not in inp:
        return err("缺少必填字段 income", ["income"])
    if "income_type" not in inp:
        return err("缺少必填字段 income_type（labor/royalty/chartright/property_rent/property_transfer/dividend_interest/incidental）", ["income_type"])
    itype = inp["income_type"]
    VALID = ("labor", "royalty", "chartright", "property_rent", "property_transfer", "dividend_interest", "incidental")
    if itype not in VALID:
        return err(f"income_type 须为 {VALID} 之一", ["income_type"])
    cp = rule("iit.classified_prepay")
    flat_doc = cp["law_flat_rate_doc"]
    housing_rental = rule("iit.classified_prepay.housing_rental_rate")
    split_rule_doc = rule("iit.classified_prepay.split_rule_doc")
    income = d(inp["income"])
    if income <= 0:
        return err("income 须 >0", ["income"])

    # 劳务报酬/稿酬/特许权 — 61号第八条 三类
    if itype in ("labor", "royalty", "chartright"):
        small_max = d(cp["expense_small_income_max"]["value"])
        if income <= small_max:
            ded_r = cp["expense_deduction_small"]
            deduction = d(ded_r["value"])
        else:
            ded_r = cp["expense_deduction_ratio"]
            deduction = income * d(ded_r["value"])
        income_base = income - deduction
        royalty_factor = None
        if itype == "labor":
            bracket_used = None
            for b in cp["brackets"]:
                if b["upper"] is None or income_base <= d(b["upper"]):
                    bracket_used = b
                    break
            taxable = income_base
            rate = d(bracket_used["rate"])
            quick = d(bracket_used["quick_deduction"])
        else:
            if itype == "royalty":
                rf = cp["royalty_factor"]
                royalty_factor = d(rf["value"])
                taxable = money(income_base * royalty_factor)
            else:
                taxable = income_base
            rate = d(cp["flat_rate"]["value"])
            quick = Decimal("0")
        tax = money(taxable * rate - quick)
        result = {
            "income_type": itype, "income_given": num(money(income)),
            "expense_deduction": num(money(deduction)), "taxable_income": num(taxable),
            "applied_rate": num(rate), "quick_deduction": num(quick),
            "withholding_tax": num(tax),
        }
        if royalty_factor is not None:
            result["royalty_factor"] = num(royalty_factor)
        basis = [basis_of(ded_r)]
        if royalty_factor is not None:
            basis.append(basis_of(cp["royalty_factor"]))
        if itype == "labor":
            basis.append(basis_of(cp["brackets_doc"]))
        else:
            basis.append(basis_of(cp["flat_rate"]))
        basis += [basis_of(cp["method_doc"]), basis_of(cp["income_split_doc"])]
        return {
            "ok": True, "result": result, "basis": basis,
            "warnings": ["预扣预缴≠最终税负：居民个人年度汇算清缴时并入综合所得多退少补（61号公告第八条）",
                         "实习生、保险营销员证券经纪人佣金、互联网平台从业人员劳务报酬适用累计预扣法，不适用本按次口径——涉及先确认身份",
                         "非居民个人按税率表三代扣（61号公告第九条），不在本命令域内"],
        }

    # 财产租赁 — 89号第六条 + 个税法六条四 + 125号第三条（住房10%）
    if itype == "property_rent":
        taxes_paid = d(inp.get("taxes_paid", 0))  # 出租过程缴纳的税金（凭完税凭证）
        repair_fee = d(inp.get("repair_fee", 0))  # 修缮费（每次≤800）
        housing = bool(inp.get("housing", False))
        if taxes_paid < 0 or repair_fee < 0:
            return err("taxes_paid/repair_fee 须 ≥0", ["taxes_paid"])
        # 扣除次序：税费 → 修缮(≤800) → 法定费用
        after_fees = income - taxes_paid
        if after_fees < 0:
            return err("taxes_paid 超过收入，金额异常", ["taxes_paid"])
        capped_repair = min(repair_fee, d("800"))
        after_repair = after_fees - capped_repair
        small_max = d(cp["expense_small_income_max"]["value"])
        if after_repair <= 0:
            taxable = Decimal("0")
            base_ded = Decimal("0")
        elif after_repair <= small_max:
            taxable = after_repair - d(cp["expense_deduction_small"]["value"])
            base_ded = d(cp["expense_deduction_small"]["value"])
        else:
            taxable = money(after_repair * (Decimal("1") - d(cp["expense_deduction_ratio"]["value"])))
            base_ded = money(after_repair * d(cp["expense_deduction_ratio"]["value"]))
        if taxable < 0:
            taxable = Decimal("0")
        rate = d(housing_rental["value"]) if housing else d(cp["flat_rate"]["value"])
        tax = money(taxable * rate)
        result = {
            "income_type": itype, "income_given": num(money(income)),
            "taxes_paid_deducted": num(money(taxes_paid)),
            "repair_fee_given": num(money(repair_fee)),
            "repair_fee_capped": num(money(capped_repair)),
            "after_fees_and_repair": num(money(after_repair)),
            "statutory_deduction": num(money(base_ded)),
            "taxable_income": num(money(taxable)),
            "applied_rate": num(rate), "housing": housing, "withholding_tax": num(tax),
        }
        # 20% 比例税率依据=个税法三条三（flat_doc，basis 首位）；61号第八条仅覆盖劳务/稿酬/特许权三类
        basis = [basis_of(flat_doc), basis_of(cp["rental_expense_doc"])]
        if housing:
            basis.append(basis_of(housing_rental))
        basis.append(basis_of(split_rule_doc))
        return {
            "ok": True, "result": result, "basis": basis,
            "warnings": ["财产租赁归次：以一个月内取得的收入为一次（实施条例第十四条）",
                         "个人出租住房对应房产税 4% 优惠通道未在本命令联动——涉及标 [无来源·需人工核实]"],
        }

    # 财产转让 — 个税法六条五
    if itype == "property_transfer":
        if "original_value" not in inp:
            return err("缺少必填字段 original_value（财产原值，凭合法凭证）", ["original_value"])
        if "reasonable_fees" not in inp:
            return err("缺少必填字段 reasonable_fees（合理费用：卖方负担的税费等凭合法凭证）", ["reasonable_fees"])
        original = d(inp["original_value"])
        fees = d(inp["reasonable_fees"])
        if original < 0 or fees < 0:
            return err("original_value/reasonable_fees 须 ≥0", ["original_value", "reasonable_fees"])
        taxable = income - original - fees
        if taxable < 0:
            taxable = Decimal("0")
        rate = d(cp["flat_rate"]["value"])
        tax = money(taxable * rate)
        result = {
            "income_type": itype, "income_given": num(money(income)),
            "original_value": num(money(original)), "reasonable_fees": num(money(fees)),
            "taxable_income": num(money(taxable)), "applied_rate": num(rate),
            "withholding_tax": num(tax),
        }
        basis = [basis_of(flat_doc), basis_of(split_rule_doc)]
        return {
            "ok": True, "result": result, "basis": basis,
            "warnings": ["财产原值与合理费用须凭合法凭证（个税法第六条第五项）",
                         "转让股票等证券按现行转让所得规则（财税相关公告另行规定）"],
        }

    # 利息股息红利 / 偶然 — 个税法六条六（每次收入额为应纳税所得额，全额 20%）
    rate = d(cp["flat_rate"]["value"])
    tax = money(income * rate)
    result = {
        "income_type": itype, "income_given": num(money(income)),
        "taxable_income": num(money(income)), "applied_rate": num(rate),
        "withholding_tax": num(tax),
    }
    basis = [basis_of(flat_doc), basis_of(split_rule_doc)]
    extra_warn = []
    if itype == "dividend_interest":
        extra_warn = ["上市公司股息红利差别化优惠（财税[2015]101号持股期限分档）未接入——涉及标 [无来源·需人工核实]"]
    return {"ok": True, "result": result, "basis": basis,
            "warnings": (["利息股息红利归次：以支付时为一次；偶然所得每次为一次（实施条例第十四条）"] if itype == "incidental"
                         else ["利息股息红利归次：以支付利息、股息、红利时取得的收入为一次（实施条例第十四条）"]) + extra_warn}


def cmd_stamp_duty(inp):
    """印花税：税目税率表（印花税法附表）；六税两费减半适用（不含证券交易）。"""
    for field in ("item", "amount", "subject"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    item = inp["item"]
    if item not in rule("stamp_duty.items"):
        return err(f"item 须为 stamp_duty.items 键之一（{sorted(rule('stamp_duty.items'))}）", ["item"])
    period_date = inp.get("period_date")
    red = rule("surtax.six_tax_two_fee_reduction")
    warn_red = check_valid(red, "surtax.six_tax_two_fee_reduction", period_date)
    if warn_red:
        return err(warn_red)
    r = rule(f"stamp_duty.items.{item}")
    doc = rule("stamp_duty.items_doc")
    amount = d(inp["amount"])
    half = (inp["subject"] in red["subjects"]) and (item != "securities_transaction")
    factor = d(red["factor"]) if half else Decimal("1")
    tax = money(amount * d(r["value"]) * factor)
    return {
        "ok": True,
        "result": {"item": item, "base_description": r["base"], "amount": num(amount),
                   "rate": num(d(r["value"])), "reduction_applied": half, "tax": num(tax),
                   "item_note": r.get("note")},
        "basis": [basis_of(doc), basis_of(r) if "doc_no" in r else {"doc_no": doc["doc_no"], "article": doc["article"]},
                  basis_of(red) if half else None],
        "warnings": ["营业账簿现行税率 0.25‰ 系印花税法附表直接规定；原财税〔2018〕50号减半通知已废止（涉及历史年度账簿查补时注意文号时效）"] if item == "business_books" else [],
    }


def cmd_disability_fund(inp):
    """残保金年缴纳额：72号文第八条公式+8号公告分档/免征。"""
    for field in ("headcount_prev_year", "avg_wage_prev_year", "disabled_employed"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    period_date = inp.get("period_date")
    bene = rule("minor.disability_fund.benefit_doc")
    warn = check_valid(bene, "minor.disability_fund.benefit_doc", period_date)
    if warn:
        return err(warn)
    headcount = d(inp["headcount_prev_year"])
    disabled = d(inp["disabled_employed"])
    wage = d(inp["avg_wage_prev_year"])
    ratio = d(inp.get("ratio", rule("minor.disability_fund.ratio_default")))
    if headcount <= d(rule("minor.disability_fund.exempt_headcount")):
        return {
            "ok": True,
            "result": {"verdict": "exempt_below_30", "headcount": num(headcount), "fund": 0.0},
            "basis": [bene],
            "warnings": [],
        }
    gap = headcount * ratio - disabled
    if gap <= 0:
        return {"ok": True, "result": {"verdict": "ratio_met", "fund": 0.0}, "basis": [bene], "warnings": []}
    full = gap * wage
    disabled_ratio = disabled / headcount
    factor_doc = bene
    if disabled_ratio >= d(rule("minor.disability_fund.tier_half_floor")):
        factor = d(rule("minor.disability_fund.tier_half_factor"))
        tier = "half_50pct"
    else:
        factor = d(rule("minor.disability_fund.tier_90_factor"))
        tier = "tier_90pct"
    fund = money(full * factor)
    return {
        "ok": True,
        "result": {"headcount": num(headcount), "disabled_employed": num(disabled),
                   "employ_ratio": num(disabled_ratio), "required_ratio": num(ratio),
                   "gap": num(money(gap)), "full_amount": num(money(full)),
                   "tier": tier, "factor": num(factor), "fund": num(fund)},
        "basis": [rule("minor.disability_fund.formula_doc"), factor_doc],
        "warnings": ["安置比例省级规定，默认 1.5%——如当地比例不同请传参 ratio 重算"],
    }


def cmd_property_tax(inp):
    """房产税：从价（余值×1.2%）或从租（租金×12%）；小微减半联动六税两费。"""
    for field in ("mode", "subject"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    mode = inp["mode"]
    period_date = inp.get("period_date")
    red = rule("surtax.six_tax_two_fee_reduction")
    warn_red = check_valid(red, "surtax.six_tax_two_fee_reduction", period_date)
    if warn_red:
        return err(warn_red)
    half = inp["subject"] in red["subjects"]
    factor = d(red["factor"]) if half else Decimal("1")
    if mode == "ad_valorem":
        for field in ("original_value", "deduction_ratio"):
            if field not in inp:
                return err(f"从价计征缺少 {field}（余值扣除比例省级规定，禁默认）", [field])
        dr = d(inp["deduction_ratio"])
        if not (d("0.1") <= dr <= d("0.3")):
            return err("deduction_ratio 须在 10%-30% 区间（房产税暂行条例第三条，省级规定）", ["deduction_ratio"])
        r = rule("minor.property_tax.ad_valorem_rate")
        base = d(inp["original_value"]) * (1 - dr)
        tax = money(base * d(r["value"]) * factor)
        detail = {"base_note": f"余值=原值{inp['original_value']}×(1−{num(dr)})", "annual_rate": num(r["value"])}
    elif mode == "rental":
        if "annual_rent" not in inp:
            return err("从租计征缺少 annual_rent", ["annual_rent"])
        r = rule("minor.property_tax.rental_rate")
        base = d(inp["annual_rent"])
        tax = money(base * d(r["value"]) * factor)
        detail = {"base_note": "租金收入计征", "annual_rate": num(r["value"])}
    else:
        return err("mode 须为 ad_valorem / rental", ["mode"])
    return {
        "ok": True,
        "result": {"mode": mode, "subject": inp["subject"], "reduction_applied": half,
                   "annual_tax": num(tax), **detail},
        "basis": [b for b in [basis_of(r), basis_of(red) if half else None] if b is not None],
        "warnings": ["从价按年计算、分期缴纳（按季/按半年属地口径）；个人出租住房 4% 优惠通道未接入，涉及标 [无来源·需人工核实]"],
    }


def cmd_land_use_tax(inp):
    """城镇土地使用税（暂行条例三/四/五条）：面积×省定单位税额；六税两费减半联动。"""
    for field in ("area_m2", "annual_unit_amount", "city_tier", "subject"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    area = d(inp["area_m2"])
    unit = d(inp["annual_unit_amount"])
    tier = inp["city_tier"]
    period_date = inp.get("period_date")
    lut = rule("minor.land_use_tax")
    if tier not in lut["city_tier_keys"]:
        return err(f"city_tier 须为 {lut['city_tier_keys']} 之一（暂行条例第四条四档幅度）", ["city_tier"])
    lo, hi = lut["city_tier_ranges"][tier]
    if not (d(str(lo)) <= unit <= d(str(hi))):
        return err(f"annual_unit_amount {unit} 超出 {tier} 法定幅度 [{lo}, {hi}] 元/m²（暂行条例第四条），请传省定合规税额", ["annual_unit_amount"])
    red = rule("surtax.six_tax_two_fee_reduction")
    warn_red = check_valid(red, "surtax.six_tax_two_fee_reduction", period_date)
    if warn_red:
        return err(warn_red)
    half = inp["subject"] in red["subjects"]
    factor = d(red["factor"]) if half else Decimal("1")
    tax = money(area * unit * factor)
    return {
        "ok": True,
        "result": {
            "area_m2": num(money(area)),
            "city_tier": tier,
            "annual_unit_amount": num(unit),
            "legal_range": [lo, hi],
            "subject": inp["subject"],
            "reduction_applied": half,
            "annual_tax": num(tax),
        },
        "basis": [basis_of(lut["base_doc"]), basis_of(lut["tier_doc"]),
                  basis_of(lut["provincial_doc"]),
                  basis_of(red) if half else None],
        "warnings": ["从量按年计算、分期缴纳（按季/按半年属地口径）",
                     "经济落后地区可降低≤最低税额30%、发达地区提高报财政部批准（暂行条例第五条第三款）——本引擎按省定幅度校验，未接入降/提审批路径"],
    }


def cmd_vehicle_purchase_tax(inp):
    """车辆购置税：计税价格×10%；新能源 2026-2027 减半（每辆乘用车减税额≤1.5万）；2024-2025 免征（≤3万）。"""
    for field in ("price", "tax_included", "source", "period_date"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    price = d(inp["price"])
    tax_included = bool(inp["tax_included"])
    source = inp["source"]
    period_date = inp["period_date"]
    nev = bool(inp.get("nev", False))
    if source not in ("purchase", "import", "self_made", "gift"):
        return err("source 须为 purchase/import/self_made/gift", ["source"])
    rate = rule("long_tail.vehicle_purchase_tax.rate")
    if tax_included and source == "purchase":
        net, _ = split_tax(price, d("0.13"))  # 购买价内含13%增值税（货物）
        base = net
    else:
        base = price
    base = money(base)
    full_tax = money(base * d(rate["value"]))
    scheme = "full_10pct"
    relief = Decimal("0")
    if nev:
        nev_rule = rule("long_tail.vehicle_purchase_tax.nev_relief")
        warn_nev = check_valid(nev_rule, "long_tail.vehicle_purchase_tax.nev_relief", period_date)
        if period_date and period_date < nev_rule["valid_from"]:
            relief = full_tax  # 2024-2025 免征
            scheme = "nev_exempt_2024_2025"
            tax = Decimal("0")
        elif warn_nev is None:  # 在有效期内（2026-01-01~2027-12-31）
            half = money(full_tax * d("0.5"))
            cap = d(str(nev_rule["reduction_cap_per_vehicle"]))
            relief = min(half, cap)
            tax = max(full_tax - relief, Decimal("0"))
            scheme = "nev_half_capped"
        else:  # 过期 → 禁用减免，按全额计征
            tax = full_tax
            scheme = "full_10pct_nev_expired"
    else:
        tax = full_tax
    warnings = ["一次性征收，已征车辆不再征收（车辆购置税法第三条）",
                "进口自用计税价格=关税完税价格+关税+消费税；自产自用=同类售价不含增值税；受赠/获奖等=凭证载明价格不含增值税（车辆购置税法第六条）"]
    if nev:
        warnings += ["新能源减免 2026-2027 减半（每辆乘用车减税额≤1.5万元），2027-12-31 到期后需重核续期文件",
                     "2024-2025 免征模式（乘用车免税额≤3万元）属同公告·第一条序款，过期后改减半模式；过期后不再适用"]
    return {
        "ok": True,
        "result": {
            "price_given": num(money(price)),
            "tax_included": tax_included,
            "source": source,
            "nev": nev,
            "tax_base": num(base),
            "rate": num(d(rate["value"])),
            "full_tax": num(full_tax),
            "relief_applied": num(money(relief)),
            "scheme": scheme,
            "tax": num(money(tax)),
        },
        "basis": [basis_of(rate),
                  basis_of(rule("long_tail.vehicle_purchase_tax.nev_relief")) if nev and not warn_nev else None],
        "warnings": warnings,
    }


def cmd_vehicle_vessel_tax(inp):
    """车船税：按法定幅度校验省定单位税额；挂车/拖船50%联动。"""
    for field in ("kind", "unit_amount", "subject", "period_date"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    unit = d(inp["unit_amount"])
    kind = inp["kind"]
    period_date = inp.get("period_date")
    trailer = bool(inp.get("trailer", False))
    tug_barge = bool(inp.get("tug_barge", False))
    quantity = d(inp.get("quantity", 1))
    vv = rule("long_tail.vehicle_vessel_tax")
    VALID_KINDS = ("passenger", "bus", "truck", "motorcycle", "motor_vessel", "yacht")
    if kind not in VALID_KINDS:
        return err(f"kind 须为 {VALID_KINDS} 之一", ["kind"])
    if kind == "passenger":
        disp = d(inp.get("displacement_l", 0))
        if disp <= 0:
            return err("kind=passenger 时须传 displacement_l（排气量升）", ["displacement_l"])
        chosen = None
        for tier in vv["passenger_tiers"]:
            upper = tier["disp_max_l"]
            if upper is None or disp <= d(str(upper)):
                chosen = tier
                break
        if chosen is None:
            return err(f"displacement_l {disp} 不在附表 7 档排气量范围内", ["displacement_l"])
        lo, hi = chosen["range"]
        if not (d(str(lo)) <= unit <= d(str(hi))):
            return err(f"unit_amount {unit} 超出 passenger 档位 {disp}L 法定幅度 [{lo}, {hi}]（附表）", ["unit_amount"])
    elif kind == "bus":
        lo, hi = vv["bus_per_vehicle"]
    elif kind == "truck":
        lo, hi = vv["truck_per_ton"]
    elif kind == "motorcycle":
        lo, hi = vv["motorcycle_per_vehicle"]
    elif kind == "motor_vessel":
        lo, hi = vv["motor_vessel_per_ton"]
    else:  # yacht
        lo, hi = vv["yacht_per_meter"]
    if not (d(str(lo)) <= unit <= d(str(hi))):
        return err(f"unit_amount {unit} 超出 {kind} 法定幅度 [{lo}, {hi}]（车船税法附表）", ["unit_amount"])
    effective_unit = unit
    factor_used = Decimal("1")
    if trailer and kind == "truck":
        effective_unit = unit * d(rule("long_tail.vehicle_vessel_tax.trailer_factor.value"))
        factor_used = d(rule("long_tail.vehicle_vessel_tax.trailer_factor.value"))
    elif tug_barge and kind == "motor_vessel":
        effective_unit = unit * d(rule("long_tail.vehicle_vessel_tax.tug_barge_factor.value"))
        factor_used = d(rule("long_tail.vehicle_vessel_tax.tug_barge_factor.value"))
    tax = money(effective_unit * quantity)
    return {
        "ok": True,
        "result": {
            "kind": kind,
            "unit_amount": num(unit),
            "legal_range": [lo, hi],
            "quantity": num(quantity),
            "factor_applied": num(factor_used),
            "annual_tax": num(tax),
        },
        "basis": [basis_of(vv["range_doc"]),
                  basis_of(rule("long_tail.vehicle_vessel_tax.trailer_factor")) if trailer and kind == "truck" else None,
                  basis_of(rule("long_tail.vehicle_vessel_tax.tug_barge_factor")) if tug_barge and kind == "motor_vessel" else None],
        "warnings": ["定额税率按年计征，分期缴纳属地说（保险机构代收代缴按保险机构属地）",
                     "免税情形（捕捞养殖渔船/军队警用/农村公共交通等车船税法第三条法定免征）由调用方对照",
                     "新能源车船免税优惠（如纯电动乘用车免征）由对应公告规定，禁默认——涉及按现行公告人工确认"],
    }


def cmd_consumption_tax(inp):
    """消费税：三种计税+受托加工组价+已纳税款扣除；税率必传（错引高危层）。"""
    if "mode" not in inp:
        return err("缺少必填字段 mode（ad_valorem/specific/compound）", ["mode"])
    mode = inp["mode"]
    if mode not in ("ad_valorem", "specific", "compound"):
        return err("mode 须为 ad_valorem/specific/compound", ["mode"])
    scenario = inp.get("scenario", "sale")  # sale | consigned_processing
    sales_amount = d(inp.get("sales_amount", 0))  # 不含增值税销售额
    sales_quantity = d(inp.get("sales_quantity", 0))
    prop_rate = d(inp.get("proportional_rate", 0))  # 比例税率
    specific_rate = d(inp.get("specific_rate", 0))  # 定额税率 元/单位
    deduct_prior = d(inp.get("deductible_prior_tax", 0))  # 已纳消费税扣除
    period_date = inp.get("period_date")
    method_doc = {  # 复用 long-tail-taxes.md 中锚点（v0.5 已核验）
        "doc_no": "中华人民共和国消费税暂行条例(2008修订)",
        "article": "第五条（三种计税方式）+第八条（受托加工组价）",
        "valid_from": "permanent",
        "valid_until": "permanent",
    }
    if sales_amount < 0 or sales_quantity < 0:
        return err("sales_amount/sales_quantity 须 ≥0", ["sales_amount", "sales_quantity"])
    if scenario == "consigned_processing":
        # 受托加工代收代缴：无同类价 → 组成计税价格
        material_cost = d(inp.get("material_cost", 0))
        processing_fee = d(inp.get("processing_fee", 0))
        if material_cost < 0 or processing_fee < 0:
            return err("material_cost/processing_fee 须 ≥0", ["material_cost", "processing_fee"])
        if mode == "ad_valorem":
            base = (material_cost + processing_fee) / (Decimal("1") - prop_rate)
            sales_amount = money(base)
        elif mode == "compound":
            base = (material_cost + processing_fee + sales_quantity * specific_rate) / (Decimal("1") - prop_rate)
            sales_amount = money(base)
        # specific 模式纯从量按收回数量×定额（无需组价）
    if mode == "ad_valorem":
        tax = money(sales_amount * prop_rate)
    elif mode == "specific":
        tax = money(sales_quantity * specific_rate)
    else:
        tax = money(sales_amount * prop_rate + sales_quantity * specific_rate)
    final_tax = max(tax - deduct_prior, Decimal("0"))
    basis = [method_doc]
    return {
        "ok": True,
        "result": {
            "mode": mode, "scenario": scenario,
            "sales_amount": num(money(sales_amount)),
            "sales_quantity": num(money(sales_quantity)),
            "proportional_rate": num(prop_rate),
            "specific_rate": num(specific_rate),
            "computed_tax_before_deduction": num(money(tax)),
            "deductible_prior_tax": num(money(deduct_prior)),
            "tax": num(money(final_tax)),
        },
        "basis": basis,
        "warnings": ["税率必须由调用方查现行消费税税目税率表提供（多次调整），禁默认——消费税法仍在立法过程中（暂行条例现行）",
                     "受托加工组价（条例第八条）：从价=（材料成本+加工费）÷(1−税率)；复合=（材料成本+加工费+数量×定额）÷(1−税率)",
                     "委托方收回后：不高于受托方计税价格直接出售不再缴；加价出售就差额计税；连续生产按当期生产领用数量扣除（实施细则第七条）",
                     "消费税未并入附加税费计税依据城建设税附加，如消费税有缴纳请走 surtax 后续手工调整（参照条例第二条）"],
    }


def cmd_land_vat(inp):
    """土地增值税：四级超率累进（条例第七条+实施细则第十条速算公式，含本数口径）。

    输入 revenue=不含增值税应税收入、deductions=扣除项目金额（均必填）；
    ordinary_residence=true 时按条例第八条第一项判 20% 免征。
    """
    for field in ("revenue", "deductions"):
        if field not in inp:
            return err(f"缺少必填字段 {field}", [field])
    revenue = d(inp["revenue"])
    deductions = d(inp["deductions"])
    if revenue < 0 or deductions <= 0:
        return err("revenue 须 ≥0 且 deductions 须 >0（扣除项目金额为零时增值率无定义）",
                   ["revenue", "deductions"])
    brackets = rule("long_tail.land_vat.four_tier_brackets")
    doc = rule("long_tail.land_vat.brackets_doc")
    value_added = revenue - deductions
    basis = [{"doc_no": "中华人民共和国土地增值税暂行条例(2011修订)", "article": "第四条（增值额=收入−扣除项目金额）"},
             basis_of(doc)]
    if value_added <= 0:
        return {"ok": True, "result": {"revenue": num(money(revenue)),
                                       "deductions": num(money(deductions)),
                                       "value_added": num(money(value_added)), "value_ratio": None,
                                       "verdict": "no_increment", "tax": 0.0},
                "basis": basis, "warnings": []}
    ratio = value_added / deductions
    ordinary = bool(inp.get("ordinary_residence", False))
    exempt_rule = rule("long_tail.land_vat.ordinary_residence_exemption")
    if ordinary and ratio <= d(exempt_rule["value"]):
        return {"ok": True, "result": {"revenue": num(money(revenue)),
                                       "deductions": num(money(deductions)),
                                       "value_added": num(money(value_added)),
                                       "value_ratio": num(ratio.quantize(Decimal("0.0001"))),
                                       "verdict": "exempt_ordinary_residence_20pct", "tax": 0.0},
                "basis": basis + [basis_of(exempt_rule)],
                "warnings": ["普通标准住宅认定属属地口径，须满足当地认定条件方可适用免征"]}
    rate = None
    for b in brackets:
        if b["upper_ratio"] is None or ratio <= d(b["upper_ratio"]):
            rate = b
            break
    tax = money(value_added * d(rate["rate"]) - deductions * d(rate["quick_deduction_factor"]))
    return {"ok": True,
            "result": {"revenue": num(money(revenue)), "deductions": num(money(deductions)),
                       "value_added": num(money(value_added)),
                       "value_ratio": num(ratio.quantize(Decimal("0.0001"))),
                       "tier_rate": num(rate["rate"]),
                       "quick_deduction_factor": num(rate["quick_deduction_factor"]),
                       "quick_deduction_amount": num(money(deductions * d(rate["quick_deduction_factor"]))),
                       "ordinary_residence": ordinary, "verdict": "taxed", "tax": num(tax)},
            "basis": basis,
            "warnings": ["应税收入须为不含增值税收入（财税〔2016〕43号·第三条）；扣除项目金额由调用方按规则归集（房地产开发企业另可加计20%，见 rates.json long_tail.land_vat）"]}


COMMANDS = {
    "vat-output": cmd_vat_output,
    "vat-general-period": cmd_vat_general_period,
    "vat-small-scale": cmd_vat_small_scale,
    "vat-export-rebate": cmd_vat_export_rebate,
    "vat-retention-refund": cmd_vat_retention_refund,
    "surtax": cmd_surtax,
    "cit-prepay": cmd_cit_prepay,
    "cit-annual": cmd_cit_annual,
    "iit-cumulative-withholding": cmd_iit_withholding,
    "iit-classified-prepay": cmd_iit_classified_prepay,
    "iit-annual-recon": cmd_iit_annual_recon,
    "stamp-duty": cmd_stamp_duty,
    "disability-fund": cmd_disability_fund,
    "property-tax": cmd_property_tax,
    "land-use-tax": cmd_land_use_tax,
    "vehicle-purchase-tax": cmd_vehicle_purchase_tax,
    "vehicle-vessel-tax": cmd_vehicle_vessel_tax,
    "consumption-tax": cmd_consumption_tax,
    "land-vat": cmd_land_vat,
}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(json.dumps({"ok": False, "error": f"用法: tax_calc.py <{'|'.join(COMMANDS)}>"}, ensure_ascii=False))
        return 2
    try:
        inp = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"输入不是合法 JSON: {e}"}, ensure_ascii=False))
        return 2
    out = COMMANDS[sys.argv[1]](inp)
    out = {k: v for k, v in out.items() if v is not None}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
