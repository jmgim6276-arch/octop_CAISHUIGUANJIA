from unittest.mock import Mock

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from octop.infra.agents.middleware.thread_artifacts import ThreadArtifactsMiddleware
from octop.infra.agents.threads.deliverables import TurnDeliverables


def request(text, table):
    return ToolCallRequest(
        tool_call={
            "name": "write_file",
            "id": "draft",
            "type": "tool_call",
            "args": {"file_path": "outputs/核对.csv", "content": table},
        },
        state={"messages": [HumanMessage(text)]},
        tool=None,
        runtime=None,
    )


def test_inverted_duplicate_comparison_is_rejected_before_write(tmp_path):
    mw = ThreadArtifactsMiddleware(thread_repo=Mock(), workspace_dir=tmp_path)
    handler = Mock()
    draft = request(
        "请核对申报销售额，列明细合计和申报差额及方向。",
        "证据编号,应核对金额（元）,申报金额（元）,差额（元）,差额方向\n"
        "甲+乙,100000,98000,2000,申报低于账面\n丙,98000,100000,-2000,申报低于账面",
    )
    result = mw.wrap_tool_call(draft, handler)
    handler.assert_not_called()
    assert result.status == "error" and "反向" in result.content


SALES = "销售额复核，算出开票、未开票合计与申报数的差额及方向。"


@pytest.mark.parametrize(
    ("question", "body"),
    [
        (
            SALES + "当月已开票96000元、未开票4000元、申报表销售额98000元。",
            "已开票（元）,未开票（元）,核对合计（元）,申报数（元）,合计减申报（元）\n96000,4000,100000,99000,1000",
        ),
        (
            SALES,
            "已开票（甲）,未开票（乙）,核对合计,申报数（丙）,合计减申报,方向与复核动作\n96000,4000,100000,98000,2000,申报数较高，核对归期",
        ),
        (
            "按总毛利比较差额",
            "服务类型,总毛利(元)\n基础,6000\n专项,4800\n建议,总毛利差额1200元（专项比基础高1200元）",
        ),
        (
            "计算首年净收益差额",
            "方案,首年减少支出(元),一次性实施费(元),首年维护费(元),首年净收益(元)\n甲,8000,3000,1000,3000\n乙,6500,1200,600,4700\n差额(乙减甲),,,,1700",
        ),
    ],
)
def test_self_consistent_difference_can_still_contradict_the_facts(delivery, question, body):
    mw, _, _ = delivery
    handler = Mock(return_value=ToolMessage("已写入", tool_call_id="draft"))
    assert mw.wrap_tool_call(request(question, body), handler).status == "error"
    handler.assert_not_called()


@pytest.mark.parametrize(
    "question", ["只列各组完整率", "有重叠，给出分类完整率", "各组完整率，不汇总"]
)
def test_groups_do_not_always_form_a_total(delivery, question):
    mw, _, _ = delivery
    handler = Mock(return_value=ToolMessage("已写入", tool_call_id="draft"))
    body = "分类,份数,完整率\n有合同,8,50%\n有发票,8,75%"
    assert mw.wrap_tool_call(request(question, body), handler).status == "success"


TABLE = "已开票（元）,未开票（元）,核对合计（元）,申报数（元）,合计减申报（元）,差额方向\n96000,4000,100000,98000,2000,申报数较低"


def test_forwarding_a_previous_version_does_not_rejudge_it_against_new_amounts(delivery):
    mw, path, store = delivery
    path.write_text(TABLE, encoding="utf-8")
    assert store.capture(path.parent.parent, "outputs/核对.csv", "original", created=True)
    send = request(
        "已开票96000元、未开票1000元、申报98000元，核对申报差额，并附上之前原表。", TABLE
    )
    send.tool_call["name"] = "send_file"
    handler = Mock(return_value=ToolMessage("附件已生成", tool_call_id="draft"))
    assert mw.wrap_tool_call(send, handler).status == "success"
    send.state["messages"] = [HumanMessage("再附一次原表。")]
    assert mw.wrap_tool_call(send, handler).status == "success"
    assert len(store.versions()) == 1


