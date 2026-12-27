"""Turn-local delivery choices for advisers. Do not retain client facts or quote user text."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolCall, ToolMessage

from octop.infra.agents.threads.advisory_review import settlement_note

# Match what the user asks us to deliver, not a sales channel in the background.
_MESSAGE = re.compile(
    r"(?:给我|只发|只给|仅给|只要|帮我写|写|拟|发我|草拟|压成|简化成|缩成|改成)"
    r"(?:一|1)(?:条|段|封)(?:能|可以|可|直接|发给?|会后|跟进|转发|邀约|加|给|的|客户|老板|对方){0,9}"
    r"(?:微信|短信|消息|邀约|回复)"
)
_SINGLE = re.compile(r"(?:压成|缩成|提炼成|改成|只回|只写|只给(?:我)?|只要|仅用|仅给)(?:一|1)句")
_BODY = re.compile(r"(?:只|仅)(?:给我?|发我?|输出|保留|要|写)[^，。！？\n]{0,26}正文")
_UPDATE = re.compile(r"(?:只|仅)(?:更新|改|补充)(?:判断|结论|这一点|这部分)")
_LIMIT = re.compile(r"(?<!\d)([1-9]\d{0,3})\s*字(?:以?内|以下)")
_FILE = re.compile(r"附件|生成文件|另存|导出|可下载|可打印|html|网页版|word|docx", re.I)
_INTERNAL = re.compile(
    r"(?:另|再|并|同时|还需|附)[^，。！？\n]{0,10}(?:内部(?:判断|底线|分析|说明)|对内)"
)
_PRIVATE = re.compile(r"(?:不|禁止|别|勿|无需)[^，。！？\n]{0,9}(?:内部|对内|底线)")
_BOTH = re.compile(
    r"(?:再|另|并|同时|附|以及|及|外加|还要)(?:写|给|做|出|上|准备|整理|生成|附带)?"
    r"[^，。！？\n]{0,12}(?:报告|计划书|方案|清单|提纲|[一二两三四五六七八九十\d]张.{0,4}表|表格|明细表|文档)"
    r"|(?:报告|方案|清单|提纲|表格|明细表|文档)[，、 ]*(?:再|另|并|同时|附|以及|及|外加|还要)"
)
_TABLE = re.compile(r"(?:[行张小]|测算|明细|对照|对比|汇总)表(?![现达明述态示])|表格|话术卡")
_NO_TABLE = re.compile(r"(?:不需要|不要|别用|不做|无需|不用|禁止)[^，。！？\n]{0,8}(?:表|卡)")
_SPEECH = re.compile(r"异议|台词|对话|模拟|照念|开口|怎么说|口播")


def _dialogue_limit(text: str) -> int:
    if not _SPEECH.search(text) or re.search(r"每(?:段|条|人|步|句|张|页|项|个)", text):
        return 0
    limit = _LIMIT.search(text)
    return int(limit[1]) if limit and int(limit[1]) <= 300 else 0


def inline_advice(text: str) -> bool:
    """A message or a small update is meant for chat, even if the draft is verbose."""
    if _FILE.search(text) or _BOTH.search(text):
        return False
    if _BODY.search(text) or _UPDATE.search(text):
        return True
    if _SINGLE.search(text) or _MESSAGE.search(text):
        return True
    return bool(_dialogue_limit(text))


def answer_in_place(question: str) -> bool:
    """Draft prose via the final answer unless a file or an existing item is requested."""
    return bool(
        (inline_advice(question) or re.search(r"讨论稿|内部稿|面谈稿|话术卡|回访提纲", question))
        and not _FILE.search(question)
        and not re.search(
            r"存到|保存|写入|存为|另存|文件|文档|编辑|原稿|更新到|替换|上传|下载|发送给|发邮件|"
            r"输出到|目录|路径|格式|表格软件|演示文稿|[./\\]|markdown|excel|pdf|xlsx|ppt|txt|csv|json",
            question,
            re.I,
        )
    )


def checked_order(events: Sequence[BaseMessage]) -> dict[str, Any]:
    """Accept retries only when every independent calculation matches in full."""
    if not any(isinstance(m, ToolMessage) and m.name == "check_order_capacity" for m in events):
        return {}
    from octop.infra.taxdesk.capacity import OrderCapacity

    calls: dict[str, ToolCall] = {}
    seen: set[str] = set()
    checked: set[str] = set()
    order: OrderCapacity | None = None
    for msg in events:
        if isinstance(msg, HumanMessage):
            return {}
        if isinstance(msg, AIMessage):
            for call in msg.tool_calls:
                key = call.get("id")
                if key and key in seen:
                    return {}
                if key:
                    seen.add(key)
                if call.get("name") == "check_order_capacity":
                    if not key:
                        return {}
                    calls[key] = call
        if not isinstance(msg, ToolMessage) or msg.name != "check_order_capacity":
            continue
        receipt_id = msg.tool_call_id
        if (
            msg.status != "success"
            or receipt_id not in calls
            or receipt_id in checked
            or len(msg.text) > 8192
        ):
            return {}
        try:
            current = OrderCapacity.model_validate(calls[receipt_id].get("args"))
            if order is not None and current != order:
                return {}
            values = current.compute()
            if "error" in values or json.loads(msg.text) != values:
                return {}
        except (ValueError, ArithmeticError, RecursionError):
            return {}
        checked.add(receipt_id)
        order = current
    if order is None or len(calls) != len(checked):
        return {}
    return {
        **values,
        "经办小时": order.work_hours,
        "复核小时": order.review_hours,
        "复核总池": order.review_pool,
        "经办时薪": order.work_rate,
        "复核时薪": order.review_rate,
    }


def order_input_conflict(question: str, values: dict[str, Any]) -> bool:
    """A correct calculation can still use a superseded quote or workload."""
    from decimal import Decimal

    text = re.sub(r"\s+", "", question)
    change = r"(?:改为|改成|调为|调整为|更正为|涨到|加到|改到|降到|提到)"
    amount = r"\d{1,8}(?:\.\d{1,4})?"
    quote = re.search(
        rf"(?:单价|报价|每[家店单](?:出|报|收)?|愿意出)"
        rf"(?:(?:(?:从|由)?{amount}元?)?{change}|是|为)?({amount})元",
        text,
    )
    if quote and Decimal(quote[1]) != Decimal(values["每单报价"]):
        return True
    other = text if not quote else text[: quote.start()] + text[quote.end() :]
    if re.search(rf"(?:{change}|不是|并非|更正|纠正).{{0,6}}{amount}元", other):
        return True
    for role, key in (("经办", "经办小时"), ("复核|主管", "复核小时")):
        actual = re.search(rf"(?:{role})(?:实际)?(?:用了|用时|耗时|实耗)({amount})小时", text)
        if actual and Decimal(actual[1]) != values[key]:
            return True
    return False


def order_brief(events: Sequence[BaseMessage], question: str = "") -> str:
    """Recheck one current-round receipt. Only calculated numbers enter the hint."""
    values = checked_order(events)
    if not values or order_input_conflict(question, values):
        return ""
    note = (
        f"本次排期校验：按每单{values['每单报价']}元，已知成本{values['每单已知成本']}元，"
        f"余{values['每单已知余量']}元。全做{values['总单数']}单的理论余量{values['整批理论余量']}元。"
        f"已完成{values['已完成单数']}单，复核剩{values['剩余复核小时']}小时，"
        f"最多再排{values['还能接的单数上限']}单，连已做和试单共不超{values['含已完成的单数上限']}单。"
        "只按本轮这组数，不另外假定总量。"
        "上一份话术只是草稿，不能声称已发送或已签约。非应邀，不另设价格目标或替客户选日期。"
    )
    if not values["经办工时总量已核"]:
        note += "经办时间未核，不能向客户承诺数量、接受订单或排进下月。"
    if values["全部做完还缺复核小时"] != "0":
        note += (
            f"全量还差复核{values['全部做完还缺复核小时']}小时。"
            f"排满后余{values['排至上限后剩余复核小时']}小时，"
            f"比再加一单所需少{values['突破上限再做一单还缺复核小时']}小时。不要把余数当缺口。"
            "只节约经办不解复核瓶颈。复核能力不变就不扩量。"
            "客户坚持全量按期且缺口补不上，明确不接整单。"
        )
    return note


def advisory_brief(role: str, question: str, *, followup: bool) -> str:
    """Return trusted style instructions only. Never promote conversation text to system."""
    parts: list[str] = []
    if answer_in_place(question):
        parts.append(
            "用户要直接可用的文字，只在最终回复写完整稿，不另写文件。严禁说明有无生成文件、保存路径、格式或下载。"
        )
    if followup:
        parts.append(
            "接续同一客户时，只沿用用户给的事实和已同意的动作。新口径覆盖旧口径。上轮助手的示例、提议、"
            "称呼、时点和数字不是客户确认。换客户重新起算。用原编号定位，只交这次点名的部分。"
        )
    if role == "kxcz-growth-advisor":
        if re.search("复核|工时|实耗|接单|加价|每店加|加班|小时", question):
            parts.append(
                "同价同耗的订单按本轮及尚有效的用户数据核算；工具可用且字段齐全时先用 check_order_capacity。"
                "按用户提出的整批数量计算，不能把举例的单店再加到总数里。"
                "复盘用实耗覆盖预计，原始工时池不预扣已完成量。只采用本轮成功回执。"
                "分批的延期金额只认暂排不下的对应报价，不能称损失。列明每单余量、整批理论余量、总上限与工时缺口，区分已做和还能做。"
                "复核替补只调价差，零价差不加成本，不假设有外援。不要另设成本红线或自编第二套工时。"
                "只给一项首选动作和一个停止条件，不附问卷；试做占用同一份工时，计入本批。"
                "未排订单仅有报价，不能计收入。读到成功回执且输入无误就直接交稿。"
            )
        if "首访" in question or "拜访" in question:
            parts.append(
                "指定十问时首问直接问赚了多少，不能只问手上有多少钱；每问附可查材料。"
                "只给编号、老板问句和回答依据三列，每格只问一件事，不编成交额、时长、称呼或对方反应，最后一问用当场能做的核对动作。"
            )
            if re.search("网店|电商|直播", question):
                parts.append(
                    "谈利润时让老板从一单问起，证据明确列出商品成本、退货、平台扣费、物流与人工。"
                    "用老板能听懂的话把赚多少与银行收多少分开，用订单号串起订单日、结算日、银行入账日，单号和批次并非日期。先查一笔回款能否对上，成本不清不说盈亏。表完即止，不附说明或反问。"
                )
        if followup and _SINGLE.search(question):
            parts.append(
                "收尾只邀请对方用现有材料当场核一件事。已给定的事实直接沿用。"
                "不要杜撰姓名，不另选店铺或月份，不要把当场能做的核对改成索要资料、预约下一次或保证下次给结论，控制在五十字。"
            )
        if re.search("应收|次月|到账|回款|税负变化", question):
            if re.search("两张|两份|2张", question) and "表" in question:
                parts.append(
                    "全篇只建两张表，标题按上次编号和主题写，如第几问·利润、第几问·税负变化。回款与利润合在同一张表，退货仅在收入行抵减一次。"
                    "应收不能当收入或其上限。不要另加口播、第三张表或补件问卷。"
                )
            if re.search("测算|表格|利润|盈亏|赚亏|毛利", question):
                parts.append(
                    "核算按三种口径分栏或分行。回款按订单、批次、平台代扣和银行入账勾对，"
                    "不能用确认收入减到账算未收。利润另填扣除退货后的确认收入、对应商品成本和各项费用，"
                    "毛利只减对应营业成本，算经营结果再扣未计入的费用。退款、费用各扣一次，缺项不填零。"
                    "税负比较先固定主体、期间和税种，原申报与复核税额并列，差额只比同口径金额。"
                    "比例另列可比基数，缺分母或分母为零就留空，比例与调整因素不进金额合计。"
                    "表内用项目名表达关系，避免引用易变化的行号。"
                )
            parts.append(settlement_note(question, refund=False))
            parts.append(
                "现金差额与收入、利润、税额分开。核实不同期间回款是否重叠；同批应收减去各段独立回款，"
                "余额先待查，不能从已收中再扣晚收。缺项留待填，不能承诺核一笔就能确定赚亏。"
            )
    elif role == "kxcz-tax-consulting-proposal":
        parts.append(
            "只按现有材料写。区分口述、申请、批准、银行转出、收讫和冲账。跨期剔除后的余额仍须逐笔匹配，"
            "不能报成该批实付或未退上下限。不能推算批准金额。未通过与已批准部分全付可以并存。"
            "上月、本月照原话，不可将已明确的期间列为未知。不能把口述说成已看过单据。两笔业务先核是否关联，再谈是否冲抵。"
            "收口沿用相同状态，下结论之前检查取样范围和留场限制。"
        )
        if re.search("跨月|前月|上月|退款|申请额|退了|没退", question):
            parts.append(settlement_note(question, refund=True))
            parts.append(
                "首次诊断只推荐一个小范围服务，不在证据不足时建议维持或暂停授信，不承诺见效时间。"
                "跨期核对只写算式和证据能支持的话。银行转出总额减去已知跨期款，余数只能写成"
                "“待匹配的银行转出”，不能改称本批已付、可归属、已退款或凭据实付。"
                "申请额减待匹配转出得到的差额只待解释，不能猜它包含哪些状态，不能报未退区间。"
                "从申请台账选一笔状态未明的记录，按单号追审批、银行及其他渠道出款、收款人收讫凭据和应收冲减。"
                "没有给过具体单号、金额或争议，就用选择标准，不要编造老板点名的争议单。"
                "不能用一笔解释整体主因。口述数先标来源与状态，不同状态不要共用一个差额。"
                "只有录音文字时，三方均为口述。不要列证据层级，不把台账、流水当现有证据。"
                "问什么只给两个短问句，一问核退款口径，一问核退货方是否关联应收与账期。每问仅一个问号，不假定欠款人身份。写完即止，不另谈报价或税项。"
            )
        if re.search("建议书|咨询方案|内部讨论稿|内部比选|服务范围", question):
            parts.append(
                "客户说能提供，写成待收到并核对，不写已收到。未明确约定的费用、交付日和缺件处理"
                "都不是成交条件。变更范围先核工作量和价格，再经双方确认，不能自行按低一档结算。"
                "核对日以用户明确约定为准。未约定时不能默认截至停工日，提醒核对后续收款。证据未齐不能预判差额主因。口头底价不作报价依据。已明确生效的合同条款按原约定，不能擅自改写。"
            )
        if "内部" in question and "范围" in question:
            parts.append(
                "内部比选用一张简表、一个明确推荐及分工核对清单，缺件时说明降级条件。"
                "各档限定同一组客户指定的项目，只改变核查深度。未给人天、排期、到件日期一律待核，"
                "不列估算工日或倒排日期。客户会议仅说明用途。缺件时只建议缩小范围，先核对生效的咨询协议，没约定的变更经内部核价、双方确认范围费用与交期后再做。分工清单写完即止，开头不预报人数，排期未经核实不能断言可完成或做不完。"
            )
        if "不能带走" in question:
            parts.append(
                "选择样本必须有来源，不预设已退款或发生争议。任何资料包括索引和脱敏摘录均不离场，只由客户保管。样本的状态从原记录照录，已办结也有对应选项，证据不足标待核，不用封闭的枚举。"
                "核查步骤写进表格，审批、出款和收讫要逐项核对，查银行和其他渠道、收款人到账凭据及应收冲减。跨期总额可能对应多笔。"
                "若找不到指定状态样本，改查一笔现有记录并注明缺口。共同汇总从两人都结束后开始。"
                "只给时长时用相对时间，不指定上午或下午。保留账期的原词，不要写成放款。"
                "即使资料齐全也要区分抽样和全量；老板结尾逐句对应两项不能做的判断。如前文在核退款与账期，第一句明确不能报全月未退金额，第二句明确不能决定是否继续给经销商账期。不预约返场。"
            )
        if _BODY.search(question) or re.search("发给?老板|客户稿|对外版", question):
            parts.append(
                "对外正文从客户的决定起笔，到请客户确认范围或对接人即止。删除内部信息，"
                "正文只留三小段，直接写客户先决定什么、已有材料能核出什么、下一步请谁配合。"
                "客户只说能给合同和收款记录时，其他单据均属未确认，不能写成答应提供。"
                "签证或其他缺件单独标待核，不把其他项目、工作量人天、法律事项或另行服务抄进来。"
                "范围收窄后删掉上轮未选的档位和附加成果，只写获准的成果。不擅定截止日、交付日和报价，不增加复查或其他服务。"
                "确认范围不等于委托开工，不许写确认后即进场、倒排会议、另交确认单或保证收回。"
            )
            if re.search("回款梳理|收款核对", question) and re.search(
                "只同意|只批准|仅同意|仅限", question
            ):
                parts.append(
                    "仅核对回款时只承诺一份回款对照表，逐笔列合同依据和已收款，缺件在对应行标注。严禁独立的签证变更影响清单、委托后跟进或擅定验收方式。"
                )
    elif role == "kxcz-sales-coach":
        parts.append(
            "只按当下谈话阶段说话。不预设有自动拦截、已获试用或定了具体哪天。演示默认现编数据，"
            "拒用真资料时脱敏旧单也不行。不得虚构等待时长、占比和效率，不擅自承诺免费或另收费。"
            "用户提到客户不愿加钱时，说先验证能不能减少内部返工，不能说不另收费或免费。"
            "主管追问标错算谁的时，第一句交代完整责任链，经办查原单，误标退回更正，主管按原流程复核后放行。"
            "解释不清的疑点保留为待核项，不代人揽责或免责。内部件只在内部流转，客户同意也不改变用途。"
            "提问保持中性，不假定客户各组有分歧或演示已经省时。客户不愿付费时，口播先承认客户不愿再花钱，接着邀他验证内部能否减少返工，别用另说、另谈、另一回事搪塞。"
        )
        if re.search("几步|第.{1,4}步|[一二三四五六七八九十0-9]步", question):
            if not re.search(r"(?:[一二两三四五六七八九十半\d]+)(?:分钟|小时|刻钟)", question):
                parts.append("没有时长预算，不出现总时长或各步骤分钟数。")
            parts.append(
                "按步骤逐项写能直接说的话和推进信号。打断时从当下那一步接话。"
                "只交一张表，每步一行，列为步骤、我说的话、看到什么才继续。打断后不重排前面的步骤。"
                "给了剩余时间才分配分钟并核对合计，不替对方定下次时间。表后立刻停止。"
                "保留现有复核范围，不能说主管只看某几项。没有实测就不算增收。"
                "演示用完全虚构的一对输入，只改一个参数。上次的错误只借参数类别，错值、对值也必须由演示人现编，不能问真实取值。不得引用税率或政策阈值。"
                "现场验证只问参数类型，绝不索要上次的对值、错值和数据。表格里禁止写换行标签和占位符，每步话术至多两短句，收口只邀对方看一次模拟结果，不要求真账试用、升单、测算回本或接受报价。"
            )
    if _BOTH.search(question):
        parts.append("每项交付都要完成，按要求分区，不能只写其中一项。")
        return "".join(parts)
    if _MESSAGE.search(question) and _PRIVATE.search(question):
        parts.append("只交外发内容，不得提内部判断、底线、成本、人员排期或余量。")
    elif role == "kxcz-growth-advisor" and _MESSAGE.search(question) and _INTERNAL.search(question):
        parts.append(
            "严格按指定顺序把外发和内部内容分开。微信在前时，第一行直接从可发的话开始，最多三短句，"
            "下一段用“内部底线”标记，限一个短段，写清单笔和全做的理论余量、瓶颈和不接的条件。"
            "总共只交这两段，禁止列表、表格、加标题或追问。未经确认不接受报价，不承诺数量。"
        )
    elif _MESSAGE.search(question) and _INTERNAL.search(question):
        parts.append("按用户要求分开写可发送的消息和内部说明，二者均须交付。")
    elif _SINGLE.search(question):
        parts.append(
            "只写一句普通人可以当场说出口的话，只用一个句末标点，之后立刻停止。"
            "不要引号、标题、解释、承诺和追问清单。"
        )
    elif _MESSAGE.search(question):
        parts.append(
            "只回一段能复制的自然口语，不加标题、引号、假名、分析、签约暗示或第二个版本。"
            "只延续用户明确同意的下一步。不默认上门或试用，只说了周就不指定星期几，没定时间先问哪天方便。不要重提采购，只确认已同意的动作。"
            "只同意复看，就只感谢并征询那位复看人的时间，不要求对方出题、准备数据或确认新任务，不能要求其他人出席、重述脚本或假定已经演示。"
        )
    elif _UPDATE.search(question):
        parts.append("只列更新结果及点名的核对动作，省略更正记录、旧数字、示例话术、方案和追问。")
    elif _BODY.search(question):
        parts.append("只交正文，首尾均不得有起草说明、假设清单、内部复核项或交付提示。")
    elif _TABLE.search(question) and not _NO_TABLE.search(question):
        parts.append(
            "表或卡片从第一行表头或卡名起笔，最后一格结束。不要复述格式或列数。"
            "每格只留一句，只能有一个句末标点，不加引号。每人用不同的业务动作和判断依据。"
        )
        if role == "kxcz-sales-coach":
            parts.append(
                "分角色时，每个演示开场都明确由自己现编一笔，合伙人重点看各组能否按同样标准复核。初次微信只问一个容易回的问题，问号后立即换格，不索取样本、不邀约发送任何资料。"
                "验证用现编的例子，不能把旧单、原件或脱敏资料当演示样本。"
            )
    if limit := _dialogue_limit(question):
        target = max(1, limit * 2 // 3)
        parts.append(
            f"短对白全篇向{target}字以内收紧，含标点。已有异议不用复述，"
            "短对话只写我方逐人回应及用户要求的下一步，每句一个动作，说完即止。"
        )
    return "".join(parts)
