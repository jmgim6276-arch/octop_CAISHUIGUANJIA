"""Narrow checks for finished adviser copy, shared by streaming and history."""

from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_review import settlement_note
from octop.infra.agents.threads.user_request import plain_text_task, user_request_text

_COPY = re.compile(
    r"照抄|原句|原样|逐字|引用|翻译|改错|批改|按模板|原文|润色|编辑|另存|文件|反例|纠错"
)
_PITCH = re.compile(r"话术卡|微信.{0,24}演示|演示.{0,24}微信")
_FORWARD = re.compile(r"报告[^。！？\n]{0,10}(?:转?发给|发到|外发|转给|转发)[^。！？\n]{0,8}客户")
_PRIVATE = re.compile(r"内部(?:用|看|流转|线索|报告|风险|参考)|仅供内部|只(?:作|供|限|在)内部")
_OTHER = re.compile(r"换(?:一家|客户|个客户)|另(?:一家|一份)|新客户|对外版|客户版|公开版")
_DRAFT = re.compile(r"内部讨论稿|内部比选稿")
_FEE = re.compile(
    r"(?:也|并且|并|而且|、|，)?(?:不(?:再|另行|另外|额外|另)?收(?:取费用|费|钱)|免费提供|无需付费)"
    r"(?=[，。、；！？\s|或])"
)


_SHARED_DIFFERENCE = re.compile(
    r"(^|[|，。；：！？\n])([ \t]*)(?:约|大约)?[0-9][0-9,.]*[ \t]*(?:万|亿)?元?"
    r"(?:与|和|比|跟)另(?:外)?(?:两|二|2)(?:个|项|笔|组)?(?:数(?:字|据)?|金额|款项|口径)"
    r"(?:相差|差额(?:为|是)?|差了?)(?:约|大约)?[0-9][0-9,.]*[ \t]*(?:万|亿)?元?"
    r"(?=[ \t]*(?:[|，。；！？\n]|$))"
)


_LIMIT_CLAIM = re.compile(
    r"(^|[，,；;。\n|：:])([ \t]*)(应退(?:部分|金额|总额|合计)|(?:本期|本批|当期)实付(?:额|金额|总额)?)"
    r"(?:只会|一定|必然|肯定|就|应)?(?:低于|小于|少于|不到|至多|最多|不会超过|不超过)"
    r"[ \t]*([零〇一二两三四五六七八九十百千万亿\d.点]{1,24}(?:万元?|亿元?|元))"
    r"(?=[ \t]*(?:[，,；;。！？\n|]|$))"
)


def _refund_bounds(question: str, text: str) -> str:
    # Only a stated application or mixed bank figure from a preliminary
    # interview, not a verified ledger, a written ceiling or a quotation.
    if not re.search("初访|口述|录音|访谈|文字节选", question) or re.search(
        "上限|最高|限额|不得超过|全渠道|全部渠道|已核|已对账|约定|承诺|原样|翻译|反例", question
    ):
        return text

    def replace(match: re.Match[str]) -> str:
        if re.search(
            r"(?:不能说|不能认定|反例|原话|不得推断)[：:，,]?$",
            text[max(0, match.start() - 10) : match.start()],
        ):
            return match[0]
        source = "申请" if match[3].startswith("应退") else "银行"
        amount = match[4]
        if not re.search(
            source
            + r"[^，。；！？\n]{0,12}?"
            + r"(?<![零〇一二两三四五六七八九十百千万亿\d.点])"
            + re.escape(amount)
            + r"(?![零〇一二两三四五六七八九十百千万亿\d.点])",
            question,
        ):
            return match[0]
        note = (
            "应退金额需要核实每笔申请的处理结果"
            if source == "申请"
            else "本批实付需要按单号核对各渠道出款和收讫"
        )
        return match[1] + match[2] + note

    return _LIMIT_CLAIM.sub(replace, text)


