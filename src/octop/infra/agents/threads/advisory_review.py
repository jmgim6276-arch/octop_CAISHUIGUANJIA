"""Review self-contained advisory calculations without reinterpreting supplied copy."""

from __future__ import annotations

import re
from decimal import Decimal

# A number may be used only once, with its unit and label. Extra figures might
# change the result (additional costs, completed work, discounts, waiting days).
_N = r"([0-9]{1,8}(?:\.[0-9]{1,2})?)"
_KEEP = re.compile(
    r"原文|原话|原句|原样|逐字|逐句|照抄|复述|摘录|转述|引用|翻译|校对|润色|保留|不改|"
    r"原稿|排版|只修|仅修|只改|仅改|改写|按模板|格式化|反例|纠错|批改|只发|只回|只输出|只要|只写一句|只给|"
    r"上一轮|上文|刚才|修改为|更正|调整为|改为|改成|不是|并非|不要|不必|不算|"
    r"附件|链接|已经完成|已做|折扣|税率|优惠|返利|退款|人民币以外|[万亿美港日欧]元|"
    r"同时进行|并行|如果|假如|另按|另等|另需|另有|分别按|承诺|合同原件|按原|原封不动|不做计算|无需计算|"
    r"含税|税前|不含|每周|每年|不相同|不一致|不同价|另计费用|另计成本|更换|复盘|"
    r"英文|英语|其他情形|[+\-−－]\d|[0-9]\s+[0-9]|[\x60<>]|[‘’“”「」]"
)


def _values(q: str, *patterns: str) -> list[Decimal]:
    """Reject missing/ambiguous fields and unaccounted-for extra quantities."""
    numbers = list(re.finditer(r"\d+(?:\.\d+)?", q))
    if len(numbers) != len(patterns):
        return []
    spans = {n.span() for n in numbers}
    values = []
    for pattern in patterns:
        results = list(re.finditer(pattern, q))
        if len(results) != 1 or results[0].span(1) not in spans:
            return []
        spans.remove(results[0].span(1))
        values.append(Decimal(results[0][1]))
    return values


def _show(value: Decimal) -> str:
    return format(value.normalize(), "f")


_AMOUNT = re.compile(
    r"(?<![\d.,+\-−一二两三四五六七八九十百千万亿])"
    r"(\d{1,9}(?:\.\d{1,2})?|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
    r"(万元?|元)(?![一二三四五六七八九角分\d])"
)


def _amount(match: re.Match[str]) -> Decimal:
    value = match[1].replace("两", "二")
    digits = "零一二三四五六七八九"
    if value.isascii():
        n = Decimal(value)
    elif "十" in value:
        tens, ones = value.split("十")
        n = Decimal(10 * digits.index(tens or "一") + digits.index(ones or "零"))
    else:
        n = Decimal(digits.index(value))
    return n * (10000 if match[2].startswith("万") else 1)


