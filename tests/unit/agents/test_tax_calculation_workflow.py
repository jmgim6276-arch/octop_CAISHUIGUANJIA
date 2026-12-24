import hashlib
import json
import re
from pathlib import Path

import pytest
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.agents.tax_calculation import TaxCalculationInput, TaxCalculationWorkflow


def _workspace(tmp_path: Path):
    return BackendWorkspace(
        resolve_backend(
            {"type": "filesystem", "root_dir": str(tmp_path), "virtual_mode": True},
            workspace_dir=tmp_path,
        ),
        tmp_path,
        system_files_path=".kxcz",
    )


def _input(**updates):
    return TaxCalculationInput.model_validate(
        {
            "amount": "113000",
            "tax_included": True,
            "category": "goods",
            "rate": "0.13",
            "taxpayer_type": "general",
            "calculation_method": "general",
            "period_date": "2026-11-01",
            "standard_domestic_scope": True,
            **updates,
        }
    )


@pytest.mark.asyncio
async def test_missing_business_context_is_returned_together_without_writing(tmp_path):
    ws = _workspace(tmp_path)
    result = await TaxCalculationWorkflow(ws).run(TaxCalculationInput(amount="113000"))
    assert result["status"] == "needs_input"
    assert "delivery_receipt" not in result
    assert {
        "taxpayer_type",
        "calculation_method",
        "period_date",
        "tax_included",
        "category",
        "rate",
    }.issubset(result["missing_fields"])
    assert not list(tmp_path.rglob("calculation.json"))


@pytest.mark.asyncio
async def test_modified_engine_is_never_executed(tmp_path):
    ws = _workspace(tmp_path)
    await ws.awrite_text(
        "tools/wuwen/税费计算-wuwen/scripts/tax_calc.py", "raise RuntimeError('must never run')"
    )
    await ws.awrite_text("tools/wuwen/税费计算-wuwen/scripts/rates.json", "{}")
    result = await TaxCalculationWorkflow(ws).run(_input())
    assert result["status"] == "resource_mismatch"
    assert result["artifacts"] == []


@pytest.mark.asyncio
async def test_fixed_workflow_calculates_saves_and_rereads_with_one_call(tmp_path, monkeypatch):
    import octop.infra.agents.tax_calculation as module

    ws = _workspace(tmp_path)
    engine = b'import json,sys\nx=json.load(sys.stdin)\nprint(json.dumps({"ok":True,"result":{"net_sales":100000,"output_tax":13000,"rate":0.13},"basis":[{"doc_no":"fixture","article":"1"}],"warnings":[]}))\n'
    rates = json.dumps(
        {"vat": {"general_rates": {"goods": {"value": 0.13, "valid_from": "2026-01-01"}}}}
    ).encode()
    monkeypatch.setattr(
        module,
        "APPROVED_RESOURCES",
        {
            "tax_calc.py": hashlib.sha256(engine).hexdigest(),
            "rates.json": hashlib.sha256(rates).hexdigest(),
        },
    )
    await ws.aupload_bytes("tools/wuwen/税费计算-wuwen/scripts/tax_calc.py", engine)
    await ws.aupload_bytes("tools/wuwen/税费计算-wuwen/scripts/rates.json", rates)
    result = await TaxCalculationWorkflow(ws).run(_input())
    assert result["status"] == "completed"
    assert result["delivery_receipt"]["verified_files"] == 3
    assert result["legal_basis_verification"] == "local_resource_only"
    assert result["calculation"]["result"]["output_tax"] == 13000
    assert len(result["artifacts"]) == 3
    for path in result["artifacts"]:
        assert path.startswith("outputs/tax-calculation/")
        assert await ws.aread_text(path)
    saved = json.loads(await ws.aread_text(result["artifacts"][0]))
    assert saved["input"]["taxpayer_type"] == "general"
    assert saved["verified"] is True
    assert set(result["timing_ms"]) >= {"validate", "resources", "calculate", "save", "verify"}

    # A successful calculation alone cannot authorize a delivery shortcut.
    original = ws.aread_text

    async def damaged_receipt(path):
        return "wrong" if path.endswith("verification.json") else await original(path)

    monkeypatch.setattr(ws, "aread_text", damaged_receipt)
    incomplete = await TaxCalculationWorkflow(ws).run(_input())
    assert incomplete["status"] == "workflow_error"
    assert incomplete["artifacts"] == []
    assert "delivery_receipt" not in incomplete


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "updates", [{"taxpayer_type": "small_scale"}, {"standard_domestic_scope": False}]
)
async def test_nonstandard_scope_does_not_silently_calculate(tmp_path, updates):
    result = await TaxCalculationWorkflow(_workspace(tmp_path)).run(_input(**updates))
    assert result["status"] == "unsupported_scope"
    assert result["artifacts"] == []


