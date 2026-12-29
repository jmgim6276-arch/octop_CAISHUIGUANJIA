"""Private, thread-scoped snapshots of files actually produced by a tool call."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
import stat
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import Any

from octop.infra.agents.threads.business_tables import TableMismatch, review_snapshot
from octop.infra.agents.threads.reading import render_reading

logger = logging.getLogger(__name__)

DOCUMENT_TYPES = frozenset(
    {".csv", ".xlsx", ".docx", ".pptx", ".pdf", ".md", ".txt", ".json", ".png", ".jpg", ".jpeg"}
)
# The Windows native-open route also uses DOCUMENT_TYPES. Inspect generated
# web reports without making active content downloadable or directly openable.
REVIEW_TYPES = frozenset(
    {
        ".txt",
        ".md",
        ".markdown",
        ".html",
        ".htm",
        ".xhtml",
        ".csv",
        ".tsv",
        ".docx",
        ".xlsx",
        ".pptx",
    }
)


def _key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


_REPORT_NAMES = {
    "analysis": "分析报告",
    "report": "报告",
    "summary": "汇总",
    "result": "处理结果",
    "audit-draft": "审计报告草稿",
    "audit-report": "审计报告",
    "workpapers": "工作底稿",
    "audit-workpapers": "审计工作底稿",
    "vat-implementation": "增值税执行方案",
    "income-statement": "利润表",
    "balance-sheet": "资产负债表",
    "cash-flow": "现金流量表",
    "cash-flow-statement": "现金流量表",
    "profit-and-loss": "利润表",
    "profit-loss": "利润表",
    "transaction-detail": "交易明细",
    "financial-report": "财务报告",
    "annual-report": "年度报告",
    "quarterly-report": "季度报告",
    "monthly-report": "月度报告",
    "presentation": "演示文稿",
    "slides": "演示文稿",
    "dashboard": "分析看板",
    "report-template": "报告模板",
    "case-report-template": "案例报告模板",
    "tax-calculation-template": "税费测算模板",
    "response": "风险应对台账",
    "depreciation": "折旧测算表",
    "onboarding": "客户交接清单",
    "investment": "投资评价表",
    "consolidation": "合并报表",
    "final-accounts": "竣工决算表",
    "trade-reconciliation": "外贸对账表",
    "nonprofit": "非营利组织净资产表",
    "responsibility": "经济责任审计表",
    "tax-workpapers": "税务工作底稿",
    "quote": "报价单",
    "risk-check": "风险排查表",
    "sample": "示例",
}


def delivery_name(path: Path) -> str:
    """Name the downloadable copy, keeping the workspace and every reference intact."""
    stem = path.stem
    if not re.search("[a-zA-Z]", stem):
        return path.name
    key = re.sub(r"[ _-]+", "-", stem.lower())
    if key in _REPORT_NAMES:
        return _REPORT_NAMES[key] + path.suffix
    # Preserve dates on common, versioned exports. Do not rewrite a workspace
    # path, including original references in result.json or formulas.
    dated = re.fullmatch(r"(.+?)-(\d{4}(?:-?\d{2}){0,2})", key)
    if dated and dated[1] in _REPORT_NAMES:
        return f"{_REPORT_NAMES[dated[1]]}-{dated[2]}{path.suffix}"
    # An otherwise Chinese title may contain a business identifier or a
    # standard technical term. Keep it intact, but not arbitrary English prose.
    if re.search("[一-鿿]", stem):
        prose = re.sub(
            r"(?<![A-Za-z0-9])(?:[A-Z]{1,8}[-_]?\d+|ERP|IFRS|PDF|CSV|API|SKU)(?![A-Za-z0-9])",
            "",
            stem,
        )
        if not re.search("[a-zA-Z]", prose):
            return path.name
    # A numeric discriminator keeps otherwise indistinguishable template exports apart.
    label = re.sub(r"[^一-鿿0-9]+", " ", stem).strip()[:72]
    if not re.search("[一-鿿]", label):
        label = ("生成文件 " + label).strip()
    number = int(_key(path.name)[:12], 16) % 1_000_000
    return f"{label}-{number:06d}{path.suffix}"


def output_path(workspace: Path, raw: str, *, review: bool = False) -> Path | None:
    """Accept only document outputs beneath the local workspace, without links."""
    value = raw.replace("\\", "/")
    host_path = Path(value)
    if host_path.is_absolute() and host_path.is_relative_to(workspace):
        value = host_path.relative_to(workspace).as_posix()
    rel = PurePosixPath(value.removeprefix("/"))
    if not rel.parts or rel.parts[0] not in {"outputs", "outbound", "generated"}:
        return None
    if rel.suffix.lower() not in DOCUMENT_TYPES and not (
        review and rel.suffix.lower() in REVIEW_TYPES
    ):
        return None
    current = workspace
    for part in rel.parts:
        if (
            part.startswith(".")
            or part.endswith((" ", "."))
            or re.search(r'[<>:"|?*\x00-\x1f]', part)
            or PureWindowsPath(part).is_reserved()
        ):
            return None
        current = current / part
        if current.is_symlink() or current.is_junction():
            return None
    if current.exists() and (not current.is_file() or current.stat().st_nlink != 1):
        return None
    return current


def declared_script_outputs(command: str) -> tuple[str, bool] | None:
    """Read literal Python script CLI declarations; never interpret shell syntax."""
    if any(token in command for token in (";", "|", "&", "$", "`", ">", "<", "\n")):
        return None
    try:
        argv = [arg.strip("\"'") for arg in shlex.split(command, posix=False)]
    except ValueError:
        return None
    if len(argv) < 4 or Path(argv[0]).stem.lower() not in {"python", "python3", "py"}:
        return None
    if not argv[1].lower().endswith(".py"):
        return None
    for index, arg in enumerate(argv[:-1]):
        if arg in {"--output", "--output-dir"}:
            target = argv[index + 1].replace("\\", "/").rstrip("/")
            if target.startswith("outputs/") and len(PurePosixPath(target).parts) >= 2:
                return target, arg == "--output-dir"
    return None


def _document_stamp(path: Path) -> str:
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def output_stamps(
    workspace: Path, target: str, directory: bool, can_read: Callable[[str], bool] = lambda _: True
) -> dict[str, str]:
    if not directory:
        path = output_path(workspace, target, review=True)
        return (
            {target: _document_stamp(path)} if path and path.is_file() and can_read(target) else {}
        )
    probe = output_path(workspace, target + "/probe.txt")
    if probe is None or not probe.parent.is_dir():
        return {}
    found: dict[str, str] = {}
    for parent, folders, names in os.walk(probe.parent, followlinks=False):
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".")
            and not (Path(parent) / name).is_junction()
            and not (Path(parent) / name).is_symlink()
        ]
        for name in names:
            rel = (Path(parent) / name).relative_to(workspace).as_posix()
            path = output_path(workspace, rel, review=True)
            if path is not None and path.is_file() and can_read(rel):
                found[rel] = _document_stamp(path)
    return found


def declared_manifest(
    workspace: Path, folder: str, files: dict[str, str], previous: dict[str, str]
) -> set[str] | None:
    """The installed business_delivery scripts emit result.json in their declared directory."""
    name = folder + "/result.json"
    if name not in files or files[name] == previous.get(name):
        return None
    path = output_path(workspace, name)
    if path is None or path.stat().st_size > 1024 * 1024:
        return None
    try:
        result = json.loads(path.read_bytes())
    except (ValueError, UnicodeError):
        return None
    if not isinstance(result, dict) or result.get("status") != "completed":
        return None
    fields = result.get("artifacts", result.get("evidence_files"))
    if not isinstance(fields, list):
        return None
    # The script's control receipt is not itself a business document.
    return {folder + "/analysis.md", *(v for v in fields if isinstance(v, str) and v in files)} - {
        name
    }


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class DocumentLanguageError(ValueError):
    """A generated business document needs revision before it can be attached."""


class TurnDeliverables:
    def __init__(self, profile: Path, thread_id: str) -> None:
        self.directory = profile / "chat-deliverables" / _key(thread_id)
        if os.name == "nt":
            # Use the extended path for this private store only, including reads,
            # temporary siblings and the final atomic rename of nested receipts.
            longest = self.directory / "entries" / ("0" * 32) / ("0" * 32 + ".json")
            if len(str(longest.absolute()).encode("utf-16-le", "surrogatepass")) >= 480:
                from octop.infra.backend.windows_paths import _extended

                self.directory = Path(_extended(self.directory.absolute()))

    def capture(
        self,
        workspace: Path,
        raw: str,
        call_id: str,
        *,
        created: bool,
        review_only: bool = False,
        question: str = "",
        typeset: bool = False,
        citation_review: Callable[[str], str] | None = None,
    ) -> dict[str, str] | None:
        path = output_path(workspace, raw, review=True)
        if not call_id or path is None or not path.is_file():
            return None
        objects = self.directory / "objects"
        objects.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
            # No review parser accepts a file above 8 MiB. Avoid staging
            # an unbounded duplicate when no snapshot will be retained.
            inspect_only = review_only or path.suffix.lower() not in DOCUMENT_TYPES
            if inspect_only and info.st_size > 8 * 1024 * 1024:
                return None
            with NamedTemporaryFile(dir=objects, delete=False) as out:
                temporary = Path(out.name)
                checksum = hashlib.sha256()
                try:
                    while chunk := source.read(1024 * 1024):
                        checksum.update(chunk)
                        out.write(chunk)
                    if (
                        out.tell() != info.st_size
                        or info.st_mtime_ns != os.fstat(source.fileno()).st_mtime_ns
                        or output_path(workspace, raw, review=True) != path
                        or not os.path.samestat(path.stat(), info)
                    ):
                        return None
                    digest = checksum.hexdigest()
                    out.close()
                    # Inspect the exact captured bytes, never a user-supplied path or
                    # a second read from an editable workspace.
                    from octop.infra.agents.threads.document_language import document_issue

                    if issue := document_issue(temporary, path.suffix):
                        raise DocumentLanguageError(issue)
                    # A later "send that file" need not restate the original task.
                    # Remember only the rejected version, never the user's question.
                    # One key keeps this path shorter than the object path on Windows.
                    name = os.path.normcase(path.relative_to(workspace).as_posix())
                    rejected = self.directory / "rejected" / _key(name + "\0" + digest)
                    if path.suffix.lower() in {".csv", ".tsv"} and rejected.is_file():
                        raise TableMismatch("此版本未通过表格复核，请先修正差额、汇总或来源。")
                    # Forwarding an old version must not evaluate it against
                    # new facts in the current question or mark it rejected.
                    if review_only:
                        return None
                    try:
                        summary = review_snapshot(temporary, path.suffix, question)
                    except TableMismatch as exc:
                        try:
                            _atomic(rejected, b"")
                        except OSError as err:
                            # A storage failure must not turn the mismatch into a success.
                            raise exc from err
                        raise
                    if inspect_only:
                        if citation_review and path.suffix.lower() in {".html", ".htm", ".xhtml"}:
                            from octop.infra.knowledge.parse import _html_text

                            # Return advice to the writer, never a receipt or a
                            # native-open link for active web content.
                            with temporary.open(encoding="utf-8-sig", errors="replace") as html:
                                visible = _html_text(html.read(500_000))
                            if note := citation_review(visible):
                                return {"citation_review": note}
                        return None
                    blob = objects / digest
                    if not blob.exists():
                        temporary.replace(blob)
                finally:
                    out.close()
                    temporary.unlink(missing_ok=True)
        relative = path.relative_to(workspace).as_posix()
        if typeset and path.suffix.lower() in {".md", ".txt"} and info.st_size <= 400_000:
            # Convert the reviewed snapshot, never re-open a mutable workspace draft.
            try:
                return self.manuscript(
                    Path(delivery_name(path)).stem,
                    blob.read_text(encoding="utf-8-sig"),
                    call_id,
                    created=created,
                    parent=PurePosixPath(relative).parent,
                    citation_review=citation_review,
                )
            except Exception:
                # Keep unsupported or complex user files accessible as originals.
                logger.warning("Unable to typeset the verified text file", exc_info=True)
        return self._publish(
            relative,
            delivery_name(path),
            call_id,
            digest,
            created,
            summary,
            citation_review=citation_review,
        )

    def manuscript(
        self,
        title: str,
        text: str,
        call_id: str,
        *,
        created: bool = True,
        parent: PurePosixPath | None = None,
        citation_review: Callable[[str], str] | None = None,
    ) -> dict[str, str]:
        """Store one passive HTML + DOCX pair from the exact same accepted text."""
        from octop.infra.agents.threads.expert_document import render_expert_document

        if parent is None:
            parent = PurePosixPath("generated")
        if not (
            call_id
            and title
            and not title.startswith(".")
            and not re.search(r'[<>:"|?*\\/\x00-\x1f]', title)
            and not PureWindowsPath(title + ".docx").is_reserved()
            and parent.parts
            and parent.parts[0] in {"outputs", "generated", "outbound"}
            and not any(part.startswith(".") for part in parent.parts)
        ):
            raise ValueError("invalid manuscript name")
        objects = self.directory / "objects"
        for directory in (
            self.directory.parent,
            self.directory,
            objects,
            self.directory / "entries",
            self.directory / "entries" / _key(call_id),
        ):
            if directory.is_symlink() or directory.is_junction():
                raise ValueError("unsafe manuscript directory")
        name = title + ".docx"
        review_note = citation_review(text) if citation_review else ""
        if review_note:
            text += "\n\n## 引用复核\n\n" + review_note
        document, page = render_expert_document(title, text)
        digest = hashlib.sha256(document).hexdigest()
        _atomic(objects / digest, document)
        entry = self._publish((parent / name).as_posix(), name, call_id, digest, created, "", page)
        if review_note:
            entry["citation_review"] = review_note
        return entry

    def _publish(
        self,
        relative: str,
        name: str,
        call_id: str,
        digest: str,
        created: bool,
        summary: str,
        html: bytes | None = None,
        citation_review: Callable[[str], str] | None = None,
    ) -> dict[str, str]:
        blob = self.directory / "objects" / digest
        entry = {
            "id": _key(call_id) + _key(relative),
            "call_id": call_id,
            "path": relative,
            "name": name,
            "kind": "created" if created else "updated",
            "digest": digest,
        }
        # One receipt, one version. The derivative is private to this thread.
        # Never grant native-open privileges to arbitrary model-generated HTML.
        page = self._reading_path(entry)
        review_note = ""
        if html is not None:
            if page is None or len(html) > 16 * 1024 * 1024:
                raise ValueError("reading copy unavailable")
            _atomic(page, html)
            entry["reading_digest"] = hashlib.sha256(html).hexdigest()
        elif page is not None:
            try:

                def check(text: str) -> str:
                    nonlocal review_note
                    if citation_review:
                        review_note = citation_review(text)
                    return review_note

                rendered = render_reading(entry["name"], blob, check if citation_review else None)
                _atomic(page, rendered)
                entry["reading_digest"] = hashlib.sha256(rendered).hexdigest()
            except Exception:
                # An unavailable preview must not cost the user the original file.
                logger.warning("Could not prepare a reading copy for %s", entry["id"])
        _atomic(
            self.directory / "entries" / _key(call_id) / (entry["id"][32:] + ".json"),
            json.dumps(entry).encode(),
        )
        result = {key: entry[key] for key in ("id", "name", "path", "kind", "digest")}
        if review_note:
            result["citation_review"] = review_note
        if summary:
            result["table_summary"] = summary
        return result

    def _read(self, item: str) -> tuple[dict[str, str], Path, float] | None:
        """Read a single snapshot, including legacy manifests written by the desktop shell."""
        if not re.fullmatch(r"[0-9a-f]{64}", item):
            return None
        manifest = self.directory / "entries" / item[:32] / (item[32:] + ".json")
        objects = self.directory / "objects"
        try:
            for parent in (
                self.directory.parent,
                self.directory,
                manifest.parent.parent,
                manifest.parent,
                objects,
            ):
                if parent.is_symlink() or parent.is_junction():
                    return None
            info = manifest.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536:
                return None
            entry = json.loads(manifest.read_bytes())
            if not isinstance(entry, dict) or not all(
                isinstance(entry.get(key), str)
                for key in ("id", "name", "path", "kind", "digest", "call_id")
            ):
                return None
            relative = PurePosixPath(entry["path"])
            if (
                entry["id"] != item
                or item != _key(entry["call_id"]) + _key(entry["path"])
                or not re.fullmatch(r"[0-9a-f]{64}", entry["digest"])
                or entry["kind"] not in ("created", "updated")
                or len(relative.parts) < 2
                or relative.parts[0] not in ("outbound", "outputs", "generated")
                or any(part.startswith(".") for part in relative.parts)
                or Path(entry["name"]).name != entry["name"]
                or entry["name"].startswith(".")
                or re.search(r'[<>:"|?*\\\x00-\x1f]', entry["name"])
                or Path(entry["name"]).suffix.lower() != relative.suffix.lower()
                or relative.suffix.lower() not in DOCUMENT_TYPES
                or re.search(r'[<>:"|?*\\\x00-\x1f]', entry["path"])
                or PureWindowsPath(entry["name"]).is_reserved()
            ):
                return None
            blob = objects / entry["digest"]
            details = blob.lstat()
            if stat.S_ISREG(details.st_mode) and details.st_nlink == 1:
                # Older clients persisted the raw English name. Project only
                # after validating the stored name, never rewrite the manifest.
                entry["name"] = delivery_name(Path(entry["name"]))
                return entry, blob, info.st_mtime
        except (OSError, ValueError, RecursionError):
            return None
        return None

    def get(self, item: str) -> tuple[str, Path] | None:
        result = self._read(item)
        return (result[0]["name"], result[1]) if result else None

    def _reading_path(self, entry: dict[str, str]) -> Path | None:
        folder = self.directory / "readings"
        for directory in (self.directory.parent, self.directory, folder):
            if directory.is_symlink() or directory.is_junction():
                return None
        # Keep the cache path shorter than the original object even in deep Windows profiles.
        key = _key(entry["name"] + "\0" + entry["digest"])
        return folder / ("v1-" + key + ".html")

    def reading(self, item: str) -> tuple[str, bytes] | None:
        """Resolve by the original receipt only, including pre-reading-version receipts."""
        result = self._read(item)
        if result is None:
            return None
        entry, blob, _ = result
        try:
            if _document_stamp(blob) != entry["digest"]:
                return None
        except OSError:
            return None
        name = Path(entry["name"]).stem[:180] + "-阅读版.html"
        page = self._reading_path(entry)
        expected = entry.get("reading_digest")
        if page and isinstance(expected, str) and re.fullmatch(r"[a-f0-9]{64}", expected):
            try:
                info = page.lstat()
                if (
                    stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1
                    and info.st_size <= 16 * 1024 * 1024
                ):
                    data = page.read_bytes()
                    if hashlib.sha256(data).hexdigest() == expected:
                        return name, data
            except OSError:
                pass
        # Do not change a legacy receipt's modification time or trust a damaged copy.
        return name, render_reading(entry["name"], blob)

    def versions(self) -> list[dict[str, Any]]:
        """Return only the public fields, never local paths, digests or tool arguments."""
        entries = self.directory / "entries"
        rows = []
        try:
            if any(
                p.is_symlink() or p.is_junction()
                for p in (self.directory.parent, self.directory, entries)
            ):
                return []
            for group in entries.iterdir():
                if (
                    not re.fullmatch(r"[0-9a-f]{32}", group.name)
                    or group.is_symlink()
                    or group.is_junction()
                ):
                    continue
                for path in group.glob("*.json"):
                    result = self._read(group.name + path.stem)
                    if result:
                        entry, _, modified = result
                        rows.append(
                            {
                                **{key: entry[key] for key in ("id", "name", "path", "kind")},
                                "modified": modified,
                            }
                        )
        except OSError:
            pass
        return sorted(rows, key=lambda row: (row["modified"], row["id"]), reverse=True)