def _settlement_amounts(question: str, *, refund: bool) -> tuple[Decimal, Decimal, Decimal] | None:
    """Check only three explicitly labelled, same-unit amounts, never conversation history."""
    if len(question) > 1800 or re.search(
        r"外币|美[金元]|港[币元]|欧元|预计|可能|举例|假设|原文|照抄|翻译|[负−－+-]", question
    ):
        return None
    amounts = list(_AMOUNT.finditer(question))
    if "@" in question or len(amounts) != 3 or len(re.findall(r"万元?|元", question)) != 3:
        return None
    shape = _AMOUNT.sub("@", question)
    a, b, c = map(_amount, amounts)
    if min(a, b, c) <= 0:
        return None
    if refund:
        # Reject balances, plans and denied payments before interpreting the
        # speaker's first amount as money that actually left the account.
        # Missing payment records do not negate a separate reported payout.
        payment_status = re.sub(
            r"(?:没(?:有)?|未|尚未)(?:给|提供|出示|拿到|收到)(?:出|过)?(?:别的|其他|其它|其余|另外的)?"
            r"(?:付款|支付|出款|转出|转账)(?:渠道|账户)?(?:的)?(?:记录|明细|凭据|凭证|流水|回单|资料)",
            "缺少凭据",
            shape,
        )
        if re.search(
            r"(?:没(?:有)?|未|不曾|并无|暂不|还不|并未).{0,6}(?:支付|付出|出款|汇出|转出|打款|实付|付款)|"
            "未付|未支|未出|应付|尚欠|未汇|未打|没付|拟付|待付|待支|待退|未结|未转|未退|未实际|未曾|没有转|没转|没打|未成功|并非|不是|计划|预计|作废|冲回|退汇|拒付|失败|应退|未能|尚未|不含",
            payment_status,
        ):
            return None
        request = re.search(r"申请(?:金额|额)(?:是|为)?@|@，?(?:是|指)(?:退款)?申请额", shape)
        transfer = re.search(
            r"(?:出纳|银行)(?:补充|说|称|确认|上月|本月|银行|实际|已|转出|付出|付款|出款|实付|支付|打出|打出去|汇出|共|合计|了|为|是|[，,：: ]){0,8}"
            r"@(?:里|中|内)(?:有|包含|含)?@(?:属于|是|为)(?:上|前)月申请",
            shape,
        )
        if not request or not transfer or "没退" not in shape:
            return None
        # The bank pair can precede the application. Never assign an amount
        # to both fields when the two descriptions overlap.
        if transfer.end() <= request.start():
            a, b, c = c, a, b
        elif request.end() > transfer.start():
            return None
        if c > b or b - c > a:
            return None
        return a, b, c
    if not (
        re.search(
            r"同(?:一批|批)[^@。]{0,12}应收(?:金额|款|为)?@[^@。]{0,10}本月(?:银行)?(?:实际)?到账@"
            r"[^@。]{0,8}@(确认|已确认)(?:在|于)?(?:次|下)月到账",
            shape,
        )
        and b + c <= a
    ):
        return None
    return a, b, c


_CUSTOM_LAYOUT = re.compile(
    "负责人|责任|经办人|日期|截止|时点|时间|完成日|岗位|期限|凭证号|回单号|行次|字段|签字|签名|审批人|客户名|"
    "单号|订单号|编号列|加一|另加|附带|保留|还要|再给|也要|请附|包含|包括|附上|必须|逐项|另做|格式|模板|加上|"
    "标注|写明|补充一|加列|表头|表尾|附注|行数|列名|备注|经手人|明细列|自定义|限制|字数|列出|表后|表前|"
    "单独列|加个|举例|[栏列格]|保留|过期|归属人|核对人|补一|审阅人|校对|落款"
)


def refund_update(question: str) -> str:
    """Short, checked bridge for a revised application and a mixed payout batch."""
    if _CUSTOM_LAYOUT.search(question) or not ("出纳" in question or "银行" in question):
        return ""
    if not (
        re.search("只更新|仅更新|仅说|只说", question)
        and re.search("核.{0,4}一笔|查.{0,4}一笔", question)
        and re.search("没给|没有提供|未提供|缺少|尚缺|没有出示|未出示", question)
        and re.search("其他.{0,6}渠道|别的.{0,6}渠道", question)
        and not re.search(
            "表格|英文|已核|已到账|已收讫|退款单号|编号为|约|大概|估计|指定|不查|不要|不核|只核|只查|已提供|已补|另有|上限|下限|已确认收|不含|分币|现金|微信|支付宝|抵扣|文字说明|另加|附上|列出|分录|演练|请给|做成|先查|重新算|仅按银行|原句|字内|以内|已匹配",
            question,
        )
    ):
        return ""
    amounts = _settlement_amounts(question, refund=True)
    if amounts is None:
        return ""
    requested, bank, prior = amounts
    pending = bank - prior
    gap = requested - pending
    return (
        f"还不能报未退金额。若所述{_show(bank)}元均已实际转出，扣掉前月申请对应的{_show(prior)}元，"
        f"余{_show(pending)}元待逐笔匹配。申请额{_show(requested)}元还要核审批结果，"
        f"两数相差{_show(gap)}元只待解释，不能据此认定已退或未退。\n\n"
        "先从申请明细中挑一笔付款状态不清的，优先选已批但找不到收讫凭据的。"
        "按申请单号核审批与应退额，查银行及其他渠道的出款、退回和收款人到账凭据，再对照应收冲减。"
        "缺哪一项就标待核，这一笔不能代替全批。"
    )


