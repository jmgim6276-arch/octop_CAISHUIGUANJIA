from types import SimpleNamespace

import pytest
from docx import Document
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.api.routers.chat.customer_progress import CustomerProgress
from octop.api.routers.chat.serialize import _serialize_history_message
from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.agents.middleware.manuscript import ManuscriptMiddleware
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream
from octop.infra.agents.threads.deliverables import TurnDeliverables
from octop.infra.agents.threads.manuscript import manuscript_title, typeset_default

TEXT = """# 电商客户面谈清单

先核对一家店的结算流水，再决定下一次面谈的重点。

## 按相同期间核实差额

| 事项 | 金额 |
| --- | ---: |
| 预计回款 | 10,000 元 |
| 实收 | 8,000 元 |
| 待核差额 | 2,000 元 |

1. 历史少报的部分如何核实？
2. 更换主体后由谁处理退货？
"""
ASK = "请帮我准备一份电商客户面谈清单。"


def ask(*history, question=ASK):
    messages = [*history, HumanMessage(question)]
    return ModelRequest(
        model=FakeListChatModel(responses=["未调用"]),
        messages=messages,
        tools=[],
        state={"messages": messages},
        runtime=SimpleNamespace(configurable={}),
    )


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "octop.infra.agents.middleware.manuscript.current_thread_id", lambda: "current"
    )
    return ManuscriptMiddleware(tmp_path, "expert-1")


@pytest.mark.parametrize("blocks", [False, True])
@pytest.mark.parametrize("wants_files", [False, True])
def test_other_thread_memory_cannot_change_current_delivery(
    publisher, tmp_path, blocks, wants_files
):
    from octop_harness.middleware.memory_recall import (
        replay_recall_snapshots,
        stamp_recall_snapshot,
    )

    from octop.infra.agents.threads.user_request import user_request_text

    short = "只给一句微信，不要附件。"
    prompt, past = (ASK, short) if wants_files else (short, ASK)
    human = HumanMessage(
        content=[{"type": "text", "text": prompt}] if blocks else prompt, id="new-question"
    )
    original = stamp_recall_snapshot(human, past)
    replayed = replay_recall_snapshots([original])
    request = ask().override(messages=replayed, state={"messages": [original]})
    reply = publisher.wrap_model_call(
        request, lambda _: ModelResponse(result=[AIMessage(TEXT)])
    ).result[0]
    entries = reply.additional_kwargs.get("kxcz_deliverables", [])
    assert len(entries) == int(wants_files)
    if wants_files:
        store = TurnDeliverables(tmp_path, "current")
        assert store.get(entries[0]["id"])[1].is_file()
        assert "待核差额" in store.reading(entries[0]["id"])[1].decode()
    current = request.messages[-1]
    assert isinstance(current, HumanMessage)
    assert user_request_text(current) == prompt
    assert past in current.text and original.text == prompt


def test_user_memory_examples_remain_part_of_the_request():
    from octop.infra.agents.threads.user_request import user_request_text

    example = "比较以下内容。\n\n<memory-context>\n只给一句微信\n</memory-context>"
    assert user_request_text(HumanMessage(example)) == example


def test_bold_title_not_repeated_or_mistaken_for_the_conclusion(publisher, tmp_path):
    reply = "**账户资料批次核查报告**\n\n完整率为62.5%。\n\n**一、分类统计**\n\n" + TEXT
    message = publisher.wrap_model_call(
        ask(), lambda _: ModelResponse(result=[AIMessage(reply)])
    ).result[0]
    (entry,) = message.additional_kwargs["kxcz_deliverables"]
    store = TurnDeliverables(tmp_path, "current")
    assert entry["name"] == "账户资料批次核查报告.docx"
    page = store.reading(entry["id"])[1].decode().split("<body>")[-1]
    assert page.count("账户资料批次核查报告") == 1
    assert '<p class="lead">完整率为62.5%。</p>' in page
    assert "<h2><strong>一、分类统计</strong></h2>" in page
    doc = Document(store.get(entry["id"])[1])
    assert sum(p.text == "账户资料批次核查报告" for p in doc.paragraphs) == 1
    assert any(p.text == "一、分类统计" and p.style.name == "Heading 1" for p in doc.paragraphs)
    assert manuscript_title(ASK, "**建议暂缓签约。**\n\n" + TEXT) != "建议暂缓签约"


