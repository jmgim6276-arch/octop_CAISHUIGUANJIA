"""Synthetic completion responses for model publication tests."""

import json

import httpx


def completion(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if not body.get("stream"):
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    if body["messages"][-1]["role"] == "tool":
        chunks = [{"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]}]
    else:
        chunks = [
            {
                "choices": [
                    {
                        "delta": {
                            "reasoning_content": "Synthetic reasoning",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_qa",
                                    "function": {"name": "echo_probe", "arguments": '{"value":'},
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "7}"}}]},
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        ]
    content = (
        "".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    )
    return httpx.Response(200, content=content, headers={"content-type": "text/event-stream"})