def settlement_worksheet(question: str, draft: str) -> str:
    """Two editable schedules. Use only this turn's explicitly paired collections."""
    if not (
        re.search(r"(?:两|2)张.{0,12}表", question)
        and "测算" in question
        and "平台" in question
        and not _CUSTOM_LAYOUT.search(question.replace("列示", ""))
        and re.search("利润|经营结果|商品成本|盈亏|赚|毛利", draft)
        and re.search("税负|原申报|应纳税", draft)
        and "|" in draft
        and not re.search(
            "另加|另列|不要|不算|不谈|不做|不写|不填|只填|只算|不必|排除|只看(?!第)|万元为单位|单位.{0,3}万|税率|退货|退款|折扣|含税|总计|作废|约为|大约|最多|至少|分开看|英文|表头|列名|指定|样式|行数|列数|[一二三四五六七八九十0-9]+[行列]|只需|其余|已包含|已含|重叠|重复|不同批|另一个|不属于|另附",
            question,
        )
    ):
        return ""
    values = _settlement_amounts(question, refund=False)
    if not values:
        return ""
    a, b, c = values
    first = "回款与经营结果"
    second = "税负变化"
    pair = re.search(r"第(\d{1,2})问?(?:和|与|、)第(\d{1,2})问", question)
    if pair:
        if len(re.findall(r"第\s*\d+", question)) != 2 or pair[1] == pair[2]:
            return ""
        for n in pair.groups():
            labels = re.findall(
                r"(?m)^[#* \t]*(?:表\s*[一二12]?[：:、. ·｜| \t]*[* ]*)?第\s*"
                + n
                + r"\s*问[^\n]{0,40}",
                draft,
            )
            if len(labels) != 1:
                return ""
            if re.search("税负|多交|少交|原申报|税额|税款", labels[0]):
                second = f"第{n}问 · 税负变化"
            elif re.search("利润|赚|盈亏|经营|钱|留|毛利|亏|赔|回款|收益", labels[0]):
                first = f"第{n}问 · 回款与经营结果"
        if not first.startswith("第") or not second.startswith("第"):
            return ""
    elif not (re.search("利润|盈亏|赚", question) and "税负" in question):
        return ""
    tables = (
        f"**{first}（元）**\n\n"
        "| 项目 | 金额 | 当面核对与填写 |\n| --- | ---: | --- |\n"
        f"| 同批平台应收 | {_show(a)} | 按订单号核结算批次和代扣明细，不直接当收入 |\n"
        f"| 本月银行到账 | {_show(b)} | 勾对银行入账日、流水号 |\n"
        f"| 已确认次月到账 | {_show(c)} | 逐笔勾对次月回单，确认没有计入本月 |\n"
        f"| 条件成立时已收 | {_show(b + c)} | 两段到账同批且不重叠才相加，否则停算 |\n"
        f"| 待查差额 | {_show(a - b - c)} | 同一前提下用平台应收减已收，逐单核销前不定原因 |\n"
        "| 确认收入净额 | ____ | 按履约和售后记录核归属，退货退款只冲减一次 |\n"
        "| 对应商品成本 | ____ | 查出库成本与退货入库记录 |\n"
        "| 毛利 | ____ | 确认收入净额减对应商品成本 |\n"
        "| 费用合计 | ____ | 核对平台扣费、推广、物流、人工，只填此前未扣的费用 |\n"
        "| 经营结果 | ____ | 毛利减费用合计，缺项留空，待查差额不计入 |\n\n"
        f"**{second}（同一主体 ____　同一期间 ____）**\n\n"
        "| 比较项目 | 原申报 | 复核测算 | 变化 | 填写依据 |\n| --- | ---: | ---: | ---: | --- |\n"
        "| 适用税种 ____（元） | ____ | ____ | ____ | 对照申报表和复核底稿，按税种增行，每行用复核数减原数 |\n"
        "| 税额合计（元） | ____ | ____ | ____ | 只合计同范围、不重复的税额，缺项不按零算 |\n"
        "| 可比收入基数（元） | ____ | ____ | ____ | 统一收入范围和所属期，另核不含税金额，不用银行到账替代 |\n"
        "| 税负率（%） | ____ | ____ | ____ 个百分点 | 各列税额合计除以对应基数，基数缺失或为零留空，比例不计入金额 |"
    )

    if pair and second.startswith(f"第{pair[1]}问"):
        left, right = tables.split("\n\n**", 1)
        return "**" + right + "\n\n" + left
    return tables


