"""Path checks for composite tools which perform internal file operations."""

from deepagents.middleware.filesystem import FilesystemPermission
from octop_harness.backends.workspace import BackendWorkspace
from octop_harness.middleware.filesystem_guard import filesystem_guard_block_reason


class WorkspaceFilePolicy:
    def __init__(self, workspace: BackendWorkspace, permissions: list[FilesystemPermission] | None):
        self.workspace = workspace
        # A path-scoped interrupt must fall back to normal approved file tools.
        self.permissions = [
            FilesystemPermission(
                operations=list(rule.operations),
                paths=list(rule.paths),
                mode="deny" if rule.mode == "interrupt" else rule.mode,
            )
            for rule in permissions or []
        ]

    def allowed(self, tool_name: str, path: str) -> bool:
        paths = (path, str(self.workspace.resolve_path(path)))
        return not any(
            filesystem_guard_block_reason(
                self.permissions, tool_name=tool_name, params={"file_path": value}
            )
            for value in paths
        )
