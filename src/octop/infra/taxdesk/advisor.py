"""Shared native calculations, previews and private customer report snapshots."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, BinaryIO, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from octop.infra.customers.service import CustomerArchive

from . import runtime

MAX_FILE = 30 * 1024 * 1024
REPORT_KIND = "tax_advisor"
Module = Literal["financial", "invoice"]
Values = Annotated[dict[str, float], Field(max_length=200)]


class Shareholder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    type: int
    share: float
    generalPartner: bool = False
    slotIndex: int = -1


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    scenarioId: str = Field(min_length=1, max_length=100)
    values: Values
    unit: Literal["元", "万元"]
    records: list[Values] = Field(default_factory=list, max_length=200)
    recordNames: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list, max_length=200
    )
    shareholders: list[Shareholder] = Field(default_factory=list, max_length=10)
    confirmed: StrictBool

    def run(self) -> dict[str, Any]:
        if not self.confirmed:
            raise ValueError("confirmation_required")
        if self.recordNames and len(self.recordNames) != len(self.records):
            raise ValueError("record_names_mismatch")
        response = runtime.invoke(
            "calculator", {"op": "calculate", **self.model_dump(exclude={"confirmed"})}
        )
        lines = [
            f"{row['label']} {row['value']:,.2f}{'%' if row['percent'] else ' 元'}"
            for row in response["rows"]
        ]
        title = response["title"]
        summary = "\n".join([title, *lines]) if not self.recordNames else title
        text = response.get("reportText") or response.get("detailText")
        if not text:
            text = "\n".join(
                [title, *lines, response["conclusion"], *response["notes"], response["basis"]]
            )
        if not lines and not self.recordNames:
            summary = f"{title}\n{response.get('detailText') or text}"[:2500]
        return {
            **response,
            "kind": "smart-tax",
            "reportText": text,
            "summary": summary,
            "period": "",
        }


def _finance(data: dict[str, Any]) -> tuple[str, str]:
    facts = [f"税务风险得分 {data['taxScore']} / 100"]
    for item in data["metrics"]:
        value = item["value"]
        display = f"{value * 100:.2f}%" if item["percent"] else f"{value:,.2f} {data['unit']}"
        facts.append(f"{item['label']} {display}")
    details = [data["context"], *facts, data["financialConclusion"], data["taxConclusion"]]
    for title, key in (
        ("财务优势", "financialAdvantages"),
        ("财务风险", "financialRisks"),
        ("应对建议", "financialActions"),
        ("税务优势", "taxAdvantages"),
        ("税务风险", "taxRisks"),
    ):
        if data[key]:
            details.extend(["", title, *data[key]])
    return "\n".join(details), "\n".join(facts)


def _invoice(data: dict[str, Any]) -> tuple[str, str]:
    facts: list[str] = []
    details: list[str] = []
    for label, key in (("进项", "purchase"), ("销项", "sales")):
        item = data[key]
        if not item["lines"]:
            continue
        facts.extend(
            [
                f"{label} {item['count']} 张 · {item['lines']} 行",
                f"金额 {item['amount']:,.2f} 元　税额 {item['tax']:,.2f} 元　价税合计 {item['total']:,.2f} 元",
                f"负数行 {item['negative']}　作废行 {item['void']}　风险行 {item['risk']}　异常行 {item['exceptions']}",
            ]
        )
        for dimension, group in (("交易对手", "counterparties"), ("商品", "products")):
            pairs = sorted(item[group].items(), key=lambda p: -abs(p[1]))
            if pairs:
                details.extend(["", f"{label} · {dimension}（按金额绝对值列前 20 项）"])
                details.extend(f"{name}　{value:,.2f} 元" for name, value in pairs[:20])
    return "\n".join(
        [*facts, *details, "", *data["findings"], *data["recommendations"]]
    ), "\n".join(facts)


def _write(directory: Path, slot: str, file: tuple[str, BinaryIO] | None, module: Module) -> str:
    if file is None:
        return ""
    name, stream = file
    extension = Path(name).suffix.lower()
    if extension not in {".xls", ".xlsx"} and not (module == "financial" and extension == ".pdf"):
        raise ValueError("unsupported_file")
    path = directory / (slot + extension)
    with path.open("xb") as output:
        while chunk := stream.read(1024 * 1024):
            if output.tell() + len(chunk) > MAX_FILE:
                raise ValueError("file_too_large")
            output.write(chunk)
        if not output.tell():
            raise ValueError("empty_file")
    return str(path)


class Analysis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    module: Module
    industry: str = Field(max_length=64)
    taxpayerType: str = Field(default="", max_length=64)
    enterpriseSize: str = Field(default="", max_length=64)
    region: str = Field(default="", max_length=64)
    confirmed: StrictBool

    def run(
        self, first: tuple[str, BinaryIO] | None, second: tuple[str, BinaryIO] | None
    ) -> dict[str, Any]:
        if not self.confirmed:
            raise ValueError("confirmation_required")
        if not first and (not second or self.module == "financial"):
            raise ValueError("missing_file")
        params = self.model_dump(exclude={"confirmed", "module"})
        with TemporaryDirectory(prefix="kxcz-analysis-") as folder:
            files = {
                "first": _write(Path(folder), "first", first, self.module),
                "second": _write(Path(folder), "second", second, self.module),
            }
            try:
                data = runtime.invoke("analysis", {"op": self.module, **params, **files})
            except ValueError as exc:
                # The native parser may prefix a diagnostic with the absolute staging path.
                detail = str(exc).replace(folder, "").replace(Path(folder).as_posix(), "")
                raise ValueError(detail.lstrip("/\\")) from exc
        financial = self.module == "financial"
        title = "财税体检" if financial else "发票分析"
        body, summary = _finance(data) if financial else _invoice(data)
        company = data["company"]
        period = data.get("period", "")
        return {
            "ok": True,
            "title": title,
            "kind": self.module,
            "version": runtime.VERSION,
            "company": company,
            "period": period,
            "reportText": "\n".join([title, company, period, body]).strip(),
            "summary": f"{title}\n{summary}",
        }


def _normalized(name: str) -> str:
    return "".join(unicodedata.normalize("NFKC", name).split()).casefold()


def check_customer(customer: dict[str, Any], company: str) -> None:
    names = [customer["name"], *(customer.get("aliases") or [])]
    if _normalized(company) in {"", "企业名称未识别", "未知企业"} or _normalized(company) not in {
        _normalized(n) for n in names if n
    }:
        raise ValueError("customer_mismatch")


def save_report(
    archive: CustomerArchive, uid: int, cid: str, result: dict[str, Any]
) -> dict[str, Any]:
    customer = archive.require("customers", uid, cid)
    if result["kind"] != "smart-tax":
        check_customer(customer, result["company"])
    report = {key: result[key] for key in ("title", "kind", "summary", "period", "reportText")}
    saved = archive.repo.save_private_report(
        uid,
        cid,
        {
            "kind": REPORT_KIND,
            "filename": result["title"],
            "text": "",
            "status": "ready",
            "manual_assignment": True,
            "excluded": True,
            "local_only": True,
            "advisor": {**report, "version": runtime.VERSION},
        },
    )
    return {**result, "report_id": saved["id"]}


def advisor_reports(archive: CustomerArchive, uid: int, cid: str) -> list[dict[str, Any]]:
    if cid:
        archive.require("customers", uid, cid)
    names = {row["id"]: row["name"] for row in archive.repo.list_records("customers", uid)}
    links = {
        link["archive_item_id"]: link["customer_id"]
        for link in archive.repo.list_records("links", uid)
        if link["customer_id"] in names and (not cid or link["customer_id"] == cid)
    }
    return [
        {
            **row["advisor"],
            "id": row["id"],
            "created_at": row["created_at"],
            "customer_id": links[row["id"]],
            "name": names[links[row["id"]]],
        }
        for row in archive.repo.list_records("items", uid)
        if row["id"] in links and row.get("kind") == REPORT_KIND and row.get("local_only")
    ]
