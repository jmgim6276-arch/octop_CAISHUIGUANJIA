"""Failure isolation, exact offsets, and the on-disk tracked-change contract."""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from octop.infra.contracts import Revision, index_docx, revise_docx
from octop.infra.contracts import revisions as writer


def _source(*paragraphs: str) -> bytes:
    doc = Document()
    for text in paragraphs:
        p = doc.add_paragraph()
        if text.startswith("<"):
            p._p.extend(parse_xml(f"<w:p {nsdecls('w')}>{text}</w:p>"))
        else:
            p.add_run(text)
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def test_version_path_quote_and_context_must_all_match() -> None:
    data = _source("甲方付款", "甲方付款")
    idx = index_docx(data)
    a = idx.anchor(0, 2)
    attempts = [
        replace(a, version=index_docx(_source("甲方付款", "另行约定")).version),
        replace(a, path=idx.paragraphs[1].path),
        replace(a, quote="乙方"),
        replace(a, before="另"),
        replace(a, after="行"),
        replace(a, start=-1),
    ]
    result = revise_docx(data, [Revision(edited, "买方") for edited in attempts])
    assert result.docx is None
    assert [o.reason for o in result.outcomes] == ["stale_version"] + ["anchor_mismatch"] * 5


def test_multiple_edits_in_one_run_keep_original_offsets_and_whitespace() -> None:
    data = _source(" 甲方付款，甲方付款。")
    idx = index_docx(data)
    second = idx.text.rindex("甲方")
    result = revise_docx(
        data,
        [
            Revision(idx.anchor(second, second + 2), "指定买方"),
            Revision(idx.anchor(1, 3), " 采购人 "),
            Revision(idx.anchor(3, 5), "结算"),
            Revision(idx.anchor(10, 11), ""),
        ],
    )
    assert all(o.applied for o in result.outcomes)
    assert result.docx is not None
    assert index_docx(result.docx).text == "  采购人 结算，指定买方付款"
    with ZipFile(BytesIO(data)) as before, ZipFile(BytesIO(result.docx)) as after:
        assert before.namelist() == after.namelist()
        for part in before.namelist():
            if part != "word/document.xml":
                assert before.read(part) == after.read(part)


def test_nested_conflicts_hold_all_affected_edits_only() -> None:
    data = _source("abcdefghij")
    idx = index_docx(data)
    edits = [Revision(idx.anchor(i, j), "X") for i, j in [(5, 6), (0, 7), (1, 2), (8, 9)]]
    result = revise_docx(data, edits)
    assert [o.reason for o in result.outcomes] == ["overlap"] * 3 + [None]
    assert result.docx and index_docx(result.docx).text == "abcdefghXj"


def test_field_spanning_paragraphs_and_hidden_boundaries() -> None:
    data = _source(
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
        "<w:r><w:t>日期</w:t></w:r>",
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
        '<w:fldSimple w:instr="PAGE"><w:r><w:t>页码</w:t></w:r></w:fldSimple>',
        '<w:r><w:t>买</w:t></w:r><w:del w:id="2" w:author="Reviewer">'
        "<w:r><w:delText>卖</w:delText></w:r></w:del><w:r><w:t>方</w:t></w:r>",
        "正常",
    )
    idx = index_docx(data)
    edits = [Revision(idx.anchor(p.start, p.start + 2), "修改") for p in idx.paragraphs if p.text]
    result = revise_docx(data, edits)
    assert [o.reason for o in result.outcomes] == ["field", "field", "unsupported_structure", None]
    assert result.docx and index_docx(result.docx).text == "\n日期\n\n页码\n买方\n修改"


def test_empty_and_invalid_requests_cannot_create_a_successful_copy() -> None:
    data = _source("合同")
    idx = index_docx(data)
    with pytest.raises(ValueError, match="invalid_range"):
        idx.anchor(2, 2)
    assert revise_docx(data, []).docx is None
    result = revise_docx(
        data,
        [
            Revision(idx.anchor(0, 1), "\x00"),
            Revision(idx.anchor(1, 2), "同"),
            Revision(idx.anchor(1, 2), "a\nb"),
        ],
    )
    assert result.docx is None
    assert [o.reason for o in result.outcomes] == [
        "invalid_replacement",
        "unchanged",
        "invalid_replacement",
    ]


def test_lost_del_marker_fails_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _source("买方")
    save = writer._save

    def lose_mark(original, root):
        deletion = next(root.iter(writer.W + "del"))
        deletion.getparent().remove(deletion)
        return save(original, root)

    monkeypatch.setattr(writer, "_save", lose_mark)
    result = revise_docx(data, [Revision(index_docx(data).anchor(0, 2), "卖方")])
    assert result.docx is None
    assert result.outcomes[0].reason == "verification_failed"


def test_hidden_run_does_not_shadow_visible_phrase() -> None:
    data = _source(
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t>同文</w:t></w:r>"
        '<w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>同文</w:t></w:r>'
    )
    idx = index_docx(data)
    assert idx.text == "同文"
    result = revise_docx(data, [Revision(idx.anchor(0, 2), "新文")])
    assert result.docx and index_docx(result.docx).text == "新文"
    assert Document(BytesIO(result.docx)).paragraphs[0].runs[0].text == "同文"


@pytest.mark.parametrize(("scope", "suffix"), [("tr", ""), ("tc", "cell")])
def test_table_revision_properties_are_not_plain_text(scope: str, suffix: str) -> None:
    doc = Document()
    table = doc.add_table(rows=3, cols=1)
    for i in range(3):
        table.cell(i, 0).text = "原文"
    for row, op in enumerate(("del", "ins")):
        props = (
            table.rows[row]._tr.get_or_add_trPr()
            if scope == "tr"
            else table.cell(row, 0)._tc.get_or_add_tcPr()
        )
        tag = suffix + op.title() if suffix else op
        props.append(parse_xml(f'<w:{tag} {nsdecls("w")} w:id="{row + 1}" w:author="test"/>'))
    stream = BytesIO()
    doc.save(stream)
    data = stream.getvalue()
    idx = index_docx(data)
    assert idx.text == "原文\n原文"
    result = revise_docx(
        data, [Revision(idx.anchor(p.start, p.start + 2), "新文") for p in idx.paragraphs]
    )
    assert [o.reason for o in result.outcomes] == ["existing_revision", None]
    assert result.docx and index_docx(result.docx).text == "原文\n新文"


def test_variable_length_preserves_styled_suffix_or_declines_ambiguous_edit() -> None:
    data = _source(
        "<w:r><w:rPr><w:b/></w:rPr><w:t>10</w:t></w:r>"
        "<w:r><w:rPr><w:i/></w:rPr><w:t>USD</w:t></w:r>"
    )
    a = index_docx(data).anchor(0, 5)
    result = revise_docx(data, [Revision(a, "200USD")])
    assert result.docx is not None
    root = Document(BytesIO(result.docx)).element
    W = writer.W
    new = next(root.iter(W + "ins"))
    assert new[0].find(W + "t").text == "200"
    assert new[0].find(f"{W}rPr/{W}b") is not None
    assert new[1].find(W + "t").text == "USD"
    assert new[1].find(f"{W}rPr/{W}i") is not None
    uncertain = revise_docx(data, [Revision(a, "300EUR")])
    assert uncertain.docx is None and uncertain.outcomes[0].reason == "ambiguous_format"
