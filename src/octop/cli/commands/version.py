"""octop version command."""

from __future__ import annotations

import click

from octop.i18n import tr


@click.command("version", help=tr("brand.cli_version_help"))
def version() -> None:
    """Show the installed octop version."""
    try:
        from importlib.metadata import version as _v

        v = _v("octop")
    except Exception:
        v = "unknown"
    click.echo(f"KXCZ v{v}")