def _cross_period_refunds(question: str) -> bool:
    return (
        "申请" in question
        and bool(re.search("退款|退了|应退|退回|实退|售后退", question))
        and bool(re.search("银行|出纳", question))
        and bool(re.search("跨期|跨月|前月|前期|上期|上上月|以前月份", question))
    )


_SALUTATION = re.compile(
    r"^(?P<title>[\u4e00-\u9fff]{1,2}(?:总|董|经理|先生|女士|老师))(?P<sep>[，,、！!])"
)
_DAY = r"(?:[0-9]{1,3}|[一二三四五六七八九十]{1,3})"
_MATERIAL_DUE = re.compile(
    rf"第\s*({_DAY})\s*个?工作日前(?:收到)?(签证单|验收单|收款记录|银行流水|合同|资料|发票)(?:到齐|齐备|补齐)"
)


def _workday(day: str) -> int:
    digits = "零一二三四五六七八九"
    if day.isascii():
        return int(day)
    if day in digits and len(day) == 1:
        return digits.index(day)
    if not re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", day):
        return 0
    tens, _, ones = day.partition("十")
    return 10 * digits.index(tens or "一") + digits.index(ones or "零")


def _align_material_cutoff(text: str) -> str:
    # Reject a fallback decision later than its own delivery. Bind the scope
    # change to the explicit evidence cutoff without inventing a new date.
    due = _MATERIAL_DUE.findall(text)
    if len(due) != 1:
        return text
    day, item = due[0]
    cutoff = _workday(day)
    if not cutoff:
        return text

    def fallback(match: re.Match[str]) -> str:
        span = text[: match.start()].rsplit("\n", 1)[-1]
        deliveries = re.findall(rf"第\s*({_DAY})\s*个?工作日交(?:付)?", span)
        if any(cutoff <= _workday(d) < _workday(match[1]) for d in deliveries):
            return f"若{item}未按前述期限到齐"
        return match[0]

    return re.sub(
        rf"若{item}到第\s*({_DAY})\s*个?工作日仍未齐(?=[，,](?:交付)?降级)",
        fallback,
        text,
    )


_COLLECTION_CHECK = "仅核实同批回款。"


def _shop_interview(question: str) -> bool:
    return bool(
        re.search("网店|电商|直播带货|线上店铺", question)
        and re.search("利润|赚赔|盈亏", question)
        and re.search("拜访|访谈|首访|面谈", question)
        and re.search("拿什么|材料|凭证|依据|证据|底稿", question)
    )


def _interview_table(text: str) -> str:
    # Only edit the evidence column of a generated interview worksheet.
    lines = text.splitlines()
    evidence = ask = -1
    width = 0
    for i, line in enumerate(lines):
        if not line.startswith("|") or not line.endswith("|") or "\\|" in line:
            width = 0
            continue
        cols = line.split("|")
        if width != len(cols):
            width = len(cols)
            ask = next((k for k, x in enumerate(cols) if re.search("老板.*问|问题|提问", x)), -1)
            evidence = next(
                (k for k, x in enumerate(cols) if re.search("拿什么|材料|凭证|依据|证据|底稿", x)),
                -1,
            )
            continue
        if min(ask, evidence) < 1 or ask == evidence or "?" not in line and "？" not in line:
            continue
        if re.search("利润|赚|赔|亏|毛利", cols[ask]):
            data = re.sub(
                "收入按结算单口径", "按履约记录核对收入归属，结算单用于核对回款", cols[evidence]
            )
            if not re.search(
                "商品成本|货品成本|采购成本|进货成本|销售成本|出库成本|进货价|营业成本", data
            ):
                data = (
                    data.rstrip(" ，。；")
                    + "。再核对同批商品的出库成本和退货入库记录，成本未核清前先不判断盈亏。 "
                )
            cols[evidence] = data
        lines[i] = re.sub(
            r"跨期(?:回款|到账)(?:一定|必然)?会影响当期利润",
            "回款跨期只说明到账时间不同，利润归属要另核履约和成本",
            "|".join(cols),
        )
    return "\n".join(lines)