def settlement_note(question: str, *, refund: bool) -> str:
    values = _settlement_amounts(question, refund=refund)
    if values is None:
        return ""
    a, b, c = values
    if refund:
        return (
            f"只核差异（元）：若所述{_show(b)}确已转出，减已知跨期{_show(c)}，剩{_show(b - c)}待匹配。"
            f"申请{_show(a)}与待匹配转出的账面差{_show(a - b + c)}只待查。"
            "不是已匹配实付或未退余额，两笔金额都不得当作已核定。"
        )
    return (
        f"只列一条条件测算（元）：若两笔同批且不重叠，已收{_show(b)}＋{_show(c)}＝{_show(b + c)}，"
        f"应收{_show(a)}减已收仍待查{_show(a - b - c)}。按单号和入账日验证，不满足就停算。"
        "已确认次月入账不能虚构为本月到账内含的一笔。不要列相反假设、另算一套或推算收入。"
    )


def _capacity(q: str, draft: str | None) -> str:
    if not (
        re.search(r"(?:接|排|做)(?:几|多少)家|产能|接单上限", q)
        and re.search(r"余量|能剩|结余|扣除成本", q)
        and re.search(r"少排|未排|排不下|延期|剩余.{0,4}报价", q)
        and re.search(r"(?:缺|差).{0,8}(?:工时|小时)|工时缺口", q)
        and re.search(r"工作量(?:和|及|与|、)?(?:单价)?(?:都|均)?(?:相同|一致)|同量同价", q)
        and re.search(r"同价|单价(?:和|及|与|、)?(?:工作量)?(?:都|均)?(?:相同|一致)", q)
    ):
        return ""
    values = _values(
        q,
        rf"(?:共|有|总计|合计){_N}家",
        rf"(?:出|单价|每家报价|每店报价|每家收费)(?:为)?{_N}元",
        rf"经办(?:人|人员)?(?:要|需|需要|用时)?{_N}小时",
        rf"经办[^。；\n]{{0,14}}?每小时(?:内部)?(?:成本)?{_N}元",
        rf"(?:主管)?复核(?:要|需|需要|用时)?{_N}小时",
        rf"复核[^。；\n]{{0,14}}?每小时(?:内部)?(?:成本)?{_N}元",
        rf"(?:另花|取数费|每店另付|取数成本)(?:为)?{_N}元",
        rf"(?:主管|复核工时)(?:只剩|仅剩|剩余|可用|还剩){_N}小时",
    )
    if not values:
        return ""
    count, price, work, rate, review, review_rate, other, pool = values
    if (
        not 1 <= count <= 1_000_000
        or count != int(count)
        or not min(work, review, rate, review_rate, price)
        or any(n * 100 != int(n * 100) for n in (work * rate, review * review_rate))
    ):
        return ""
    from octop.infra.taxdesk.capacity import OrderCapacity

    calc = OrderCapacity(
        units=int(count),
        price=price,
        work_hours=work,
        work_rate=rate,
        review_hours=review,
        review_rate=review_rate,
        other_cost=other,
        review_pool=pool,
        work_pool=None,
        completed=0,
        replacement_rate=None,
    ).compute()
    maximum = calc["还能接的单数上限"]
    deferred = calc["暂排不下单数"]
    pending = Decimal(calc["暂排不下的对应报价"])
    margin = Decimal(calc["每单已知余量"])
    if not maximum or not deferred or margin <= 0:
        return ""
    if draft is not None:
        amounts = re.findall(rf"(?:少排|未排|递延|推迟).{{0,10}}?报价(?:为|是|共)?{_N}元", draft)
        if not _CAPACITY_RISK.search(draft) and all(Decimal(v) == pending for v in amounts):
            return ""
    return (
        f"按现有主管复核工时，最多排{maximum}家，每家按已知成本估算剩{_show(margin)}元。"
        f"其余{deferred}家对应报价{_show(pending)}元，可协商分批交付。\n\n"
        f"- 每家已知成本为{_show(Decimal(calc['每单已知成本']))}元"
        f"（经办{_show(work)}小时×{_show(rate)}元、复核{_show(review)}小时×{_show(review_rate)}元、"
        f"其他直接成本{_show(other)}元），报价{_show(price)}元。"
        f"先做{maximum}家预计余{_show(Decimal(calc['按上限排单的已知余量']))}元，尚未扣除未统计的成本。\n"
        f"- {int(count)}家全部做完需复核{calc['整批所需复核小时']}小时，"
        f"现有{_show(pool)}小时，还缺{calc['全部做完还缺复核小时']}小时。\n\n"
        f"建议先核实经办能否安排{calc['按上限排单所需经办小时']}小时，再与客户确认批次。"
        "若要求同期交付，先确认替补主管的工时和时薪，成本只调整替补工时的价差。"
    )


