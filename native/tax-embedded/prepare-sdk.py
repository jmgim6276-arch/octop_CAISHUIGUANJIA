"""Bootstrap just the x64 worker SDK and the pinned OFD adapter for build-word.ps1."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

QT = "qtbase-everywhere-src-5.15.2"
QT_HASH = "6bc369d0a9d24f185abcd718ee0f003b8da09ddeef4f90b35088bd46152b7507"
MAVEN = "https://repo.maven.apache.org/maven2"
OFDRW = "ofdrw-converter-2.5.1-sources.jar"
ECJ = "ecj-3.35.0.jar"
JRE = "OpenJDK17U-jre_x64_windows_hotspot_17.0.18_8.zip"
ADAPTER_HASH = "1f62d8fb205263f5a9b72546f99e16dbef713faff7d998ac836505d883acc821"


def check(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected SHA-256 for {path.name}")


def download(path: Path, url: str, expected: str) -> None:
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / path.name
            with urlopen(url, timeout=120) as response, temp.open("xb") as output:
                shutil.copyfileobj(response, output)
            check(temp, expected)
            temp.rename(path)
    check(path, expected)


def sdk_files(sdk: Path) -> None:
    # aqt obtains package checksums and sets Qt's installation prefix.
    tool = ["uvx", "--from", "aqtinstall==3.3.0", "aqt"]
    if not (sdk / "5.15.2/mingw81_64/bin/qmake.exe").is_file():
        subprocess.run(
            [
                *tool,
                "install-qt",
                "windows",
                "desktop",
                "5.15.2",
                "win64_mingw81",
                "-O",
                str(sdk),
                "--archives",
                "qtbase",
                "--timeout",
                "90",
            ],
            cwd=sdk,
            check=True,
        )
    if not (sdk / "Tools/mingw810_64/bin/mingw32-make.exe").is_file():
        subprocess.run(
            [
                *tool,
                "install-tool",
                "windows",
                "desktop",
                "tools_mingw",
                "qt.tools.win64_mingw810",
                "-O",
                str(sdk),
                "--timeout",
                "90",
            ],
            cwd=sdk,
            check=True,
        )
    archive = sdk / "qt-source.zip"
    download(archive, f"https://download.qt.io/archive/qt/5.15/5.15.2/submodules/{QT}.zip", QT_HASH)
    # Required by the upstream runtime64_notices.py. Extract only notices.
    with zipfile.ZipFile(archive) as files:
        names = {f"{QT}/LICENSE.GPL3", f"{QT}/LICENSE.LGPL3", f"{QT}/src/3rdparty/zlib/LICENSE"}
        for name in files.namelist():
            if not name.startswith(QT + "/src/") or not name.endswith("/qt_attribution.json"):
                continue
            content = files.read(name).decode("utf-8-sig")
            if "qtcore" not in content.lower() and "qtgui" not in content.lower():
                continue
            names.add(name)
            for rel in re.findall(r'"LicenseFile"\s*:\s*"([^"]+)"', content):
                path = ((sdk / name).parent / rel).resolve()
                path.relative_to(sdk / QT)
                names.add(path.relative_to(sdk).as_posix())
        for name in names:
            files.extract(name, sdk)


def font_view(source: Path, sdk: Path, runtime: Path) -> None:
    # Rebuild the audited OFDRW patch using a full JRE with java.compiler.
    # The bundled customer JRE is deliberately trimmed and lacks this module.
    adapter = sdk / "scm-ofd-font-view.jar"
    if adapter.exists():
        check(adapter, ADAPTER_HASH)
        return
    origin = source / "packaging/ofdrw"
    sys.path.insert(0, str(origin))
    import build_font_view as recipe

    download(sdk / OFDRW, f"{MAVEN}/org/ofdrw/ofdrw-converter/2.5.1/{OFDRW}", recipe.PINNED_SOURCE)
    download(
        sdk / ECJ,
        f"{MAVEN}/org/eclipse/jdt/ecj/3.35.0/{ECJ}",
        "b89df382369f2d16b19b67085426dc0fb7401fe1ad9fba1806af4e9729f5d1c0",
    )
    download(
        sdk / JRE,
        f"https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.18%2B8/{JRE}",
        "95c9ebe3ee16baab7239531757513d9a03799ca06483ef2f3b530e81e93e7b5b",
    )
    check(
        runtime / "lib/ofdrw-converter-2.5.1.jar",
        "3e6150d3daf21685e1db81d5502a90dc8265f742c83b4070a01bdc92f386b668",
    )
    check(
        runtime / "lib/pdfbox-3.0.8.jar",
        "97647cfbde61ebcfc06b4cf8c9b0ffcaaee073396eceb4a7f6836a9b9128903c",
    )
    with tempfile.TemporaryDirectory(dir=sdk) as folder:
        work = Path(folder)
        with zipfile.ZipFile(sdk / JRE) as jre:
            jre.extractall(work)
        java = next(work.glob("*/bin/java.exe"))
        code = work / recipe.SOURCE
        code.parent.mkdir(parents=True)
        with zipfile.ZipFile(sdk / OFDRW) as jar:
            code.write_bytes(jar.read(recipe.SOURCE).replace(b"\r\n", b"\n"))
        subprocess.run(
            ["git", "apply", "--ignore-space-change", "-"],
            cwd=work,
            check=True,
            input=(origin / "font-view.patch").read_bytes().replace(b"\r\n", b"\n"),
        )
        output = work / "classes"
        output.mkdir()
        deps = os.pathsep.join(str(p) for p in sorted((runtime / "lib").glob("*.jar")))
        subprocess.run(
            [
                str(java),
                "-Duser.home=" + folder,
                "-Djava.io.tmpdir=" + folder,
                "-cp",
                str(sdk / ECJ),
                "org.eclipse.jdt.internal.compiler.batch.Main",
                "-proc:none",
                "-g:none",
                "-source",
                "1.8",
                "-target",
                "1.8",
                "-encoding",
                "UTF-8",
                "-classpath",
                deps,
                "-d",
                str(output),
                str(code),
            ],
            cwd=work,
            check=True,
        )
        binary = recipe.SOURCE.replace(".java", ".class")
        contents = {
            binary: (output / binary).read_bytes(),
            "META-INF/LICENSE": (origin / "LICENSE").read_bytes().replace(b"\r\n", b"\n"),
            "META-INF/NOTICE": recipe.NOTICE,
        }
        temp = work / adapter.name
        with zipfile.ZipFile(temp, "w") as jar:
            for name, data in sorted(contents.items()):
                entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                jar.writestr(entry, data)
        check(temp, ADAPTER_HASH)
        temp.rename(adapter)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("sdk", "source", "program"):
        cli.add_argument("--" + arg, type=lambda v: Path(v).resolve(strict=True), required=True)
    args = cli.parse_args()
    sdk_files(args.sdk)
    font_view(args.source, args.sdk, args.program / "invoicebatch-ofd")