# Fallback openings are questions and demonstrations, never assertions about
# prior contact, the prospect's records, or a specific feature's performance.
_AUDIENCES = {
    "老板": ("您最想先省下哪一步复核时间？", "挑一笔模拟业务，咱们对比前后需要您亲自看的步骤。"),
    "主管": ("哪类业务最常需要您退回重做？", "请您先定验收标准，再看新人能否找出需要复核的地方。"),
    "经办": (
        "您平时最费时间的是找材料还是等复核？",
        "咱们用一笔模拟业务，看看哪一步能少来回确认一次。",
    ),
    "合伙人": (
        "您判断一项服务值不值得做，最看重交付工时还是复核风险？",
        "咱们拿一笔模拟业务算算团队投入，再看哪些判断仍需合伙人把关。",
    ),
}


def _opening_rows(question: str, lines: list[str], rows: list[int]) -> None:
    if not re.search("四行|4行|四类|四种", question) or not all(k in question for k in _AUDIENCES):
        return
    if not re.search("代账|财税|会计", question) or re.search(
        "不要.*(?:演示|微信)|不写|去掉|删掉|排除|只写", question
    ):
        return
    cells = [lines[i].strip().split("|")[1:-1] for i in rows]
    if len(cells) not in (5, 6) or any(len(row) != 3 for row in cells):
        return
    head = cells[0]
    if (
        "微信" not in head[1]
        or "演示" not in head[2]
        or not re.fullmatch(r"[:\s|-]+", lines[rows[1]])
    ):
        return
    seen: set[str] = set()
    for row in cells[2:]:
        roles = [k for k in _AUDIENCES if k in row[0]]
        if len(roles) != 1 or roles[0] in seen:
            return
        seen.add(roles[0])
    if not re.search("催|上次|之前|曾经", question):
        for i in rows[2:]:
            lines[i] = re.sub(
                r"(?:上次|最近)被客户催了?[一两二三四五六七八九十\d]+(?:遍|次)的那张单",
                "如果客户催单",
                lines[i],
            )
    for role in _AUDIENCES.keys() - seen:
        greeting, demo = _AUDIENCES[role]
        index = rows[-1] + 1
        lines.insert(index, f"| {role} | 您好，{greeting} | {demo} |")
        rows.append(index)


def _proposal_terms(question: str, text: str) -> str:
    # A promise to supply evidence is not confirmation that it was received.
    if re.search("可(?:以)?提供|能提供|可补交", question) and not re.search(
        "已(?:经)?(?:交|发|提|收|拿到)|收到|给了|交了", question
    ):
        text = re.sub(
            r"(^|[|。\n])([ \t]*)已提供的([^|，。；\n]{1,30})(?:即可|就能)启动",
            r"\1\2收到并核对\3后可启动",
            text,
        )
    # Approval for scope or the underlying project is not approval for our fee.
    # Follow the latest fee-specific statement, including later contract amendments.
    pending = False
    for clause in re.split(r"[，,；;。！？\n]", question):
        if re.search(r"底价|报价|收费|费用|咨询费|计价|定价", clause) and re.search(
            "未核|没核|待核|未批|随口|没定|待批|未确认|未获批|未审批", clause
        ):
            pending = True
        elif re.search(
            r"(?:费用|报价|咨询费|收费|计价|定价).{0,10}(?:已批|已同意|已确认|已签|已生效|已约定)"
            r"|(?:双方约定|按合同|已签约|已确认|已签订).{0,16}(?:费用|报价|咨询费|收费|计价|按第.{1,3}档结算)"
            r"|(?:咨询协议|咨询合同|变更协议|变更计价条款)已(?:签|生效)|^已签约",
            clause,
        ):
            pending = False
    if pending:
        text = re.sub(
            r"(^|[，；。\n])费用按第[一二三四五六七八九0-9]+档结算(?:，这条要写进建议书)?(?=[。；\n]|$)",
            r"\1调整后的费用须先经内部核价，再由双方确认",
            text,
        )
    if (
        re.search("股东会|董事会|汇报会", question)
        and re.search(
            r"(?:排期|工期|交期|交付日).{0,14}(?:未核|未知|未定|待核)", question + "\n" + text
        )
        and not re.search(r"已确认(?:交期|工期|排期)|(?:交期|工期|排期)已确认|已承诺", question)
    ):
        text = re.sub(
            r"(?<![不未否])能在(股东会|董事会|汇报会)前(同时)?回答",
            r"以\1为目标，需先核实到件时间和复核工时，再确认届时能否回答",
            text,
        )
    return text