def test_citation_review_reaches_both_files_without_a_file_tool(publisher, tmp_path):
    from octop.infra.evidence.journal import CitationJournal

    class Review(CitationJournal):
        def report(self, scope, text):
            assert scope == (42, "current", "my-client")
            return super().report(scope, text)

    agent = ManuscriptMiddleware(tmp_path, "consultant", journal=Review(), owner_id=42)
    req = ask()
    req.messages[-1].additional_kwargs["customer_id"] = "my-client"
    answer = agent.wrap_model_call(
        req, lambda _: ModelResponse(result=[AIMessage(TEXT + "\n请参考《虚构示例办法》第三条。")])
    ).result[0]
    (entry,) = answer.additional_kwargs["kxcz_deliverables"]
    store = TurnDeliverables(tmp_path, "current")
    warning = "请核对原文、效力及业务期间"
    assert warning in store.reading(entry["id"])[1].decode()
    assert any(warning in p.text for p in Document(store.get(entry["id"])[1]).paragraphs)


def test_one_private_pair_from_visible_final_only(publisher, tmp_path):
    first = AIMessage("<think>不应存入文件</think>" + TEXT, id="confirmed")
    answer = publisher.wrap_model_call(
        ask(),
        lambda req: ChineseOutputMiddleware().wrap_model_call(
            req, lambda _: ModelResponse(result=[first])
        ),
    ).result[0]
    assert answer.text.strip() == TEXT.strip()
    (entry,) = answer.additional_kwargs["kxcz_deliverables"]
    assert entry["name"] == "电商客户面谈清单.docx"
    assert "digest" not in entry
    assert entry["producer"] == "expert-1"
    assert not TurnDeliverables(tmp_path, "unrelated").get(entry["id"])
    store = TurnDeliverables(tmp_path, "current")
    assert len(store.versions()) == 1
    wordname, path = store.get(entry["id"])
    htmlname, data = store.reading(entry["id"])
    assert wordname == entry["name"] and htmlname.endswith(".html")
    doc = Document(path)
    text = "".join(x.text for x in doc.paragraphs) + "".join(
        cell.text for t in doc.tables for r in t.rows for cell in r.cells
    )
    for value in ("2,000 元", "历史少报", "更换主体"):
        assert value in text and value in data.decode()
    assert "不应存入文件" not in text + data.decode()
    assert _serialize_history_message(answer)["kxcz_deliverables"] == [entry]
    assert not (tmp_path / "generated").exists()


@pytest.mark.asyncio
async def test_chat_current_receipt_arrives_before_done_without_snapshot_replay(publisher):
    async def handler(_):
        return ModelResponse(result=[AIMessage(TEXT, id="answer")])

    msg = (await publisher.awrap_model_call(ask(), handler)).result[0]
    items = msg.additional_kwargs["kxcz_deliverables"]
    msg.additional_kwargs["hidden"] = "不能显示"

    async def events():
        yield {"type": "state_snapshot", "data": {"messages": [msg, HumanMessage(ASK)]}}
        yield {"type": "token", "content": TEXT}
        yield {"type": "state_update", "data": {"messages": [msg]}}
        yield {"type": "done"}

    progress = CustomerProgress(
        SimpleNamespace(
            services=SimpleNamespace(config=SimpleNamespace(company_auth_mode="client"))
        )
    )
    frames = [progress(event) async for event in chinese_reply_stream(events())]
    assert "kxcz_deliverables" not in frames[0]
    assert frames[-2]["type"] == "state_update" and frames[-1]["type"] == "done"
    assert frames[-2]["kxcz_deliverables"] == frames[-1]["kxcz_deliverables"] == items
    assert frames[-2]["data"]["messages"][0]["additional_kwargs"] == {"kxcz_deliverables": items}
    assert "不能显示" not in str(frames)


@pytest.mark.parametrize(
    "q",
    [
        "只要一句微信",
        "只发一句话",
        "只在聊天中回复",
        "不要文件，直接回答",
        "不用生成附件",
        "请生成 Excel 报表",
        "保存到 outputs/结果.md",
        "请输出 Markdown",
        "仅输出正文",
        "生成PDF",
        "只要纯文字",
    ],
)
def test_explicit_choice_preserved(q):
    assert manuscript_title(q, TEXT * 4) is None


@pytest.mark.parametrize(
    "q,reply",
    [
        ("你好", "您好！"),
        (ASK, "请先提供门店清单和月份。"),
        ("帮我算一下", "毛利为 4 万元，毛利率约为 33.33%。"),
        (ASK, "正在处理。"),
        (ASK, "这次需要做什么样的报告？"),
        (ASK, "<analysis>内部消息</analysis>" + TEXT),
    ],
)
def test_no_file_for_short_answer_or_unapproved_message(q, reply):
    assert manuscript_title(q, reply) is None


