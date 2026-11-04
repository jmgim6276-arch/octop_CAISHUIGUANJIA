"""The Windows check command must not inherit development data or credentials."""

import runpy
from pathlib import Path


def test_pytest_process_does_not_receive_application_runtime_settings(monkeypatch):
    script = Path(__file__).resolve().parents[2] / "scripts/windows/dev.py"
    functions = runpy.run_path(str(script), run_name="windows_checks_test")
    checked = functions["checked"]
    monkeypatch.setitem(
        checked.__globals__,
        "environment",
        lambda: {
            "PATH": "tools",
            "OCTOP_HOME": "real-development-data",
            "OCTOP_COMPANY_MODEL_FILE": "company-credentials",
            "OCTOP_REQUIRE_SETUP_PASSWORD": "false",
        },
    )
    captured = {}
    monkeypatch.setattr(
        checked.__globals__["subprocess"], "run", lambda command, **kwargs: captured.update(kwargs)
    )
    checked(["pytest"], test_process=True)
    assert captured["env"] == {"PATH": "tools"}