def _settlement_tables(text: str) -> str:
    # A ratio, a tax-base adjustment and a payable amount are not additive.
    # Only edit arithmetic cells when the table itself supplies the context.
    blocks = text.split("\n\n")
    for index, block in enumerate(blocks):
        if not block.lstrip().startswith("|"):
            continue
        rows = block.splitlines()
        mixed = bool(re.search("税负率|税率|计税依据|优惠是否", block))
        refunds = bool(re.search("退款|退货", block) and "确认收入" in block)
        selected = {
            int(m[1]): m[2]
            for entry in rows
            if (m := re.match(r"^\|\s*(\d{1,3})\s+([^|]+)\|", entry))
        }
        for pos, row in enumerate(rows):
            fields = row.split("|")
            if len(fields) < 4 or fields[0].strip() or fields[-1].strip():
                continue
            label = fields[1].strip(" *")
            if mixed and re.fullmatch(r"税负(?:变化|差额)?合计|税费合计", label):
                for col in range(2, len(fields) - 1):
                    if fields[col].strip() in {"上述各行相加", "以上各行加总", "上列求和"}:
                        fields[col] = " 仅合计同口径且未重复的税费金额，比例和调整项单列 "
            if re.fullmatch(r"(?:\d{1,3}\s+)?(?:已赚未收|未收金额|应收余额)", label):
                for col in range(2, len(fields) - 1):
                    pair = re.fullmatch(r"第(\d{1,3})行减第(\d{1,3})行", fields[col].strip())
                    if (
                        pair
                        and "确认收入" in selected.get(int(pair[1]), "")
                        and re.search("已收|回款|到账", selected.get(int(pair[2]), ""))
                    ):
                        fields[1] = re.sub("已赚未收|未收金额|应收余额", "待核销款项", fields[1])
                        fields[col] = " 按订单逐笔核对结算、代扣和实际入账，确认后再填余额 "
            if refunds and "毛利" in label:
                for col in range(2, len(fields) - 1):
                    formula = re.fullmatch(
                        r"第(\d{1,3})行减第(\d{1,3})至(\d{1,3})行", fields[col].strip()
                    )
                    if not formula:
                        continue
                    revenue, first, last = map(int, formula.groups())
                    if "确认收入" not in selected.get(revenue, "") or not any(
                        first <= k <= last and "退款" in v for k, v in selected.items()
                    ):
                        continue
                    fields[1] = re.sub("经营毛利|毛利", "毛利", fields[1])
                    fields[col] = " 已扣除退货退款的确认收入减对应营业成本 "
                    if col == len(fields) - 3:
                        fields[col + 1] = " 退款不重复扣，期间费用另列。口径未核清前不判盈亏 "
            rows[pos] = "|".join(fields)
        blocks[index] = "\n".join(rows)
    return "\n\n".join(blocks)