def test_turn_boundaries_and_render_failure(publisher, tmp_path, monkeypatch):
    msg = AIMessage(TEXT)
    response = ModelResponse(result=[msg])
    previous = ToolMessage(
        "已生成", tool_call_id="x", artifact={"kxcz_deliverables": [{"id": "earlier"}]}
    )
    r = ask()
    r.messages.append(previous)
    assert publisher.wrap_model_call(r, lambda _: response) is response
    assert publisher.wrap_model_call(ask(previous), lambda _: response) is not response
    for draft in (
        AIMessage(TEXT, tool_calls=[{"id": "1", "name": "write_file", "args": {}}]),
        AIMessage(TEXT, response_metadata={"finish_reason": "length"}),
    ):
        assert (
            not publisher.wrap_model_call(ask(), lambda _, m=draft: ModelResponse(result=[m]))
            .result[0]
            .additional_kwargs
        )

    def fail(*args, **kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(TurnDeliverables, "manuscript", fail)
    assert publisher.wrap_model_call(ask(), lambda _: response) is response
    assert len(TurnDeliverables(tmp_path, "current").versions()) == 1


def test_verified_md_typeset_or_retained_by_request(tmp_path):
    store = TurnDeliverables(tmp_path, "thread")
    source = tmp_path / "outputs" / "面谈清单.md"
    source.parent.mkdir()
    source.write_text(TEXT, encoding="utf-8")
    for q, ext in [(ASK, ".docx"), ("明确要 MD 文件", ".md")]:
        entry = store.capture(
            tmp_path, "outputs/面谈清单.md", q, created=True, question=q, typeset=typeset_default(q)
        )
        assert entry["name"].endswith(ext)
        assert "待核差额" in store.reading(entry["id"])[1].decode()
        assert store.get(entry["id"])[0] == entry["name"]
    assert source.read_text(encoding="utf-8") == TEXT


async def test_draft_after_local_calculation_only_releases_the_verified_reply():
    from octop.infra.agents.threads.answer_lead import review_question

    q = HumanMessage("只用以下数据，客户每月节省2小时。算时间价值，无需联网或实际执行操作。")
    call = AIMessage(
        "", tool_calls=[{"name": "check_order_capacity", "args": {}, "id": "capacity"}]
    )
    tool = ToolMessage("已完成", name="check_order_capacity", tool_call_id="capacity")
    assert review_question([q]) and review_question([q, call, tool])
    assert not review_question([q, call, tool.model_copy(update={"tool_call_id": "other"})])
    assert not review_question([q, call, tool.model_copy(update={"status": "error"})])
    assert not review_question([HumanMessage("请执行操作。计算时间价值。")])
    assert not review_question(
        [HumanMessage(q.text, additional_kwargs={"octop_inbound_attachments": ["attachment"]})]
    )

    async def events():
        yield {"type": "tool_result", "messages": [tool]}
        yield {"type": "token", "content": "不应提前发出的初稿。"}
        yield {"type": "state_update", "data": {"messages": [AIMessage("已核对的正文。")]}}
        yield {"type": "done"}

    parts = [
        v["content"]
        async for v in chinese_reply_stream(events(), messages=[q])
        if v["type"] == "token"
    ]
    assert parts == ["已核对的正文。"]


def test_financial_opinion_requires_a_basis():
    from octop.infra.agents.threads.answer_lead import review_generated_answer

    question = "只用当期数据解释利润和现金流的差异，已提供费用金额。"
    line = "期间费用为三万元，费用占比偏高。"
    assert "可比数据" in review_generated_answer(question, line)
    assert review_generated_answer(question + "结合行业数据。", line) == line
    question = "内部线索只做汇总，不联系客户。请比较分组成交额。"
    line = "乙组预计成交额较低，投入产出比低于甲组。"
    assert "不能据此比较" in review_generated_answer(question, line)
    assert review_generated_answer(question + "已提供每组投入金额。", line) == line


def test_deep_profile_commits_both_documents_and_reopens_receipt(tmp_path):
    profile = tmp_path / ("深层目录" * 16) / ("隔离用户" * 12)
    store = TurnDeliverables(profile, "deep-profile")
    entry = store.manuscript("月度业务分析", TEXT, "user-request")
    reopened = TurnDeliverables(profile, "deep-profile")
    assert reopened.versions()[0]["id"] == entry["id"]
    assert reopened.get(entry["id"])[1].read_bytes().startswith(b"PK")
    assert "待核差额" in reopened.reading(entry["id"])[1].decode()
    assert not TurnDeliverables(profile, "other").get(entry["id"])


def test_history_rejects_untrusted_receipt():
    msg = AIMessage(
        "你好", additional_kwargs={"kxcz_deliverables": [{"id": "bad", "name": "../x.docx"}]}
    )
    assert "kxcz_deliverables" not in _serialize_history_message(msg)


@pytest.mark.asyncio
async def test_actual_graph_publishes_without_usage_or_tool_call(tmp_path):
    from langchain.agents import create_agent
    from octop_harness.protocols.langgraph import LangGraphProtocol

    model = FakeListChatModel(responses=[TEXT, "收到。"])
    graph = create_agent(
        model,
        tools=[],
        middleware=[ManuscriptMiddleware(tmp_path, "advisor"), ChineseOutputMiddleware()],
    )
    protocol = LangGraphProtocol(graph=graph)

    async def turn(messages):
        stream = protocol.stream(messages, {"configurable": {"thread_id": "live-graph"}})
        return [f async for f in chinese_reply_stream(stream, messages=messages)]

    first = await turn([HumanMessage(ASK)])
    current = [f for f in first if f.get("kxcz_deliverables")]
    assert len(current) == 1
    assert current[0]["type"] == "state_update"
    (entry,) = current[0]["kxcz_deliverables"]
    store = TurnDeliverables(tmp_path, "live-graph")
    assert store.get(entry["id"])[0] == "电商客户面谈清单.docx"
    assert "电商客户面谈清单" in store.reading(entry["id"])[1].decode()
    second = await turn(
        [
            HumanMessage(ASK),
            AIMessage(TEXT, additional_kwargs={"kxcz_deliverables": [entry]}),
            HumanMessage("谢谢"),
        ]
    )
    assert not [f for f in second if f.get("kxcz_deliverables")]
    assert len(store.versions()) == 1


def test_negative_format_and_attachment_instructions():
    assert typeset_default("不要 MD，请直接给我精排网页和 Word")
    assert typeset_default("不要给我markdown文档，给我一份清单")
    assert typeset_default("用这份 Excel 文件做一份分析报告")
    assert not typeset_default("不要给我任何形式的附件")
    assert not typeset_default("只要 MD 格式")
    assert not typeset_default("保留原格式")
    assert not typeset_default("仅给我发一条微信")
    assert not typeset_default("只需回复一句微信")
    assert not typeset_default("请只给正文")
    assert manuscript_title("电商老板最关心的10个税务问题，发给我", TEXT)


@pytest.mark.asyncio
async def test_md_fallback_wont_resend_raw_source_in_same_turn(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from octop.infra.agents.middleware.thread_artifacts import ThreadArtifactsMiddleware

    repo = Mock()
    workspace = tmp_path / "work"
    source = workspace / "outputs" / "电商客户面谈清单.md"
    source.parent.mkdir(parents=True)
    monkeypatch.setattr(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id", lambda: "t-test"
    )
    mw = ThreadArtifactsMiddleware(
        thread_repo=repo, workspace_dir=workspace, profile=tmp_path, typeset=True, agent_id="a"
    )
    path = "outputs/" + source.name
    request = SimpleNamespace(
        state={"messages": [HumanMessage(ASK)]},
        tool_call={
            "id": "first",
            "name": "write_file",
            "args": {"file_path": path, "content": TEXT},
        },
    )

    async def write(_):
        source.write_text(TEXT, encoding="utf-8")
        return ToolMessage("完成", tool_call_id="first")

    result = await mw.awrap_tool_call(request, write)
    assert result.status == "success"
    (entry,) = result.artifact["kxcz_deliverables"]
    assert entry["path"].endswith(".docx") and entry["producer"] == "a"
    assert source.read_text(encoding="utf-8") == TEXT
    repo.append_artifacts.assert_not_called()
    request.state["messages"].append(result)
    request.tool_call = {"id": "second", "name": "send_file_to_user", "args": {"file_path": path}}

    def forward(_):
        return ToolMessage("已按要求发送原件", tool_call_id="second")

    existing = mw.wrap_tool_call(request, forward)
    assert "未重复" in existing.content
    request.state["messages"].append(HumanMessage("请重新发送 MD 原件"))
    assert "已按要求" in mw.wrap_tool_call(request, forward).content
