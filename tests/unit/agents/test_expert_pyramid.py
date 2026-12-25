"""Verify the shipped skill and the per-turn instructions, without measuring an LLM by a mock."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from scripts.windows.build_taxdesk_content import CONTENT, DESK, PYRAMID, build, direct_skills
from tests.unit.agents.test_chinese_output import tool_request
from tests.unit.agents.test_chinese_reply_guard import answered, request_for

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.content.release import inspect_archive
from octop.infra.content.workspace_update import expert_groups


def test_every_shipped_expert_gets_the_same_complete_skill_but_no_extra_package():
    payload, _ = build("2026.12.25")
    catalog, files = inspect_archive(payload)
    release = SimpleNamespace(catalog=catalog, files=files)
    configured = {r["id"]: r for r in json.loads((DESK / "roster.json").read_bytes())}
    packages = {p.id: set(p.skills) for p in catalog.packages}
    source = CONTENT / "catalog" / "skills" / PYRAMID
    expected = {
        path.relative_to(CONTENT / "catalog").as_posix(): path.read_bytes()
        for path in source.rglob("*")
        if path.is_file()
    }
    assert f"skills/{PYRAMID}/references/communication.md" in expected
    assert {e.id for e in catalog.experts} == configured.keys()
    for expert in catalog.experts:
        role = configured[expert.id]
        assert expert.packages == role["packages"]
        inherited = set().union(*(packages[key] for key in expert.packages))
        assert expert.skills.count(PYRAMID) == int(PYRAMID not in inherited)
        assert set(expert.skills) - {PYRAMID} == set(role["skills"]) - {PYRAMID}
        groups = expert_groups(release, expert.id)
        assert groups[f"skill:{PYRAMID}"] == expected
        assert "金字塔原理" in groups["expert"]["AGENTS.md"].decode()


@pytest.mark.parametrize(
    ("initial", "packages", "expected"),
    [
        ([], [], [PYRAMID]),
        (["existing"], ["business"], ["existing", PYRAMID]),
        ([PYRAMID, "existing"], [], [PYRAMID, "existing"]),
        ([PYRAMID, "existing"], ["custom"], ["existing"]),
        ([], ["custom"], []),
    ],
)
def test_future_expert_inherits_once_even_if_package_name_changes(initial, packages, expected):
    role = {"skills": list(initial), "packages": list(packages)}
    assert direct_skills(role, {"custom"}) == expected
    assert role == {"skills": initial, "packages": packages}


@pytest.mark.parametrize("provider", ["personal/custom", "kxcz-company/plus"])
async def test_each_answer_has_one_internal_outline_even_after_a_tool_or_followup(provider):
    rule = ChineseOutputMiddleware()
    messages = [
        HumanMessage("给出做法"),
        AIMessage("请确认范围。"),
        HumanMessage("只给一句微信。"),
        ToolMessage("已核对", tool_call_id="lookup"),
    ]
    for end in (1, 3, 4):
        request = request_for("新增专家").override(
            messages=messages[:end], model_settings={"model": provider}
        )
        reply = answered("您看哪天方便一起核对？")
        handler = AsyncMock(return_value=reply)
        assert await rule.awrap_model_call(request, handler) is reply
        handler.assert_awaited_once()
        submitted = handler.await_args.args[0]
        assert submitted.messages == request.messages
        policy = submitted.system_message.text
        for element in ("金字塔原理", "核心问题", "首句", "归组", "反证", "原文", "一句微信"):
            assert element in policy
        assert "不生成附件" in policy
        second = Mock(return_value=reply)
        rule.wrap_model_call(submitted, second)
        assert second.call_args.args[0].system_message.text == policy


def test_delegation_carries_the_outline_without_changing_the_requested_body():
    description = "按客户原文顺序核对，保持原来的格式。"
    request = tool_request("task", {"description": description})
    handler = Mock(return_value=ToolMessage("完成", tool_call_id="same-id"))
    ChineseOutputMiddleware().wrap_tool_call(request, handler)
    submitted = handler.call_args.args[0].tool_call["args"]["description"]
    assert submitted.startswith(description)
    assert "金字塔原理" in submitted and "原文、顺序、格式和篇幅优先" in submitted
    assert request.tool_call["args"]["description"] == description