def _sales(q: str, draft: str | None) -> str:
    if not (
        "时间价值" in q
        and "净价值" in q
        and re.search(r"(?:两|2)句.{0,8}(?:回应|回复|话术)", q)
        and re.search(r"跟进(?:问题|提问)|下次.{0,4}问", q)
        and re.search(r"草稿|拟写|话术", q)
        and re.search(r"报告|分析|结论|判断", q)
    ):
        return ""
    values = _values(
        q,
        rf"(?:目前|现有|现在|原先)?每月(?:只|仅)?(?:支付|付|花|费用为|费用){_N}元",
        rf"(?:新方案|我们|我方)?(?:每月|月)?报价(?:为)?{_N}元",
        rf"预计每月(?:少占用|节省|省下)(?:客户)?{_N}小时",
        rf"客户(?:认可|确认)(?:的)?每小时(?:内部)?(?:成本|价值)(?:为)?{_N}元",
    )
    if not values:
        return ""
    old, new, hours, rate = values
    delta, value = new - old, hours * rate
    if min(delta, hours, rate) <= 0 or value * 100 != int(value * 100):
        return ""
    net = value - delta
    hours_at_cost = delta / rate
    if draft is not None:
        claims = re.findall(rf"(?:不足|少于|低于){_N}小时.{{0,6}}(?:转负|负数|亏)", draft)
        if not _SALES_RISK.search(draft) and all(Decimal(v) * rate == delta for v in claims):
            return ""
    threshold = (
        f"每月实际节省{_show(hours_at_cost)}小时恰好抵消差价。"
        if hours_at_cost == hours_at_cost.quantize(Decimal("0.0001"))
        else f"每月抵消差价所需时长约为{hours_at_cost:.2f}小时。"
    )
    return (
        f"新方案每月预计净价值为{_show(net)}元，按节省的时间折算，实际效果待核实。\n\n"
        f"- 月差价为{_show(new)}－{_show(old)}＝{_show(delta)}元。\n"
        f"- 预计时间价值为{_show(hours)}小时×{_show(rate)}元＝{_show(value)}元。"
        f"{threshold}\n\n"
        f"**回应草稿**\n\n"
        f"谢谢您介绍目前的费用，新报价每月多{_show(delta)}元，值得先算清楚。"
        f"按您认可的每小时{_show(rate)}元估算，若每月节省{_show(hours)}小时，"
        f"相当于{_show(value)}元的时间价值，具体还要看实际记录。\n\n"
        "**下次跟进**\n\n下次您愿意选哪个环节，一起核对每月实际能省多少时间？"
    )


