"""Private lookup credentials have no general-purpose tools or paid probes."""

import pytest

from octop.config import OctopConfig
from octop.infra.connectors.builder import validate_create_credentials
from octop.infra.connectors.catalog import get_catalog_entry
from octop.infra.connectors.probe import probe_connector


@pytest.mark.parametrize("kind", ["qcc-open", "qxy-open"])
async def test_private_probes_validate_locally_and_never_offer_tools(kind):
    entry = get_catalog_entry(kind)
    assert entry and entry.mcp_mode == "private"
    credentials = {"app_key": "test-app", "secret_key": "test-secret"}
    cleaned = validate_create_credentials(kind, {**credentials, "internal_token": "ignored"})
    assert cleaned == credentials
    assert await probe_connector(entry, cleaned, instance_id="probe", config=OctopConfig()) == {
        "ok": True,
        "tools": [],
        "local_only": True,
    }
    for bad in ("", None, False, "embedded\nnewline", "x" * 1025):
        with pytest.raises(ValueError):
            validate_create_credentials(kind, {**credentials, "app_key": bad})
    with pytest.raises(ValueError):
        validate_create_credentials(kind, {"app_key": "test-app"})
