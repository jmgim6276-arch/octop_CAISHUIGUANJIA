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
