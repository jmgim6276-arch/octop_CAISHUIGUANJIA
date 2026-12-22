from uuid import uuid4

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk, LLMResult

from octop.infra.agents.performance import TurnPerformance


def test_model_usage_breakdown_excludes_message_content():
    trace = TurnPerformance()
    run = uuid4()
    trace.on_chat_model_start({}, [], run_id=run)
    chunk = ChatGenerationChunk(
        message=AIMessageChunk(
            content="private",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 21,
                "total_tokens": 121,
                "input_token_details": {"cache_read": 60},
                "output_token_details": {"reasoning": 10},
            },
        )
    )
    trace.on_llm_end(LLMResult(generations=[[chunk]]), run_id=run)
    span = trace.finish()["models"][0]
    assert span["input_tokens"] == 100 and span["cached_input_tokens"] == 60
    assert span["output_tokens"] == 21 and span["reasoning_tokens"] == 10
    assert "private" not in str(span)


def test_model_wait_body_and_tool_time_are_distinct():
    clock = [10.0]
    trace = TurnPerformance(clock=lambda: clock[0])
    run = uuid4()
    trace.on_chat_model_start({}, [], run_id=run, invocation_params={"model": "example"})
    clock[0] = 11.0
    trace.on_llm_new_token(
        "",
        run_id=run,
        chunk=ChatGenerationChunk(
            message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": "private"})
        ),
    )
    clock[0] = 12.0
    trace.on_llm_new_token(
        "answer", run_id=run, chunk=ChatGenerationChunk(message=AIMessageChunk(content="answer"))
    )
    clock[0] = 13.0
    trace.on_llm_end(LLMResult(generations=[]), run_id=run)
    tool = uuid4()
    trace.on_tool_start({"name": "calculate"}, "sensitive input", run_id=tool)
    clock[0] = 13.25
    trace.on_tool_end("sensitive result", run_id=tool)
    result = trace.finish()
    model = result["models"][0]
    assert model["first_chunk_ms"] == 1000
    assert model["first_text_ms"] == 2000
    assert model["duration_ms"] == 3000
    assert result["tools"][0]["duration_ms"] == 250
    assert result["total_ms"] == 3250
    assert result["model_calls"] == 1
    assert "sensitive" not in str(result)
    assert "private" not in str(result)


def test_model_error_and_cancelled_tool_are_recorded_without_exception_text():
    trace = TurnPerformance()
    run = uuid4()
    trace.on_chat_model_start({}, [], run_id=run)
    trace.on_llm_error(RuntimeError("credential=secret"), run_id=run)
    tool = uuid4()
    trace.on_tool_start({"name": "calculate"}, "", run_id=tool)
    result = trace.finish(status="cancelled")
    assert result["models"][0]["status"] == "error"
    assert result["models"][0]["error_type"] == "RuntimeError"
    assert result["models"][0]["first_text_ms"] is None
    assert result["tools"][0]["status"] == "cancelled"
    assert "secret" not in str(result)


def test_parallel_spans_and_separate_turns_do_not_share_state():
    clock = [0.0]
    a = TurnPerformance(clock=lambda: clock[0])
    b = TurnPerformance(clock=lambda: clock[0])
    x, y = uuid4(), uuid4()
    a.on_chat_model_start({}, [], run_id=x)
    a.on_chat_model_start({}, [], run_id=y)
    clock[0] = 2.0
    a.on_llm_end(LLMResult(generations=[]), run_id=x)
    a.on_llm_end(LLMResult(generations=[]), run_id=y)
    assert a.finish()["total_ms"] == 2000
    assert b.finish()["model_calls"] == 0


def test_performance_chunk_is_persisted_as_numeric_system_evidence():
    from octop.infra.history.trajectory.metrics import aggregate_metrics
    from octop.infra.history.trajectory.projector import project_harness_chunk

    events = project_harness_chunk(
        {"type": "performance", "measurements": TurnPerformance().finish()},
        agent_id="A1",
        thread_id="T1",
        seq=1,
    )
    assert len(events) == 1
    assert events[0].kind == "system"
    assert events[0].payload["performance"]["model_calls"] == 0
    metrics = aggregate_metrics(events)
    assert metrics.model_calls == 0
    assert metrics.turn_duration_ms is not None


def test_summary_includes_wait_before_first_token_not_only_output_stream():
    from octop.infra.history.trajectory.metrics import aggregate_metrics
    from octop.infra.history.trajectory.projector import project_harness_chunk

    clock = [0.0]
    trace = TurnPerformance(clock=lambda: clock[0])
    run = uuid4()
    trace.on_chat_model_start({}, [], run_id=run)
    clock[0] = 8.0
    trace.on_llm_new_token("x", run_id=run)
    clock[0] = 9.0
    trace.on_llm_end(LLMResult(generations=[]), run_id=run)
    events = project_harness_chunk(
        {"type": "performance", "measurements": trace.finish()},
        agent_id="A1",
        thread_id="T1",
        seq=1,
    )
    metrics = aggregate_metrics(events)
    assert metrics.llm_duration_ms == 9000
    assert metrics.ttft_avg_ms == 8000
    assert metrics.first_text_avg_ms == 8000