def _stages(q: str, draft: str | None) -> str:
    if not (
        all(word in q for word in ("阶段", "工期", "交付物", "验收标准", "合计"))
        and re.search(r"其余|剩余|余下", q)
        and re.search(r"顺序|依次|先后", q)
        and re.search(r"收款|收费|回款", q)
    ):
        return ""
    values = _values(
        q,
        rf"(?:核对|合计|共|总计){_N}份资料",
        rf"第一阶段(?:核对|为|安排)?{_N}份",
        rf"(?:每天|每日)(?:可|能)?核对{_N}份",
        rf"固定(?:服务)?费(?:用)?(?:为)?{_N}元",
        rf"第一阶段验收后(?:收取|收|支付|付){_N}%",
        rf"第二阶段验收后(?:收取|收|支付|付){_N}%",
    )
    if not values:
        return ""
    total, first, daily, fee, a, b = values
    second = total - first
    if (
        min(first, second, daily, fee, a, b) <= 0
        or a + b != 100
        or any(v != int(v) for v in (first, total, daily, fee * a, fee * b))
        or first % daily
        or second % daily
    ):
        return ""
    equal = first * b == second * a
    if draft is not None and not _STAGE_RISK.search(draft):
        contradiction = (
            r"(?:单位|单份|每份).{0,12}(?:低于|高于|更高|更低|不一致|不同)|工作量.{0,6}不.{0,3}匹配"
            if equal
            else r"(?:单位|单份|每份).{0,12}(?<!不)(?:相同|一致|一样)"
        )
        if not re.search(contradiction, draft):
            return ""
    relation = "相同" if equal else ("第一阶段较高" if first * b < second * a else "第二阶段较高")
    return (
        f"共核对{int(total)}份资料，按每日{int(daily)}份顺序完成需{int(total / daily)}天。"
        f"服务费合计{_show(fee)}元，按资料份数折算，两阶段每份对应的服务费{relation}。\n\n"
        "| 阶段 | 资料 | 工期 | 交付物 | 验收标准 | 验收后收款 |\n"
        "|---|---|---|---|---|---|\n"
        f"| 第一阶段 | {int(first)}份 | {int(first / daily)}天 | 首批核对结果 | {int(first)}份逐一核对，数量与范围一致 | {_show(fee * a / 100)}元（{_show(a)}%） |\n"
        f"| 第二阶段 | {int(second)}份 | {int(second / daily)}天 | 第二批核对结果 | {int(second)}份逐一核对，数量与范围一致 | {_show(fee * b / 100)}元（{_show(b)}%） |\n"
        f"| 合计 | {int(total)}份 | {int(total / daily)}天 | 两批核对结果 | 全部资料核对完毕 | {_show(fee)}元 |\n\n"
        "建议逐批确认资料范围及核对结果，验收后按约定比例收款。"
    )


def _verified(question: str, draft: str | None = None) -> str:
    if len(question) > 1800 or _KEEP.search(question):
        return ""
    q = re.sub(r"[ \t]", "", question).replace("％", "%")
    q = re.sub(r"第1阶段", "第一阶段", q).replace("第2阶段", "第二阶段")
    q = re.sub(r"(?<!\d)2句", "两句", q)
    limit = re.findall(r"(\d{1,5})字", q)
    q = re.sub(r"\d{1,5}字", "字", q)
    for render in (_capacity, _sales, _stages):
        if result := render(q, draft):
            if limit and (len(limit) != 1 or len(result) > int(limit[0])):
                return ""
            return result
    return ""


# Replace a defective short calculation only. Leave customised, sound responses
# alone; quoted source material, alternate assumptions and larger jobs are out.
_CAPACITY_RISK = re.compile(
    r"(?:只能|必须|需要|被迫)放弃|(?:锁定|保证|肯定能|承诺).{0,8}\d+元|"
    r"其他成本.{0,8}(?:超出|超过|不超)|"
    r"(?<!不)(?:将|已).{0,8}(?:排入|排在|安排到)(?:下月|下周)|额外支付替补"
)
_SALES_RISK = re.compile(
    r"^(?:计算结果|关键数字|计算过程|[|])|用着.{0,3}顺|您肯定|均来自客户|"
    r"客户(?:已)?确认.{0,8}(?:节省|少占用)|"
    r"(?:保证|承诺|肯定|一定).{0,10}(?:省|盈利|赚)|净赚|净余"
)
_STAGE_RISK = re.compile(
    r"(?:单位|单份|每份).{0,8}成本(?:约|为|一样|相同|\d)|"
    r"比例调整|调整.{0,8}比例|(?:建议|改为|调整).{0,16}\d+%[/／]"
)


def is_advisory_question(question: str) -> bool:
    """Whether this self-contained request can be reviewed before streaming."""
    return bool(_verified(question))


def review_advisory(question: str, text: str) -> str:
    """Enforce the scope of one evidenced calculation in the generated answer."""
    if (
        not text.strip()
        or len(text) > 24000
        or re.search(
            r"反例|原文|原话|不能说|不要说|错误示例|示例错误|拒绝|无法计算|资料不足|~~~|[\x60]",
            text,
        )
    ):
        return text
    body = re.sub(r"(?<=\d),(?=\d{3})|[* \t]", "", text).lstrip("# \r\n")
    body = re.sub(
        r"(?:不必|无需|不能|不应|不要|不代表|无须|避免|不构成|无法).{0,6}(?:放弃|保证|承诺|锁定)",
        "",
        body,
    )
    return _verified(question, body) or text