def copy_request(messages: object) -> str:
    if not isinstance(messages, (tuple, list)):
        return ""
    for index in range(len(messages) - 1, -1, -1):
        msg = messages[index]
        if isinstance(msg, ToolMessage) and (
            msg.name not in {"read_file", "ls", "glob"}
            or (isinstance(msg.artifact, dict) and msg.artifact.get("kxcz_deliverables"))
        ):
            return ""
        if isinstance(msg, HumanMessage):
            q = user_request_text(msg)
            # A quoted objection in a rehearsal does not authorise forwarding.
            if (
                _FORWARD.search(q)
                and re.search("话术|对话|演练|模拟|怎么回", q)
                and not (_COPY.search(q) or _OTHER.search(q))
                and plain_text_task(msg, _FORWARD.sub("报告", q))
            ):
                for earlier in reversed(messages[:index]):
                    if isinstance(earlier, HumanMessage):
                        text = user_request_text(earlier)
                        if _OTHER.search(text) or earlier.additional_kwargs.get(
                            "customer_id"
                        ) != msg.additional_kwargs.get("customer_id"):
                            break
                        if "报告" in text:
                            if _PRIVATE.search(text):
                                return "仅供内部。" + q
                            break
                return q
            if not plain_text_task(msg, q) or _COPY.search(q):
                return ""
            # Multi-recipient tables need their own checks even when each
            # recipient is to receive one message.
            if _PITCH.search(q) and re.search("表格|行表|列表|张表|话术卡", q):
                return q
            if re.search("一条.{0,8}微信|一段.{0,8}微信|会后微信|微信短讯", q):
                # Do not invent an addressee. A name in an assistant example
                # or an unrelated customer's conversation is not user evidence.
                for earlier in reversed(messages[: index + 1]):
                    if not isinstance(earlier, HumanMessage):
                        continue
                    if earlier.additional_kwargs.get("customer_id") != msg.additional_kwargs.get(
                        "customer_id"
                    ):
                        break
                    info = user_request_text(earlier)
                    if re.search(
                        r"[一-鿿](?:总(?!计|价|是|共|数)|董|经理|先生|女士|老师)", info
                    ) or earlier.additional_kwargs.get("octop_inbound_attachments"):
                        return ""
                    if _OTHER.search(info):
                        break
                return "未提供称呼。" + q
            if settlement_note(q, refund=False):
                return q
            # Only the immediately preceding user brief may establish the
            # collection-only scope for a request to shorten the closing line.
            if (
                "最后一问" in q
                and re.search("一句|一问压缩", q)
                and not re.search(r"成本|利润|盈亏|新客户|换客户|\d", q)
            ):
                prev = next(
                    (m for m in reversed(messages[:index]) if isinstance(m, HumanMessage)), None
                )
                if (
                    prev
                    and prev.additional_kwargs.get("customer_id")
                    == msg.additional_kwargs.get("customer_id")
                    and not prev.additional_kwargs.get("octop_inbound_attachments")
                    and settlement_note(user_request_text(prev), refund=False)
                ):
                    return _COLLECTION_CHECK + q
            return (
                q
                if _cross_period_refunds(q)
                or _PITCH.search(q)
                or _DRAFT.search(q)
                or _shop_interview(q)
                else ""
            )
    return ""


