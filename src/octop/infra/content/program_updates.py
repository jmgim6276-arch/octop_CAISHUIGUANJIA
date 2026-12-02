"""Background installer downloads with pinned signatures and idle-only apply."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import platform
from pathlib import Path
from typing import Any

import httpx
from packaging.version import Version

from octop import __version__
from octop.infra.errors import ErrorCode, OctopError

from .catalog import ContentError, parse_json
from .program_releases import ProgramManifest, verify_program
from .runtime import trusted_keys
from .storage import atomic_json, store_path


def native_platform() -> str:
    return (
        "windows-arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "windows-amd64"
    )


class ProgramUpdates:
    def __init__(self, services: Any, manager: Any) -> None:
        self.services = services
        self.manager = manager
        self.accounts = services.company_client
        self.root = store_path(services.paths.root / "program-updates")
        self.task: asyncio.Task[None] | None = None
        self.progress: dict[str, Any] = {"phase": "idle", "downloaded": 0, "size": 0}
        self.lock = asyncio.Lock()
        self.reserved = False

    def status(self) -> dict[str, Any]:
        ready = self.root / "ready.json"
        data = parse_json(ready.read_bytes()) if ready.is_file() else {}
        manifest = self.progress.get("release", data.get("manifest"))
        phase = self.progress["phase"]
        if self.reserved and not (self.root / "apply.json").exists():
            self.manager.end_content_update()
            self.reserved = False
            phase = "failed"
            self.progress["phase"] = phase
        elif self.reserved:
            phase = "applying"
        if phase == "idle" and manifest:
            phase = "ready"
        return {
            **self.progress,
            "phase": phase,
            "release": manifest,
            "current_version": __version__,
            "desktop": bool(os.environ.get("OCTOP_DESKTOP_EXECUTABLE")),
        }

    def keys(self) -> Any:
        path = Path(self.services.config.company_content_trust_file)
        if not path.is_absolute():
            path = self.services.paths.root / path
        return trusted_keys(path)

    async def metadata(self, uid: int, session: str, suffix: str) -> Any:
        await self.accounts.verify(session, uid, force=True)
        binding = self.accounts.binding(session, uid)
        async with (
            httpx.AsyncClient(
                timeout=15,
                trust_env=False,
                follow_redirects=False,
                transport=self.accounts.transport,
            ) as client,
            client.stream(
                "GET",
                self.accounts.url + "/api/company-program/" + suffix,
                headers={"Authorization": "Bearer " + binding["remote_token"]},
            ) as response,
        ):
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 65_536:
                    raise ContentError("program metadata exceeds size limit")
            return parse_json(bytes(data))

    async def check(self, uid: int, session: str) -> dict[str, Any]:
        async with self.lock:
            await self.report_result(uid, session)
            if not os.environ.get("OCTOP_DESKTOP_EXECUTABLE"):
                return await asyncio.to_thread(self.status)
            if self.task and not self.task.done():
                return await asyncio.to_thread(self.status)
            response = await self.metadata(uid, session, "latest?platform=" + native_platform())
            release = response.get("release")
            if release is None:
                await self.clear_ready()
                return await asyncio.to_thread(self.status)
            keys = await asyncio.to_thread(self.keys)
            manifest = await asyncio.to_thread(verify_program, release["signature"], keys)
            if manifest.platform != native_platform() or Version(manifest.version) <= Version(
                __version__
            ):
                await self.clear_ready()
                return await asyncio.to_thread(self.status)
            existing = await asyncio.to_thread(self.status)
            if existing["phase"] == "ready" and existing["release"]["build"] == manifest.build:
                return existing
            self.progress = {
                "phase": "downloading",
                "downloaded": 0,
                "size": manifest.size,
                "release": manifest.model_dump(),
            }
            self.task = asyncio.create_task(
                self.download(uid, session, release["signature"], manifest)
            )
            return await asyncio.to_thread(self.status)

    async def download(
        self, uid: int, session: str, signed: Any, manifest: ProgramManifest
    ) -> None:
        temporary = self.root / (manifest.build + ".partial")
        try:
            await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True)
            binding = self.accounts.binding(session, uid)
            headers = {"Authorization": "Bearer " + binding["remote_token"]}
            offset = await asyncio.to_thread(
                lambda: temporary.stat().st_size if temporary.is_file() else 0
            )
            if offset >= manifest.size:
                try:
                    await asyncio.to_thread(self.validate_file, temporary, manifest)
                except (OSError, ContentError):
                    await asyncio.to_thread(temporary.unlink, missing_ok=True)
                    offset = 0
                else:
                    await self.finish_download(temporary, signed, manifest)
                    return
            if offset:
                headers["Range"] = f"bytes={offset}-"
            async with (
                httpx.AsyncClient(
                    timeout=httpx.Timeout(60, connect=8),
                    trust_env=False,
                    follow_redirects=False,
                    transport=self.accounts.transport,
                ) as client,
                client.stream(
                    "GET",
                    self.accounts.url + "/api/company-program/download?build=" + manifest.build,
                    headers=headers,
                ) as response,
            ):
                response.raise_for_status()
                if response.status_code == 206:
                    if not response.headers.get("content-range", "").startswith(f"bytes {offset}-"):
                        raise ContentError("invalid resumed installer response")
                else:
                    offset = 0
                output = await asyncio.to_thread(temporary.open, "ab" if offset else "wb")
                try:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        offset += len(chunk)
                        if offset > manifest.size:
                            raise ContentError("installer exceeds signed size")
                        await asyncio.to_thread(output.write, chunk)
                        self.progress["downloaded"] = offset
                finally:
                    await asyncio.to_thread(output.close)
            await self.finish_download(temporary, signed, manifest)
        except asyncio.CancelledError:
            raise
        except Exception:
            # No remote credentials, source paths or response bodies enter the UI.
            self.progress["phase"] = "failed"

    async def clear_ready(self) -> None:
        await asyncio.to_thread((self.root / "ready.json").unlink, missing_ok=True)
        self.progress = {"phase": "idle", "downloaded": 0, "size": 0}

    async def finish_download(
        self, temporary: Path, signed: Any, manifest: ProgramManifest
    ) -> None:
        self.progress["phase"] = "verifying"
        await asyncio.to_thread(self.validate_file, temporary, manifest)
        await asyncio.to_thread(os.replace, temporary, self.root / (manifest.build + ".exe"))
        await asyncio.to_thread(
            atomic_json,
            self.root / "ready.json",
            {"signature": signed, "manifest": manifest.model_dump()},
        )
        self.progress["phase"] = "ready"

    async def report_result(self, uid: int, session: str) -> None:
        path = self.root / "result.json"
        if not await asyncio.to_thread(path.is_file):
            return
        result = await asyncio.to_thread(lambda: parse_json(path.read_bytes()))
        if result.get("status") not in {"installed", "failed"}:
            return
        await self.accounts.verify(session, uid, force=True)
        binding = self.accounts.binding(session, uid)
        try:
            async with httpx.AsyncClient(
                timeout=15,
                trust_env=False,
                follow_redirects=False,
                transport=self.accounts.transport,
            ) as client:
                response = await client.post(
                    self.accounts.url + "/api/company-program/receipt",
                    headers={"Authorization": "Bearer " + binding["remote_token"]},
                    json={"build": result["build"], "status": result["status"]},
                )
                response.raise_for_status()
        except httpx.HTTPError:
            return  # Retry the bounded receipt on the next check.
        await asyncio.to_thread(path.unlink, missing_ok=True)

    @staticmethod
    def validate_file(path: Path, manifest: ProgramManifest) -> None:
        if path.stat().st_size != manifest.size:
            raise ContentError("installer size mismatch")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != manifest.sha256:
                raise ContentError("installer hash mismatch")

    async def apply(self, uid: int, session: str) -> None:
        if not os.environ.get("OCTOP_DESKTOP_EXECUTABLE"):
            raise OctopError(ErrorCode.FORBIDDEN, "desktop installer update required")
        state = await asyncio.to_thread(self.status)
        if state["phase"] != "ready":
            raise ContentError("installer is not ready")
        ready = await asyncio.to_thread(lambda: parse_json((self.root / "ready.json").read_bytes()))
        keys = await asyncio.to_thread(self.keys)
        manifest = await asyncio.to_thread(verify_program, ready["signature"], keys)
        available = await self.metadata(uid, session, "release?build=" + manifest.build)
        if available["release"]["signature"] != ready["signature"]:
            raise ContentError("installer publication identity changed")
        await asyncio.to_thread(self.validate_file, self.root / (manifest.build + ".exe"), manifest)
        if not self.manager.try_begin_content_update():
            raise OctopError(
                ErrorCode.COMPANY_CONTENT_BUSY,
                "finish tasks and terminal processes before restarting",
            )
        try:
            await asyncio.to_thread(atomic_json, self.root / "apply.json", ready)
            self.reserved = True
        except BaseException:
            self.manager.end_content_update()
            raise

    async def close(self) -> None:
        if self.task is not None and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task


def program_updates_for(server: Any) -> ProgramUpdates:
    runtime = server.app_runtime
    updates = getattr(runtime, "program_updates", None)
    if updates is None:
        updates = ProgramUpdates(server.services, runtime.agent_registry)
        runtime.program_updates = updates
    return updates
