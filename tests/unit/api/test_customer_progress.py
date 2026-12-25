"""Client projections must never display model-private drafts, including on reconnect."""

from types import SimpleNamespace

from langchain_core.messages import AIMessage

from octop.api.routers.chat.customer_progress import CustomerProgress, customer_history
from octop.api.routers.chat.serialize import _serialize_history_message


def server(mode="client"):
    return SimpleNamespace(services=SimpleNamespace(config=SimpleNamespace(company_auth_mode=mode)))


def test_only_one_chinese_status_per_step_and_speaker():
    project = CustomerProgress(server())
    src = {"type": "reasoning", "content": "Let", "thread_id": "t", "speaker_agent_id": "a"}
    first = project(src)
    assert first and first["content"] == "正在分析…" and first["speaker_agent_id"] == "a"
    assert src["content"] == "Let"
    assert project({**src, "content": " me check the files."}) is None
    assert project({**src, "speaker_agent_id": "b"}) is not None
    assert project({**src, "thread_id": "other"}) is not None
    tool = {**src, "type": "tool_call_chunk", "name": "ls", "args": '{"path":"folder"}'}
    assert project(tool) is tool
    assert project(src) == first
    assert CustomerProgress(server("local"))(src) is src


def test_customer_state_exposes_usage_but_no_messages_or_reasoning():
    project = CustomerProgress(server())
    ai = AIMessage(
        "Confidential draft",
        id="m",
        additional_kwargs={
            "reasoning_content": "Let me check.",
            "context_usage": {"decision_saved": 21},
        },
        usage_metadata={"input_tokens": 12, "output_tokens": 7, "total_tokens": 19},
    )
    for kind in ("state_update", "state_snapshot"):
        for message in (ai, ai.model_dump()):
            chunk = {"type": kind, "data": {"messages": [message]}}
            frame = project(chunk)
            assert frame
            assert "draft" not in str(frame) and "Let me" not in str(frame)
            last = frame["data"]["messages"][-1]
            assert last["usage_metadata"]["input_tokens"] == 12 and last["id"] == "m"
            assert last["additional_kwargs"]["context_usage"]["decision_saved"] == 21
    assert ai.content == "Confidential draft"


def test_history_preserves_original_data_and_tool_receipts():
    raw = AIMessage("本月毛利为 4 万元。", additional_kwargs={"reasoning_content": "Let me check."})
    ai = _serialize_history_message(raw)
    assert ai
    user = {"role": "user", "content": "Let me check."}
    tool = {"role": "tool", "content": [{"type": "tool_result", "output": "report.csv"}]}
    other = {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "<thinking>Let me check.</thinking>分析结果"},
            {"type": "tool_use", "name": "read_file", "input": {"path": "report.csv"}},
        ],
    }
    tagged = {"role": "assistant", "content": "<reasoning>Let me check.</reasoning>收入待核对"}
    msgs = [user, tool, ai, other, tagged]
    projected = customer_history(server(), msgs)
    assert projected[:2] == [user, tool]
    assert "Let me" not in str(projected[2:])
    assert "4 万元" in str(projected[2]) and "分析结果" in str(projected[3])
    assert projected[3]["content"][1] == other["content"][1]
    assert projected[-1]["content"] == "收入待核对"
    assert "Let me" in str(ai)
    assert customer_history(server("local"), msgs) is msgs
