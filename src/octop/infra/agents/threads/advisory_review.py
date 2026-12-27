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


def settlement_note(question: str, *, refund: bool) -> str:
    """Check only three explicitly labelled, same-unit amounts, never conversation history."""
    if len(question) > 1800 or re.search(
        r"外币|美[金元]|港[币元]|欧元|预计|可能|举例|假设|原文|照抄|翻译|[负−－+-]", question
    ):
        return ""
    amounts = list(_AMOUNT.finditer(question))
    if "@" in question or len(amounts) != 3 or len(re.findall(r"万元?|元", question)) != 3:
        return ""
    shape = _AMOUNT.sub("@", question)
    a, b, c = map(_amount, amounts)
    if min(a, b, c) <= 0:
        return ""
    if refund:
        request = re.search(r"申请(?:金额|额)(?:是|为)?@|@，?(?:是|指)(?:退款)?申请额", shape)
        transfer = re.search(
            r"(?:出纳|银行)[^@。]{0,12}@(?:里|中|内)(?:有|包含|含)?@(?:属于|是|为)(?:上|前)月申请",
            shape,
        )
        if not request or not transfer or "没退" not in shape:
            return ""
        # The bank pair can precede the application. Never assign an amount
        # to both fields when the two descriptions overlap.
        if transfer.end() <= request.start():
            a, b, c = c, a, b
        elif request.end() > transfer.start():
            return ""
        if c > b or b - c > a:
            return ""
        return (
            f"只核差异（元）：转出{_show(b)}减已知跨期{_show(c)}，剩{_show(b - c)}待匹配。"
            f"申请{_show(a)}与待匹配转出的账面差{_show(a - b + c)}只待查。"
            "不是已匹配实付或未退余额，两笔金额都不得当作已核定。"
        )
    if not (
        re.search(
            r"同(?:一批|批)[^@。]{0,12}应收(?:金额|款|为)?@[^@。]{0,10}本月(?:银行)?(?:实际)?到账@"
            r"[^@。]{0,8}@(确认|已确认)(?:在|于)?(?:次|下)月到账",
            shape,
        )
        and b + c <= a
    ):
        return ""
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
