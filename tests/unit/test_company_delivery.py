"""Delivery recalculation must retain the original on unsafe or failed conversion."""

from __future__ import annotations

import runpy
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def recalculate():
    script = (
        Path(__file__).resolve().parents[2]
        / "company-content/experts/shared/tools/recalculate_workbook.py"
    )
    return runpy.run_path(str(script), run_name="delivery_test")["recalculate"]


def test_recalculation_rejects_file_outside_workspace(tmp_path: Path, recalculate) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with pytest.raises(ValueError, match="inside the current workspace"):
        recalculate("../outside.xlsx", workspace=workspace)


def test_missing_engine_retains_workbook(tmp_path: Path, monkeypatch, recalculate) -> None:
    workbook = tmp_path / "report.xlsx"
    workbook.write_bytes(b"original workbook")
    monkeypatch.delenv("KXCZ_SOFFICE", raising=False)
    monkeypatch.setattr(recalculate.__globals__["shutil"], "which", lambda _: None)
    with pytest.raises(RuntimeError, match="No local recalculation engine"):
        recalculate("report.xlsx", workspace=tmp_path)
    assert workbook.read_bytes() == b"original workbook"


def test_formula_loss_retains_original(tmp_path: Path, monkeypatch, recalculate) -> None:
    original = tmp_path / "report.xlsx"
    with ZipFile(original, "w") as archive:
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData><row><c><f>A1+A2</f></c></row></sheetData></worksheet>",
        )
    original_bytes = original.read_bytes()
    engine = tmp_path / "test-engine"
    engine.write_bytes(b"test")
    monkeypatch.setenv("KXCZ_SOFFICE", str(engine))

    def lose_formula(command, **kwargs):
        output = Path(command[command.index("--outdir") + 1]) / original.name
        with ZipFile(output, "w") as archive:
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                "<sheetData/></worksheet>",
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(recalculate.__globals__["subprocess"], "run", lose_formula)
    with pytest.raises(ValueError, match="Formula count changed"):
        recalculate("report.xlsx", workspace=tmp_path)
    assert original.read_bytes() == original_bytes
    assert not list((tmp_path / ".kxcz/delivery-tmp").iterdir())


def test_native_recalculation_retains_formulas_and_populates_cache(
    tmp_path: Path, monkeypatch, recalculate
) -> None:
    engine = Path(__file__).resolve().parents[2] / ".tools/libreoffice-26.8.2/program/soffice.exe"
    if not engine.is_file():
        pytest.skip("optional local LibreOffice renderer is unavailable")
    workspace = tmp_path / ("nested-" + "a" * 35) / ("nested-" + "b" * 35)
    workspace.mkdir(parents=True)
    target = workspace / "test.xlsx"
    with ZipFile(target, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1"><c r="A1"><v>10</v></c></row>'
            '<row r="2"><c r="A2"><v>20</v></c></row>'
            '<row r="3"><c r="A3"><f>SUM(A1:A2)</f><v>0</v></c></row>'
            "</sheetData></worksheet>",
        )
    original = target.read_bytes()
    monkeypatch.setenv("KXCZ_SOFFICE", str(engine))
    result = recalculate("test.xlsx", workspace=workspace)
    assert result["recalculated"] is True
    assert result["formulas_retained"] == 1
    with ZipFile(target) as archive:
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    cell = sheet.find('.//s:c[@r="A3"]', ns)
    assert cell is not None
    assert cell.find("s:f", ns) is not None
    assert float(cell.findtext("s:v", namespaces=ns)) == 30
    assert next((workspace / ".kxcz/delivery-backups").glob("*.xlsx")).read_bytes() == original


@pytest.mark.parametrize(
    "result_xml",
    ['<c r="B1" t="e"><f>UNKNOWN()</f><v>#NAME?</v></c>', '<c r="B1"><f>A1+1</f><v/></c>'],
)
def test_invalid_formula_results_retain_original(tmp_path, monkeypatch, recalculate, result_xml):
    target = tmp_path / "report.xlsx"
    with ZipFile(target, "w") as archive:
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="B1"><f>A1+1</f></c></row></sheetData></worksheet>',
        )
    original = target.read_bytes()
    engine = tmp_path / "engine"
    engine.touch()
    monkeypatch.setenv("KXCZ_SOFFICE", str(engine))

    def bad_result(command, **kwargs):
        output = Path(command[command.index("--outdir") + 1]) / target.name
        with ZipFile(output, "w") as archive:
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row>'
                + result_xml
                + "</row></sheetData></worksheet>",
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(recalculate.__globals__["subprocess"], "run", bad_result)
    with pytest.raises(ValueError, match="result validation failed"):
        recalculate("report.xlsx", workspace=tmp_path)
    assert target.read_bytes() == original
