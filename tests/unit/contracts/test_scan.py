"""The local contract scan must preserve positions, including repeated clauses."""

from io import BytesIO

import pytest
from docx import Document

from octop.infra.contracts import DocumentIndex, Revision, index_docx, revise_docx
from octop.infra.contracts.scan import sample_docx, scan


def _index(text: str) -> DocumentIndex:
    doc = Document()
    doc.add_paragraph(text)
    stream = BytesIO()
    doc.save(stream)
    return index_docx(stream.getvalue())


def test_sample_findings_are_stable_and_a_single_repeated_clause_can_be_revised() -> None:
    data = sample_docx()
    index = index_docx(data)
    all_items = scan(index, "all", "中立")
    general = scan(index, "general", "中立")
    tax = scan(index, "tax", "中立")
    assert general and tax
    assert [f for f in all_items if f["source"] == "general"] == general
    assert [f for f in all_items if f["source"] == "tax"] == tax
    assert len({f["id"] for f in all_items}) == len(all_items)
    assert {f["level"] for f in all_items} == {"A", "B", "C"}
    assert any("w:tc" in index.paragraphs[f["paragraph"]].path for f in general)
    assert any("第三方" in f["quote"] and not f["suggestion"] for f in tax)

    repeated = [f for f in tax if f["quote"] == "全部税费由乙方承担"]
    assert [f["paragraph"] for f in repeated] == [5, 7]
    first, second = repeated
    assert first["id"] != second["id"]
    p = index.paragraphs[7]
    edit = Revision(
        index.anchor(p.start + second["start"], p.start + second["end"]), second["suggestion"]
    )
    result = revise_docx(data, [edit])
    assert result.docx is not None and result.outcomes[0].applied
    saved = index_docx(result.docx)
    assert saved.paragraphs[5].text == "全部税费由乙方承担。"
    assert saved.paragraphs[7].text == second["suggestion"] + "。"


def test_optional_tax_cues_preserve_repetitions_and_never_displace_local_edits() -> None:
    index = _index("📎测试交付。全部税费由乙方承担。测试交付。样例文字")
    extra = {"H15-1 模拟触发": ["测试交付", "全部税费由.*承担"], "WEAK-样例": ["样例文字"]}
    assert not scan(index, "general", "甲方", tax_rules=extra)
    assert len(scan(index, "tax", "甲方")) == 1
    hits = scan(index, "all", "甲方", tax_rules=extra)
    assert [hit["level"] for hit in hits] == ["A", "B", "A", "B"]
    assert hits[0]["id"] != hits[2]["id"]
    assert hits[1]["suggestion"] and not hits[0]["suggestion"]
    assert all(index.text[h["start"] : h["end"]] == h["quote"] for h in hits)


def test_every_sample_suggestion_can_be_written_without_conflicts() -> None:
    data = sample_docx()
    index = index_docx(data)
    edits = []
    for item in scan(index, "all", "乙方"):
        paragraph = index.paragraphs[item["paragraph"]]
        start, end = item["start"], item["end"]
        assert paragraph.text[start:end] == item["quote"]
        if item["suggestion"]:
            edits.append(
                Revision(
                    index.anchor(paragraph.start + start, paragraph.start + end), item["suggestion"]
                )
            )
    assert len(edits) >= 2
    result = revise_docx(data, edits)
    assert result.docx is not None
    assert all(o.applied for o in result.outcomes)


def test_stance_changes_priorities_without_moving_source_positions() -> None:
    idx = _index("甲方可随时解除本合同。全部税费由乙方承担。")
    buyer = scan(idx, "all", "甲方")
    seller = scan(idx, "all", "乙方")
    assert [f["level"] for f in buyer] == ["B", "B"]
    assert [f["level"] for f in seller] == ["A", "A"]
    assert [f["id"] for f in buyer] == [f["id"] for f in seller]
    assert "乙方" in seller[1]["reason"]


def test_identical_hits_in_one_long_paragraph_keep_unicode_offsets() -> None:
    idx = _index("📋" + "合同" * 6500 + "尽快付款，尽快付款。")
    items = scan(idx, "all", "中立")
    assert [item["start"] for item in items] == [13001, 13006]
    for item in items:
        assert idx.text[item["start"] : item["end"]] == "尽快付款"


def test_avoid_third_party_false_positives_and_overlapping_invoice_edits() -> None:
    idx = _index(
        "不得向第三方支付。禁止由第三方开具发票。甲方不得向第三方披露信息。乙方已开具增值税专用发票。"
    )
    assert scan(idx, "all", "中立") == []
    items = scan(_index("由第三方开具发票。"), "tax", "中立")
    assert [f["quote"] for f in items] == ["由第三方开具发票"]
    assert items[0]["suggestion"] == ""


def test_oversize_scan_must_not_silently_drop_findings() -> None:
    with pytest.raises(ValueError, match="too_many_findings"):
        scan(_index("甲方应及时答复。" * 501), "all", "中立")
