"""An unavailable Windows desktop must not look like a missing module."""

from types import SimpleNamespace

import pytest

from octop.api.routers import tax_advisor as router


@pytest.mark.parametrize(
    ("address", "host", "binary", "reason"),
    [
        (None, True, True, "not_local"),
        ("example", True, True, "not_local"),
        ("192.0.2.1", False, False, "not_local"),
        ("127.0.0.1", False, True, "host_unavailable"),
        ("::1", True, False, "runtime_unavailable"),
        ("127.0.0.1", True, True, None),
    ],
)
def test_status_identifies_only_recoverable_category(monkeypatch, address, host, binary, reason):
    req = SimpleNamespace(client=SimpleNamespace(host=address) if address else None)
    monkeypatch.setattr(
        router.embedded.Host,
        "current",
        classmethod(lambda cls: cls(456, 789) if host else None),
    )
    monkeypatch.setattr(router.runtime, "available", lambda kind: kind != "native" or binary)
    assert router.status(req).model_dump() == {
        "native": reason is None,
        "native_reason": reason,
        "calculator": True,
        "analysis": True,
        "version": router.runtime.VERSION,
    }