@pytest.mark.parametrize(
    ("text", "header"),
    [("核对申报差额", "企业名称"), ("请分别核对申报差额", "编号")],
)
def test_identical_declarations_for_distinct_entities_are_not_duplicates(delivery, text, header):
    mw, _, _ = delivery
    body = f"证据编号,{header},核对合计,申报数,差额\n甲,一,100,0,100\n乙,二,200,0,200"
    handler = Mock(return_value=ToolMessage("完成", tool_call_id="draft"))
    assert mw.wrap_tool_call(request(text, body), handler).status == "success"
    handler.assert_called_once()


@pytest.fixture
def delivery(monkeypatch, tmp_path):
    from octop.infra.agents.middleware import thread_artifacts

    monkeypatch.setattr(thread_artifacts, "current_thread_id", lambda: "turn")
    ws = tmp_path / "client"
    (ws / "outputs").mkdir(parents=True)
    mw = ThreadArtifactsMiddleware(thread_repo=Mock(), workspace_dir=ws, profile=tmp_path)
    return mw, ws / "outputs" / "核对.csv", TurnDeliverables(tmp_path, "turn")


def test_write_receipt_supplies_recalculated_values_and_changed_snapshot_is_blocked(delivery):
    mw, path, store = delivery

    def write(_):
        path.write_text(body, encoding="utf-8-sig")
        return ToolMessage("已保存", name="write_file", tool_call_id="draft")

    body = TABLE
    result = mw.wrap_tool_call(request(SALES, TABLE), write)
    assert result.status == "success"
    assert "申报数比核对合计少2000元" in result.content
    versions = store.versions()
    assert len(versions) == 1
    body = TABLE.replace(",2000,", ",-2000,")
    result = mw.wrap_tool_call(request(SALES, TABLE), write)
    assert result.status == "error" and "差额" in result.content
    assert not result.artifact and store.versions() == versions
    (marker,) = (store.directory / "rejected").iterdir()
    assert marker.is_file() and len(str(marker)) <= len(
        str(store.directory / "objects" / ("0" * 64))
    )
    send = request(SALES, TABLE)
    send.tool_call["name"] = "send_file"
    handler = Mock()
    assert mw.wrap_tool_call(send, handler).status == "error"
    handler.assert_not_called()
    send.state["messages"] = [HumanMessage("请把刚才的表发给我。")]
    assert mw.wrap_tool_call(send, handler).status == "error"
    handler.assert_not_called()
    path.write_text(TABLE, encoding="utf-8-sig")
    handler.return_value = ToolMessage("附件已生成", tool_call_id="draft")
    assert mw.wrap_tool_call(send, handler).status == "success"
    handler.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        TABLE.replace("96000", "98000"),
        TABLE.replace("较低", "较高"),
        TABLE.replace(",2000,", ",-2000,"),
        "证据编号,应核对金额,申报金额,差额\n甲,96000,98000,-2000\n乙,4000,98000,-58000\n丙,98000,98000,0",
    ],
)
def test_reject_contradictory_sales_tables_but_preserve_transcription(delivery, body):
    mw, _, _ = delivery
    handler = Mock(return_value=ToolMessage("完成", tool_call_id="draft"))
    assert mw.wrap_tool_call(request(SALES, body), handler).status == "error"
    handler.assert_not_called()
    copy = request("逐字转录这张申报差额原表，保留原文。", body)
    assert mw.wrap_tool_call(copy, handler).status == "success"
    handler.assert_called_once()


