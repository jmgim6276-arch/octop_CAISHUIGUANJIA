"""Keep optional business integrations out of login's critical path."""

from __future__ import annotations

import subprocess
import sys


def test_registering_customer_and_directory_routes_does_not_load_optional_sdks() -> None:
    # Run in a new interpreter; other tests use these libraries at collection time.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from octop.api.routers import auth_ldap, customers

assert auth_ldap.router.routes and customers.router.routes
assert "openpyxl" not in sys.modules
assert "ldap3" not in sys.modules
""",
        ],
        check=True,
    )


def test_history_recording_does_not_start_the_gateway_or_model_stack() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from octop.infra.history.recorder import RecordingTracker

assert not {"octop_gateway", "octop_harness", "deepagents"} & set(sys.modules)
from octop.infra.gateway.process import harness_workspace_for_agent
from octop.infra.gateway.process.message_keys import parse_checkpoint_ts_ms
assert callable(harness_workspace_for_agent)
assert parse_checkpoint_ts_ms(42) == 42000
assert "octop_harness" not in sys.modules
""",
        ],
        check=True,
    )
