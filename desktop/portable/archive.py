"""Create the portable ZIP when a system zip executable is unavailable."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import os
import zipfile
from pathlib import Path, PurePosixPath
from typing import NoReturn


def _filesystem_path(path: Path) -> Path:
    absolute = os.path.abspath(path)
    if os.name == "nt" and not absolute.startswith("\\\\?\\"):
        absolute = (
            "\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute
        )
    return Path(absolute)


def _walk_error(error: OSError) -> NoReturn:
    raise error


def write_feishu(archive: zipfile.ZipFile, packages: str, files: dict[str, bytes]) -> None:
    """Store the pure-Python SDK as a single site.addsitedir dependency.

    Only the import tree moves. Keep distribution metadata and licences in
    packages/. A new SDK shipping native code or data needs a packaging review.
    """
    if "lark_oapi/__init__.py" not in files:
        raise ValueError("Feishu SDK missing from customer package")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as sdk:
        for name in sorted(files):
            if "/__pycache__/" in name and name.endswith(".pyc"):
                source = importlib.util.source_from_cache(name)
                if Path(source).as_posix() in files:
                    continue
            if not name.startswith("lark_oapi/") or not name.endswith(".py"):
                raise ValueError(f"Unexpected Feishu SDK file: {name}")
            sdk.writestr(name, files[name])
    archive.writestr(packages + "/kxcz-feishu.zip", data.getvalue(), zipfile.ZIP_STORED)
    archive.writestr(packages + "/kxcz-feishu.pth", b"kxcz-feishu.zip\n")


MODEL_SDKS = ("openai", "anthropic")
_MODEL_ARCHIVE = "kxcz-models.zip"


def write_model_sdks(archive: zipfile.ZipFile, packages: str, files: dict[str, bytes]) -> None:
    """Keep the two Python client libraries importable as one site dependency.

    Keep dist-info, notices and native libraries outside. Reject changes to
    the resource layout rather than silently breaking an SDK at startup.
    """
    for package in MODEL_SDKS:
        if f"{package}/__init__.py" not in files:
            raise ValueError(f"Missing model SDK: {package}")
    data = io.BytesIO()
    # Only the outer installer compresses these files. Importing individual
    # modules then requires neither inflating nor creating per-module caches.
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_STORED) as sdk:
        # zipimport requires explicit directory records for namespace
        # subpackages such as anthropic._decoders.
        directories: set[str] = set()
        for name, body in sorted(files.items()):
            if "/__pycache__/" in name and name.endswith(".pyc"):
                source = importlib.util.source_from_cache(name)
                if Path(source).as_posix() in files:
                    continue
            path = Path(name)
            if (
                path.parts[0] not in MODEL_SDKS
                or ".." in path.parts
                or "\\" in name
                or not (name.endswith((".py", ".md")) or path.name in {"py.typed", ".keep"})
            ):
                raise ValueError(f"Unexpected model SDK file: {name}")
            for parent in path.parents:
                folder = parent.as_posix()
                if folder != "." and folder not in directories:
                    sdk.writestr(f"{folder}/", b"")
                    directories.add(folder)
            sdk.writestr(name, body)
    archive.writestr(f"{packages}/{_MODEL_ARCHIVE}", data.getvalue(), zipfile.ZIP_DEFLATED)
    archive.writestr(f"{packages}/kxcz-models.pth", f"{_MODEL_ARCHIVE}\n".encode("ascii"))


# Opt in only on reviewed Windows customer media. Each pin includes all paths
# and file hashes, including markers and resources. Review path-based reads
# and subprocess imports before accepting a new wheel.
_TOOL_PINS = {
    "langchain_community": "93a97b862a58a3cd043821f05c780ff3cec3b01c9c56ee5267001a618993a79a",  # 1208
    "langfuse": "7bb5328273c8c9cb68dbbdb89d15b82b23b24fad18c103b32b068c6af1ec774e",  # 523
    "openpyxl": "ddf1d4b3716a2424ee5b3cc4101760e03df9057f3f566782f07147320ed21f5d",  # 190
    "prompt_toolkit": "1c2a8d952ea0312714eb8259a9a8ea973c7f595fd74ea00c5e41731dd2da237f",  # 146
    "pyasn1_modules": "b73ab721020d28968d8e2c0c092a45c592291cc6bc5057046837c1fdd473b40b",  # 132
    "ldap3": "e562694f1b7143e79bfb9242a45db36148f00306fd1c81673b3da24a98b504ed",  # 111
    "aliyunsdkkms": "de79e396ebb4962497b68cbc77212669824cb125ee8640cf2f3ddf8cbd9d8e18",  # 97
}
# Upstream fixtures are retained as data outside sys.path. Keep pandas.testing,
# pandas._testing and numpy.testing themselves in their original locations.
_TEST_PINS = {
    "pandas/tests": "c3232989f03404807b68b242e30c5a9001e0ae8a4282aef5e281ca0eb5cc7adc",  # 1116
    "numpy/tests": "d00c0d66bba07ae154d4994bf924e9aab24d6543659645db89ce75d86f2dde1e",  # 12
    "numpy/_core/tests": "0d144f0060e3b116601cde986ba7a2941586977956882f8145751b2095b39cde",  # 101
    "numpy/f2py/tests": "b0ac5282d6eeb40c5273ca1b6994185cda6b837eeffc0a5974fbd4c86578cdd4",  # 135
    "numpy/fft/tests": "18012b791a93939e07e53c55c22973a8e75b8d8703ef5d1e8f05229bef7ca0ef",  # 3
    "numpy/lib/tests": "bf94cd07835225d7f3b91e1d6cfd22d3fd164bad056d313583e14a98671337f3",  # 33
    "numpy/linalg/tests": "4898db5861ad1e2ea225917260d3cf7a76a6be97d40bbc7a8ca4d7cbb17051bf",  # 4
    "numpy/ma/tests": "f6eddee1e6ff2ac49b843bd97a02647daecf588c52d2da9548f0e58c11b7f7ca",  # 9
    "numpy/matrixlib/tests": "d1f34780aefcab28092fa32559b535e9b67501b5f06980f1d603b94b9b022ca3",  # 8
    "numpy/polynomial/tests": "aab0aac98b5a36e6ccb107b27d0836d11786c6d4c3a2040e86efe19d1569d5ef",  # 11
    "numpy/random/tests": "1407e193f09144e3a7896e41dc9ba5f9e47c0f1f9b05e583e33cb518bc5d9c60",  # 25
    "numpy/typing/tests": "17096e350e433a1af4b2fffd104655fdbb5c4fb8ad2d376d7b66a4827bf0c570",  # 149
    "numpy/_pyinstaller/tests": "b4009d60c29854fc40eff5d72bfc1286e6d711682dc73f0c48ee76c631329dac",  # 3
    "numpy/testing/tests": "14f565195cdec652ab852e006e0acad840564bbfeb3cd06298756334fc601e76",  # 2
}
_TOOL_NAMES = {"kxcz-tools.pth", "kxcz-tools.zip", "kxcz-upstream-tests.zip"}


def tool_group(name: str) -> str | None:
    """Return the reviewed subtree, or None to preserve the ordinary layout."""
    parts = name.split("/")
    top = parts[0]
    if top.casefold() in _TOOL_NAMES:
        raise ValueError(f"Reserved tool name: {name}")
    if top in _TOOL_PINS:
        return top
    if top in {"numpy", "pandas"} and "tests" in parts:
        group = "/".join(parts[: parts.index("tests") + 1])
        if group not in _TEST_PINS:
            raise ValueError(f"Unreviewed tests folder: {name}")
        return group
    return None


def _group_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def write_tools(archive: zipfile.ZipFile, packages: str, files: dict[str, bytes]) -> None:
    """Bundle only frozen inputs. Distribution metadata stays in the outer tree."""
    expected = {**_TOOL_PINS, **_TEST_PINS}
    grouped: dict[str, dict[str, bytes]] = {name: {} for name in expected}
    for name, data in files.items():
        group = tool_group(name)
        if (
            not group
            or "\\" in name
            or ":" in name
            or any(part in {"", ".", ".."} for part in name.split("/"))
        ):
            raise ValueError(f"Invalid tools member: {name}")
        if "/__pycache__/" in name and name.endswith(".pyc"):
            source = importlib.util.source_from_cache(name)
            if Path(source).as_posix() in files:
                continue
        grouped[group][name] = data
    for group, pin in expected.items():
        if not grouped[group] or _group_digest(grouped[group]) != pin:
            raise ValueError(f"Tool inventory changed, review dependency: {group}")

    for tests, groups, leaf in (
        (False, _TOOL_PINS, "kxcz-tools.zip"),
        (True, _TEST_PINS, "kxcz-upstream-tests.zip"),
    ):
        data = io.BytesIO()
        compression = zipfile.ZIP_DEFLATED if tests else zipfile.ZIP_STORED
        with zipfile.ZipFile(data, "w", compression=compression) as inner:
            directories: set[str] = set()
            for group in sorted(groups):
                for name, body in sorted(grouped[group].items()):
                    # Explicit directory entries enable namespace packages and resources.
                    for parent in PurePosixPath(name).parents:
                        folder = parent.as_posix()
                        if folder != "." and folder not in directories:
                            inner.writestr(zipfile.ZipInfo(f"{folder}/"), b"")
                            directories.add(folder)
                    inner.writestr(zipfile.ZipInfo(name), body, compress_type=compression)
        outer = zipfile.ZIP_STORED if tests else zipfile.ZIP_DEFLATED
        archive.writestr(f"{packages}/{leaf}", data.getvalue(), outer)
    archive.writestr(f"{packages}/kxcz-tools.pth", b"kxcz-tools.zip\n")


def _regenerable_cache(path: Path) -> bool:
    """Keep source-less bytecode and unrelated resources, even in cache directories."""
    if path.suffix != ".pyc" or path.parent.name != "__pycache__":
        return False
    try:
        source = Path(importlib.util.source_from_cache(str(path)))
    except ValueError:
        return False
    return source.parent == path.parent.parent and source.is_file()


def create_archive(
    output: Path,
    tree: Path,
    *,
    bundle_feishu: bool = False,
    bundle_models: bool = False,
    bundle_tools: bool = False,
) -> None:
    root = _filesystem_path(tree)
    destination = _filesystem_path(output)
    if not root.is_dir():
        raise FileNotFoundError(root)
    if destination.is_relative_to(root):
        raise ValueError("portable archive output must be outside its input tree")
    tools: dict[str, bytes] = {}
    modules: dict[str, bytes] = {}
    models: dict[str, bytes] = {}
    packages = root / "packages"
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # shutil.make_archive uses ordinary Windows paths and can silently omit
        # files whose full name reaches MAX_PATH. Extend syscall paths only;
        # archive members must retain normal relative names on every platform.
        for directory, subfolders, names in os.walk(root, onerror=_walk_error):
            folder = Path(directory)
            if bundle_tools and folder.is_relative_to(packages):
                if tool_group(folder.relative_to(packages).as_posix()) is not None:
                    for name in names:
                        path = folder / name
                        tools[path.relative_to(packages).as_posix()] = path.read_bytes()
                    continue
                if folder == packages:
                    for name in names:
                        if tool_group(name) is not None:
                            raise ValueError(f"Expected a tool directory: {name}")
            if bundle_models and any(folder.is_relative_to(packages / sdk) for sdk in MODEL_SDKS):
                for name in names:
                    path = folder / name
                    models[path.relative_to(packages).as_posix()] = path.read_bytes()
                continue
            if bundle_feishu and folder.is_relative_to(packages / "lark_oapi"):
                for name in names:
                    path = folder / name
                    modules[path.relative_to(packages).as_posix()] = path.read_bytes()
                continue
            if (
                bundle_tools
                and folder.name == "__pycache__"
                and (
                    folder.is_relative_to(packages)
                    or folder.is_relative_to(root / "runtime" / "Lib")
                )
            ):
                remaining = [name for name in names if not _regenerable_cache(folder / name)]
                if names and not remaining and not subfolders:
                    continue
                names = remaining
            archive.write(folder, folder.relative_to(root.parent).as_posix())
            for name in names:
                path = folder / name
                if (
                    bundle_feishu
                    and folder == packages
                    and name in {"kxcz-feishu.pth", "kxcz-feishu.zip"}
                ):
                    raise ValueError(f"Reserved SDK file already exists: {name}")
                if (
                    bundle_models
                    and folder == packages
                    and name in {"kxcz-models.pth", _MODEL_ARCHIVE}
                ):
                    raise ValueError(f"Reserved SDK file already exists: {name}")
                archive.write(path, path.relative_to(root.parent).as_posix())
        if bundle_tools:
            write_tools(archive, f"{root.name}/packages", tools)
        if bundle_models:
            write_model_sdks(archive, f"{root.name}/packages", models)
        if bundle_feishu:
            write_feishu(archive, f"{root.name}/packages", modules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--bundle-feishu", action="store_true")
    parser.add_argument("--bundle-models", action="store_true")
    parser.add_argument("--bundle-tools", action="store_true")
    args = parser.parse_args()
    create_archive(
        args.output,
        args.tree,
        bundle_feishu=args.bundle_feishu,
        bundle_models=args.bundle_models,
        bundle_tools=args.bundle_tools,
    )