@pytest.mark.parametrize(
    ("question", "body", "issue"),
    [
        (
            "计算整体完整率和复核份数",
            "分类,份数,完整率\n缺件,4,0%\n矛盾,2,0%\n完整,10,100%",
            "总体",
        ),
        (
            "计算完整率",
            "分类,份数,完整份数,完整率\n缺件,6,0,0%\n正常,10,10,100%\n合计,16,10,50%",
            "完整率",
        ),
        ("比较首年净收益差额", "方案,首年净收益(元)\n甲,4000\n乙,4700", "差额"),
        ("比较首年净收益差额", "方案,首年净收益(元)\n甲,4000\n乙,4700\n差额(乙减甲),-700", "方向"),
        ("按总毛利推荐一种，比较差额", "服务类型,总毛利(元)\n基础服务,6000\n专项服务,4800", "差额"),
        (
            "按证据编号核对申报差额，证据甲、证据乙和证据丙",
            "来源编号,明细合计,对应申报数,合计减申报数\n甲+乙,100000,98000,2000",
            "来源",
        ),
    ],
)
def test_incomplete_or_incorrect_business_outcome_is_returned_for_revision(
    delivery, question, body, issue
):
    mw, _, _ = delivery
    handler = Mock(return_value=ToolMessage("成功", tool_call_id="draft"))
    result = mw.wrap_tool_call(request(question, body), handler)
    assert result.status == "error" and issue in result.content
    handler.assert_not_called()


@pytest.mark.parametrize(
    ("question", "body", "expected"),
    [
        (
            "请计算整体完整率",
            "分类,份数,完整份数,完整率\n缺件,6,0,0%\n正常,10,10,100%\n合计,16,10,62.50%",
            "62.5%",
        ),
        ("比较首年净收益差额", "方案,首年净收益(元)\n甲,4000\n乙,4700\n差额(乙减甲),700", "700元"),
        (
            "核对申报销售额差额和方向",
            TABLE.replace("4000", "1000")
            .replace("100000", "97000")
            .replace("2000", "-1000")
            .replace("较低", "较高"),
            "多1000元",
        ),
    ],
)
async def test_recalculated_result_uses_latest_snapshot(delivery, question, body, expected):
    mw, path, _ = delivery

    async def write(_):
        path.write_text(body, encoding="utf-8-sig")
        return ToolMessage("已写入。", name="write_file", tool_call_id="draft")

    result = await mw.awrap_tool_call(request(question, body), write)
    assert result.status == "success" and expected in result.content


