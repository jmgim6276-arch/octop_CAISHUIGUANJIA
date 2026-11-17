import json

import httpx
import pytest

from octop.infra.company_accounts.model_validation import validate_tool_roundtrip
from tests.support.company_model_probe import completion


async def test_streamed_tool_fragments_and_reasoning_survive_roundtrip():
    requests = []

    def handle(request):
        requests.append(request)
        if len(requests) == 2:
            messages = json.loads(request.content)["messages"]
            assert messages[-2]["reasoning_content"] == "Synthetic reasoning"
            assert messages[-2]["tool_calls"][0]["function"]["arguments"] == '{"value":7}'
            assert messages[-1] == {"role": "tool", "tool_call_id": "call_qa", "content": "7"}
        return completion(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await validate_tool_roundtrip(
            client, url="https://qa.invalid/completions", token="st-fiction", model="qa-model"
        )
    assert len(requests) == 2
    assert all(r.headers["Authorization"] == "Bearer st-fiction" for r in requests)


@pytest.mark.parametrize(
    "failure",
    ["missing_done", "bad_arguments", "wrong_tool", "no_tools", "rejected_return", "empty_return"],
)
async def test_failed_tool_roundtrip_is_rejected_without_retry(failure):
    requests = []

    def handle(request):
        requests.append(request)
        response = completion(request)
        content = response.content.decode()
        if len(requests) == 1:
            if failure == "missing_done":
                content = content.replace("data: [DONE]", "")
            if failure == "bad_arguments":
                content = content.replace("7}", "8}")
            if failure == "wrong_tool":
                content = content.replace("echo_probe", "other_tool")
            if failure == "no_tools":
                content = 'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        else:
            if failure == "rejected_return":
                return httpx.Response(403)
            if failure == "empty_return":
                content = content.replace('"OK"', '""')
        return httpx.Response(200, content=content, headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError):
            await validate_tool_roundtrip(
                client, url="https://qa.invalid/completions", token="st-fiction", model="qa-model"
            )
    assert len(requests) == (2 if failure in {"rejected_return", "empty_return"} else 1)