@pytest.mark.asyncio
async def test_filesystem_policy_is_checked_before_resource_reads(tmp_path):
    from deepagents.middleware.filesystem import FilesystemPermission

    policy = [FilesystemPermission(operations=["read"], paths=["/**"], mode="deny")]
    result = await TaxCalculationWorkflow(_workspace(tmp_path), permissions=policy).run(_input())
    assert result["status"] == "permission_denied"
    assert result["artifacts"] == []


@pytest.mark.asyncio
async def test_read_only_conversation_cannot_invoke_write_workflow(tmp_path, monkeypatch):
    import octop.infra.agents.tax_calculation as module

    monkeypatch.setattr(
        module, "get_config", lambda: {"configurable": {"conversation_mode": "ask"}}
    )
    tool = module.build_tax_calculation_tool(_workspace(tmp_path))
    result = json.loads(await tool.ainvoke(_input().model_dump(mode="json")))
    assert result["status"] == "write_not_allowed"


def test_invalid_amounts_are_rejected():
    from pydantic import ValidationError

    for value in (True, "NaN", "Infinity", "-1", "1.001"):
        with pytest.raises(ValidationError):
            _input(amount=value)


def test_chinese_taxpayer_and_method_preserve_supported_scope() -> None:
    from octop.infra.agents.tax_calculation import TaxCalculationInput

    values = TaxCalculationInput(taxpayer_type="一般纳税人", calculation_method="一般计税")
    assert values.taxpayer_type == values.calculation_method == "general"
    assert values.standard_domestic_scope is None
    special = TaxCalculationInput(taxpayer_type="小规模纳税人", calculation_method="简易计税")
    assert special.taxpayer_type == "小规模纳税人"
    assert special.calculation_method == "简易计税"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "rate", "included", "amount", "label", "tax"),
    [
        ("goods", "0.13", True, "11300", "货物", "1,300.00"),
        ("services", "0.06", False, "10000", "服务", "600.00"),
    ],
)
async def test_tax_tool_delivers_one_chinese_report_and_keeps_audit_records(
    tmp_path, monkeypatch, category, rate, included, amount, label, tax
):
    import octop.infra.agents.tax_calculation as module
    from octop.infra.agents.threads.artifact import extract_artifact_paths
    from octop.infra.gateway.media.tool_media import iter_media_blocks

    ws = _workspace(tmp_path)
    rates = {"vat": {"general_rates": {category: {"value": rate}}}}
    resources = {"tax_calc.py": b"fixture", "rates.json": json.dumps(rates).encode()}
    monkeypatch.setattr(module, "get_config", lambda: {"configurable": {"locale": "en"}})
    monkeypatch.setattr(
        module,
        "APPROVED_RESOURCES",
        {k: hashlib.sha256(v).hexdigest() for k, v in resources.items()},
    )
    for name, content in resources.items():
        await ws.aupload_bytes(f"{module.RESOURCE_DIR}/{name}", content)
    engine = {
        "ok": True,
        "result": {"net_sales": 10000, "output_tax": 1300 if included else 600, "rate": rate},
        "basis": [{"doc_no": "本地测算示例", "article": "第二条"}],
        "warnings": ["请复核所属期间。", "internal warning"],
    }
    monkeypatch.setattr(module, "_calculate", lambda *_: engine)
    data = _input(category=category, rate=rate, tax_included=included, amount=amount)
    tool = module.build_tax_calculation_tool(ws)
    response = json.loads(await tool.ainvoke(data.model_dump(mode="json")))
    assert response["status"] == "completed"
    assert response["calculation"] == engine
    assert response["delivery_receipt"]["verified_files"] == 3
    assert not re.search("[A-Za-z]", response["delivery_receipt"]["summary"])
    (path,) = response["artifacts"]
    assert Path(path).name == "增值税销项税额测算报告.md"
    assert [block["path"] for block in iter_media_blocks(response)] == [path]
    assert extract_artifact_paths(tool_name=module.TOOL_NAME, result=response) == [path]
    report = await ws.aread_text(path)
    assert not re.search("[A-Za-z]", report)
    for expected in (
        label,
        "10,000.00",
        tax,
        "本地测算示例",
        "第二条",
        "请复核所属期间",
        "校验",
        "未在线核验",
    ):
        assert expected in report
    folder = (tmp_path / path).parent
    assert json.loads((folder / "calculation.json").read_bytes())["input"]["category"] == category
    receipt = json.loads((folder / "verification.json").read_bytes())
    assert receipt["verified"] and path in receipt["files"]

    original = ws.aread_text

    async def damaged(path):
        return "wrong" if path.endswith("verification.json") else await original(path)

    monkeypatch.setattr(ws, "aread_text", damaged)
    failed = json.loads(await tool.ainvoke(data.model_dump(mode="json")))
    assert failed["status"] == "workflow_error" and failed["artifacts"] == []
    assert "delivery_receipt" not in failed