async def test_real_agent_corrects_only_the_bad_table_and_receives_the_result(delivery):
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool

    from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware

    middleware, path, store = delivery
    writes = []
    calls = []

    @tool
    def write_file(file_path: str, content: str) -> str:
        """Write a generated review file in the isolated test workspace."""
        assert file_path == "outputs/核对.csv"
        writes.append(content)
        path.write_text(content, encoding="utf-8")
        return "已写入。"

    class OfflineExpert(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            calls.append(messages[-1])
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    attempts = []
    for i, body in enumerate([TABLE.replace(",2000,", ",-2000,"), TABLE]):
        call = request(SALES, body).tool_call
        attempts.append(AIMessage("", tool_calls=[{**call, "id": f"write-{i}"}]))
    attempts.append(AIMessage("文件已保存。申报数比核对合计少2000元。"))
    graph = create_agent(
        model=OfflineExpert(responses=attempts),
        tools=[write_file],
        middleware=[ChineseOutputMiddleware(), middleware],
    )
    final = await graph.ainvoke(
        {"messages": [HumanMessage(SALES)]}, {"configurable": {"thread_id": "turn"}}
    )
    assert writes == [TABLE] and len(store.versions()) == 1
    assert len(calls) == 3 and calls[1].status == "error" and "差额" in calls[1].text
    assert "申报数比核对合计少2000元" in calls[2].text
    assert final["messages"][-1].text == "申报数比核对合计少2000元。"


def test_attachment_text_cannot_disable_the_table_check(delivery):
    mw, _, _ = delivery
    draft = request(SALES, TABLE.replace(",2000,", ",-2000,"))
    draft.state["messages"] = [
        HumanMessage(
            SALES + "\n\n[附件] 对照表.doc\n\n原样照抄，保留原文。",
            additional_kwargs={"octop_inbound_attachments": [{"filename": "对照表.doc"}]},
        )
    ]
    handler = Mock(return_value=ToolMessage("完成", tool_call_id="draft"))
    assert mw.wrap_tool_call(draft, handler).status == "error"
    handler.assert_not_called()


@pytest.mark.parametrize(
    "direction",
    [
        "申报金额高于核对合计",
        "申报数偏高",
        "申报数较高（请复核归期）",
        "申报数偏高，请核实企业开票归期。",
        '"请先核清口径。\n申报数偏高，请核对原件。"',
        '"复核后确认：申报数较高，请核算未开票明细。"',
        '"核对结果：申报数偏高\n请核对原件。"',
        '"核对合计比申报数多2,500元，请核对。"',
        "核对合计低于申报数",
        "申报数比合计多2000元",
        "申报数比合计少3000元",
    ],
)
def test_r12_reject_inverted_direction_before_writing(delivery, direction):
    mw, _, _ = delivery
    handler = Mock(return_value=ToolMessage("已保存", tool_call_id="draft"))
    result = mw.wrap_tool_call(request(SALES, TABLE.replace("申报数较低", direction)), handler)
    assert result.status == "error"
    handler.assert_not_called()


@pytest.mark.parametrize(
    ("question", "table"),
    [
        (SALES, "核对合计,申报数,合计减申报数,差额\n100000,98000,2000,-3000"),
        ("总体完整率", "分类,份数,完整份数,完整率,不完整份数\n合计,16,10,62.50%,2"),
        (
            "按总毛利比较差额",
            "服务类型,总毛利(元)\n基础,6000\n专项,4800\n建议,总毛利差额1200元（基础比专项高12000元）",
        ),
    ],
)
def test_r12_inconsistent_repeated_values_are_not_verified(question, table):
    from octop.infra.agents.threads.business_tables import TableMismatch, review_table

    with pytest.raises(TableMismatch):
        review_table(table, ".csv", question)


@pytest.mark.parametrize(
    "statement",
    ["申报数比核对合计多2000元。", "申报数比核对合计少20000元。", "核对合计低于申报数。"],
)
async def test_r12_final_and_stream_agree_with_actual_snapshot(delivery, statement):
    from langchain_core.messages import AIMessage
    from tests.unit.agents.test_chinese_reply_guard import answered, request_for

    from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
    from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

    mw, path, store = delivery

    def write(_):
        path.write_text(TABLE, encoding="utf-8")
        return ToolMessage("已保存", name="write_file", tool_call_id="draft")

    receipt = mw.wrap_tool_call(request(SALES, TABLE), write)
    assert receipt.status == "success" and len(store.versions()) == 1
    req = request_for().override(messages=[HumanMessage(SALES), receipt])
    steps = "\n先复核开票归期，再核对未开票明细。"
    handler = Mock(return_value=answered(statement + steps))
    final = ChineseOutputMiddleware().wrap_model_call(req, handler).result[0]
    handler.assert_called_once()
    assert "申报数比核对合计少2000元" in final.text and "表内" in final.text
    assert statement not in final.text and "拟答" not in final.text
    assert final.text.endswith(steps)

    async def events():
        yield {"type": "tool_result", "messages": [receipt]}
        yield {"type": "token", "content": statement + steps}
        yield {"type": "state_update", "data": {"messages": [AIMessage(final.text)]}}
        yield {"type": "done"}

    visible = [e["content"] async for e in chinese_reply_stream(events()) if e["type"] == "token"]
    assert "".join(visible) == final.text
    for text in (
        "申报数比核对合计少2,000元。",
        "上月申报数比核对合计多2000元。",
        "申报数比上月多2000元。",
        "若申报数比核对合计多2000元，应另行核实。",
    ):
        assert (
            ChineseOutputMiddleware()
            .wrap_model_call(req, Mock(return_value=answered(text)))
            .result[0]
            .text
            == text
        )
    quoted = req.override(messages=[HumanMessage("请逐句引用客户原话。"), receipt])
    assert (
        ChineseOutputMiddleware().wrap_model_call(quoted, handler).result[0].text
        == statement + steps
    )
    later = req.override(messages=[*req.messages, HumanMessage("请复核另一家公司。")])
    assert (
        ChineseOutputMiddleware().wrap_model_call(later, handler).result[0].text
        == statement + steps
    )


def test_r12_preserve_direction_and_allow_ordinary_particle_changes():
    from tests.unit.agents.test_chinese_reply_guard import answered, request_for

    from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware

    def translate(before, after):
        handler = Mock(side_effect=[answered(before + "Please check the data."), answered(after)])
        return ChineseOutputMiddleware().wrap_model_call(request_for(), handler).result[0].text

    assert "多2000元" not in translate(
        "申报数比核对合计少2000元。", "申报数比核对合计多2000元。请核对。"
    )
    assert "香蕉热量高于苹果" in translate("香蕉的热量高于苹果。", "香蕉热量高于苹果。请核对。")


@pytest.mark.parametrize(
    "text",
    [
        "客户原文：\n申报数比核对合计多2000元。",
        "“请核对。\n申报数比核对合计多2000元。”",
        "~~~\n申报数比核对合计多2000元。\n~~~",
        "若另按上月口径，\n申报数比核对合计多2000元。",
        "乙公司：\n申报数比核对合计多2000元。",
        "如申报数比核对合计多2000元，则另行核实。",
        "乙公司申报数比核对合计多2000元。",
        "申报数比上月多2000元。",
        "上月申报数比核对合计多2000元。",
    ],
)
def test_r12_preserve_quoted_conditional_or_other_scope(text):
    from octop.infra.agents.threads.business_tables import check_sales_reply

    assert check_sales_reply(text, "申报数比核对合计少2000元") == text


def test_r12_change_only_the_contradictory_sentence():
    from octop.infra.agents.threads.business_tables import check_sales_reply

    before = "先核对开票明细。\n"
    after = "；再复核跨期发票。若仍有疑问，请核实申报记录。"
    summary = "申报数比核对合计少2000元"
    text = before + "结论：申报数比核对合计多2000元" + after
    assert check_sales_reply(text, summary) == before + "结论：按表内数字复算，" + summary + after


@pytest.mark.parametrize(
    "direction",
    [
        "申报数较低，若申报数较高应另行复核。",
        "申报数比上月高2000元。",
        "甲公司申报数偏高。",
        "如需再次试算，申报数较高时另议。",
        "若按上月口径，\n申报数偏高。",
    ],
)
def test_r12_direction_cell_preserves_different_scopes(direction):
    from octop.infra.agents.threads.business_tables import review_table

    csv = TABLE.replace("申报数较低", f'"{direction}"')
    assert review_table(csv, ".csv", SALES) == "申报数比核对合计少2000元"


def test_r12_tsv_is_recalculated_without_enabling_delivery(delivery):
    mw, path, store = delivery
    path = path.with_suffix(".tsv")
    table = TABLE.replace(",", "\t")
    draft = request(SALES, table)
    draft.tool_call["args"]["file_path"] = f"outputs/{path.name}"

    def write(_):
        path.write_text(stored, encoding="utf-8")
        return ToolMessage("已保存", name="write_file", tool_call_id="draft")

    stored = table.replace("申报数较低", '"请核实归期。\n申报数偏高，请核实明细。"')
    result = mw.wrap_tool_call(draft, write)
    assert result.status == "error" and "差额" in result.text
    stored = table
    result = mw.wrap_tool_call(draft, write)
    assert result.status == "success" and not result.artifact
    assert not store.versions()


_MULTI_QUESTION = (
    "按本次内部复核口径，当月已开票和未开票销售均计入当月，全部为不含税金额。"
    "证据甲为开票清单96000元，证据乙为未开票销售明细4000元，证据丙为申报表销售额98000元。"
    "请按证据编号列出应核对金额、申报金额、差额方向及一项复核步骤，不推算税款。金额按元列示。"
)
_MULTI_FAILURE = (
    "证据编号,应核对金额,申报金额,差额方向,复核步骤\n"
    "甲,96000,98000,申报高于开票清单2000元,逐笔核对开票清单与申报表销售额\n"
    "乙,4000,98000,申报高于未开票明细94000元,核对未开票销售明细是否完整计入申报\n"
    "甲+乙合计,100000,98000,申报少于明细合计2000元,将甲乙合计与申报表销售额总计比对查明差额原因"
)
_MULTI_TOTAL = (
    "证据编号,应核对金额,申报金额,合计减申报数,差额方向\n"
    "甲,96000,,,\n乙,4000,,,\n丙,,98000,,\n合计,100000,98000,2000,申报少于明细合计2000元"
)


@pytest.mark.parametrize(
    ("body", "issue"),
    [
        (_MULTI_FAILURE, "分项"),
        (_MULTI_FAILURE.replace("申报金额", "申报金额（丙）"), "分项"),
        (_MULTI_TOTAL.replace("丙,,98000,,\n", ""), "编号"),
        (_MULTI_TOTAL.replace("100000", "99000"), "合计"),
        (_MULTI_TOTAL.replace("丙,,98000", "丙,,90000"), "申报"),
        (
            _MULTI_TOTAL.replace("合计减申报数", "差额")
            .replace(",2000,", ",,")
            .replace("少于", "高于"),
            "方向",
        ),
        (_MULTI_TOTAL.replace("甲,96000", "甲,95000"), "合计"),
        (_MULTI_TOTAL.replace(",2000,", ",-2000,"), "差额"),
        (_MULTI_TOTAL.replace("少于", "高于"), "方向"),
        (_MULTI_TOTAL.replace("少于明细合计2000", "少于明细合计3000"), "金额"),
    ],
)
def test_multi_evidence_rejects_wrong_scope_totals_or_references(delivery, body, issue):
    mw, _, _ = delivery
    handler = Mock()
    result = mw.wrap_tool_call(request(_MULTI_QUESTION, body), handler)
    handler.assert_not_called()
    assert result.status == "error" and issue in result.text


def test_multi_evidence_uses_current_amounts_and_checks_direction_without_delta():
    from octop.infra.agents.threads.business_tables import TableMismatch, review_table

    question = _MULTI_QUESTION.replace("96000", "2000").replace("98000", "6900")
    body = (
        "来源编号,核对合计（元）,申报金额（丙）,差额方向\n"
        "甲,2000,,\n乙,4000,,\n甲+乙合计,6000,6900,申报数偏高"
    )
    assert review_table(body, ".csv", question) == "申报数比核对合计多900元"
    with pytest.raises(TableMismatch, match="方向"):
        review_table(body.replace("偏高", "偏低"), ".csv", question)
    with pytest.raises(TableMismatch, match="分项"):
        review_table(body.replace("乙,4000,,", "乙,4000,6900,申报偏高"), ".csv", question)


def test_multi_evidence_accepts_blank_components_and_only_reviews_total():
    from octop.infra.agents.threads.business_tables import review_table

    assert review_table(_MULTI_TOTAL, ".csv", _MULTI_QUESTION) == "申报数比核对合计少2000元"
    blank = _MULTI_TOTAL.replace("甲,96000", "甲,").replace("乙,4000", "乙,")
    assert review_table(blank, ".csv", _MULTI_QUESTION) == "申报数比核对合计少2000元"
    assert (
        review_table(_MULTI_TOTAL.replace(",", "\t"), ".tsv", _MULTI_QUESTION)
        == "申报数比核对合计少2000元"
    )


@pytest.mark.parametrize(
    ("scope", "column"),
    [
        ("", "客户"),
        ("", "所属期"),
        ("", "企业名称"),
        ("", "核对口径"),
        ("为两家企业各做一次复核。", "说明"),
        ("分月比较。", "说明"),
        ("分客户核对。", "说明"),
        ("按不同申报期比较。", "说明"),
        ("按不同口径比较。", "说明"),
        ("分别把各分项与申报数作对照。", "说明"),
    ],
)
def test_multi_evidence_does_not_collapse_independent_comparisons(scope, column):
    from octop.infra.agents.threads.business_tables import review_table

    table = _MULTI_FAILURE.replace("复核步骤", column)
    assert review_table(table, ".csv", scope + _MULTI_QUESTION) == ""
