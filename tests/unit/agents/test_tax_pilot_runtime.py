import json
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from langchain_core.outputs import LLMResult

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.utils.paths import PathLayout


@pytest.fixture
def manager(tmp_path):
    paths = PathLayout(tmp_path / ".kxcz")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    yield AgentManager(repos=services.repos, paths=paths)
    db.close()


@pytest.mark.asyncio
async def test_manager_passes_real_callbacks_and_emits_timing_only_when_enabled(manager):
    manager._repos.agent_repo.create(
        agent_id="PILOT",
        user_id=None,
        name="pilot",
        config_json=json.dumps({"performance_tracing": True}),
    )
    harness = MagicMock()

    async def stream(agent_id, request):
        assert request["callbacks"][0] == "existing-callback"
        trace = request["callbacks"][-1]
        run = uuid4()
        trace.on_chat_model_start({}, [], run_id=run)
        trace.on_llm_new_token("answer", run_id=run)
        trace.on_llm_end(LLMResult(generations=[]), run_id=run)
        yield {"type": "token", "content": "answer"}

    harness.stream = stream
    manager._harness_manager = harness
    result = [
        chunk
        async for chunk in manager.stream(
            "PILOT", {"thread_id": "T", "callbacks": ["existing-callback"]}
        )
    ]
    measurements = result[-1]["measurements"]
    assert result[-1]["type"] == "performance"
    assert measurements["model_calls"] == 1
    assert measurements["models"][0]["first_text_ms"] is not None
    assert {x["name"] for x in measurements["phases"]} == {"queue", "prepare"}


def test_tool_is_opt_in_and_uses_existing_write_approval(manager):
    manager._repos.agent_repo.create(
        agent_id="PILOT",
        user_id=None,
        name="pilot",
        config_json=json.dumps(
            {
                "tax_calculation_workflow": {"enabled": True},
                "memory": {"memory_enabled": False},
                "security": {"hitl": {"enabled": True, "tools": ["write_file"]}},
            }
        ),
    )
    row = manager._repos.agent_repo.get("PILOT")
    assert row is not None
    config = manager._build_harness_config(row)
    assert "run_tax_calculation" in {t.name for t in config.tools}
    assert "run_tax_calculation" in config.interrupt_on
    manager._repos.agent_repo.create(agent_id="NORMAL", user_id=None, name="normal")
    normal = manager._repos.agent_repo.get("NORMAL")
    assert normal is not None
    assert "run_tax_calculation" not in {
        t.name for t in manager._build_harness_config(normal).tools
    }