def checked_copy(question: str, text: str) -> str:
    if not question or not text or len(text) > 24000 or "~~~" in text or "\x60\x60\x60" in text:
        return text
    if question.startswith("未提供称呼。") and len(text) <= 480:
        text = _SALUTATION.sub("您好，", text, count=1)
    if _shop_interview(question):
        text = _interview_table(text)
    if _DRAFT.search(question):
        text = _proposal_terms(question, _align_material_cutoff(text))
    if (
        question.startswith(_COLLECTION_CHECK)
        and len(text) < 320
        and not re.search(
            "不判|不能|不承诺|不保证|不可|无法|不足以|先不|不下结论|不确定|缺成本", text
        )
        and re.search(
            r"(?:下次|直接|一定|保证|就能)[^。！？\n]{0,20}(?:赚是赔|赚还是赔|盈亏|赚没赚|利润)",
            text,
        )
    ):
        return "老板，咱们今天就对着这批结算单和银行流水，逐笔核对到账月份，把没对上的款项列出来，您看行吗？"
    if settlement_note(question, refund=False):
        text = _settlement_tables(text)
    if _cross_period_refunds(question):
        text = _refund_bounds(question, text)
        # Preserve individual figures and comparisons. A single difference cannot
        # explain both the request total and cash paid across different periods.
        text = _SHARED_DIFFERENCE.sub(r"\1\2三方金额口径不同，需按期间逐笔核对", text)
    if _FORWARD.search(question) and (_PRIVATE.search(question) or _PRIVATE.search(text)):
        # Keep the other speakers and the proposed exercise intact.
        def boundary(match: re.Match[str]) -> str:
            clause = match[0]
            if (
                clause.rstrip().endswith(("？", "?"))
                or _OTHER.search(clause)
                or re.search(
                    "不能|不得|不允许|禁止|不宜|不可|不外发|不发给|不转发|不能发|不建议|不要发|别发|不发出",
                    clause,
                )
            ):
                return clause
            if not re.search(
                r"(?:可以|能|可直接|再|即可|就可|就能|允许|才能)(?:直接)?(?:外发|转发|发给|发出|发[。！])"
                r"|(?:转出去|发出去|外发|发给客户|转发)[^。！？\n]{0,24}(?:同意|授权|许可|批准)"
                r"|(?:同意|授权|许可|批准)[^。！？\n]{0,20}(?:转出去|发出去|发给客户|发客户|给客户发|转给客户|外发|转发|能发|可发)",
                clause,
            ):
                return clause
            prefix = re.match(
                r'^\s*(?:(?:我|销售|对老板|我对老板说|老板要外发|顾问)[：:]\s*)?[“"]?', clause
            )
            return (prefix[0] if prefix else "") + "内部报告不能发给客户，另拟对外说明后再复核。"

        return re.sub(r"[^。！？\n]+[。！？]?", boundary, text)
    if _DRAFT.search(question):
        # Publication happens after this model call. Do not predict a file receipt.
        return re.sub(
            r"(?:本稿|本次|本轮)?(?:在对话内交付[，,])?未(?:另行|另外|单独)?生成(?:任何)?文件[；。，]",
            "",
            text,
        )
    if not _PITCH.search(question):
        return text
    lines = text.splitlines()
    rows = [
        i
        for i, line in enumerate(lines)
        if line.strip().startswith("|") and line.strip().endswith("|")
    ]
    if len(rows) < 3 or len(rows) != rows[-1] - rows[0] + 1:
        return text
    head = lines[rows[0]]
    if not re.search("话术|照说|照念|口播|微信|开场|怎么说", head):
        return text
    _opening_rows(question, lines, rows)
    if not re.search("已批准|已确认|承诺免费|无需付费|免收|不收费|不另收费|免费提供", question):
        for i in rows[2:]:
            line = lines[i]
            if not re.search("内部|报告|疑点", line) or re.search(
                "不能说|不能承诺|不承诺|不要说|未必|并非", line
            ):
                continue
            lines[i] = _FEE.sub("费用按双方约定", line)
            lines[i] = re.sub(r"(?<=[\u4e00-\u9fff])费用按双方约定", "，费用按双方约定", lines[i])
    # Drop only a short format recap adjacent to a complete table.
    if not re.search("说明|总结|原因|分析|点评|补充", question):
        tail = "\n".join(lines[rows[-1] + 1 :]).strip()
        if re.fullmatch(
            r"(?:[一二三四五六七八九十\d]+(?:行|张卡|列)|以上(?:表格|卡片))[^。\n]{1,100}。", tail
        ):
            lines = lines[: rows[-1] + 1]
    return "\n".join(lines)
