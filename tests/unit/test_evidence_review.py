"""Review a citation against a single retrieved version, without fetching data."""

import pytest

from octop.infra.evidence.review import review_citation

DOCUMENT = {
    "source": "企享云",
    "title": "关于资料留存的测试公告",
    "document_number": "测试公告〔2013〕19号",
    "valid_from": "2013-07-09",
    "valid_until": "2099-12-31",
    "effective": "现行有效",
    "content": (
        "第一条　申请人应按第三条规定办理。\n"
        "第二条　附相关证明材料。\n"
        "第三条　申请人应当留存\n纸质原件。\n"
        "第四条　可以电子方式报送。\n"
        "附件：留存资料清单。"
    ),
}
PARTIAL = {
    **DOCUMENT,
    "effective": "部分失效",
    "summary": (
        "根据2025.03.24 国家税务总局令第59号《国家税务总局关于公布废止和修改的"
        "部分税务部门规章及规范性文件目录的决定》，本文第三条及附件自2025年3月24日起废止。"
    ),
}


def review(evidence=DOCUMENT, **changes):
    params = {
        "reference": DOCUMENT["document_number"],
        "article": "第三条",
        "quote": "申请人应当留存纸质原件。",
        "as_of": "2026-05-01",
    }
    return review_citation(evidence=evidence, **(params | changes))


@pytest.mark.parametrize("reference", ["《关于资料留存的测试公告》", "测试公告 [2013] 19号"])
def test_accepts_complete_identity_and_quote_in_the_right_article(reference):
    result = review(reference=reference)
    assert result["status"] == "已核对"
    assert result["text_status"] == "匹配"


def test_numbered_announcement_with_explicit_partial_repeal():
    body = "一、列示范围。\n二、提供说明。\n三、申请人应当留存纸质原件。\n四、其他事项。"
    expired = review(evidence={**PARTIAL, "content": body})
    assert expired["status"] == "已失效" and "2025-03-24" in expired["reason"]
    assert review(evidence={**DOCUMENT, "content": body})["status"] == "待复核"
    assert review(evidence={**PARTIAL, "content": body}, as_of="2025-03-23")["status"] == "待复核"
    assert review(evidence={**PARTIAL, "content": body}, quote="其他事项。")["status"] == "不匹配"
    assert review(evidence={**PARTIAL, "content": "第一条 范围：\n" + body})["status"] == "未找到"
    assert review(evidence={**PARTIAL, "content": body + body})["status"] == "未找到"


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"reference": "资料留存"}, "不匹配"),
        ({"reference": "测试公告〔2013〕9号"}, "不匹配"),
        ({"article": "第十三条"}, "未找到"),
        ({"article": "第三条第一款"}, "待复核"),
        ({"article": "第一条"}, "不匹配"),
        ({"quote": "可以电子方式报送。"}, "不匹配"),
        ({"article": "第四条", "quote": "留存资料清单。"}, "不匹配"),
        ({"quote": "申请人无需留存纸质原件。"}, "不匹配"),
        ({"quote": "应"}, "待复核"),
        ({"quote": ""}, "待复核"),
        ({"article": ""}, "待复核"),
        ({"reference": ""}, "待复核"),
    ],
)
def test_refuses_fuzzy_identity_cross_article_and_incomplete_claims(changes, status):
    assert review(**changes)["status"] == status


def test_no_matching_a_cross_reference_or_a_different_version():
    assert (
        review({**DOCUMENT, "document_number": "无文号"}, reference="无文号")["status"] != "已核对"
    )
    assert (
        review({**DOCUMENT, "content": "第一条　参照第三条 申请人应当留存纸质原件。"})["status"]
        == "未找到"
    )
    assert review({**DOCUMENT, "content": DOCUMENT["content"] * 2})["status"] == "待复核"
    assert (
        review({**DOCUMENT, "content": "第三条之一 申请人应当留存纸质原件。"})["status"] != "已核对"
    )


def test_knowledge_source_can_verify_text_but_cannot_prove_validity():
    source = {"source": "审小匠", "title": DOCUMENT["title"], "content": DOCUMENT["content"]}
    result = review(source, reference=source["title"])
    assert result["status"] == "待复核"
    assert result["text_status"] == "匹配"
    assert review(source, reference=source["title"], quote="不应当留存。")["status"] == "不匹配"
    assert (
        review(
            {**source, "content": "", "summary": DOCUMENT["content"]}, reference=source["title"]
        )["text_status"]
        != "匹配"
    )


@pytest.mark.parametrize(
    ("when", "status"),
    [
        ("2013-07-08", "未生效"),
        ("2013-07-09", "已核对"),
        ("2099-12-31", "已核对"),
        ("2100-01-01", "已失效"),
        ("", "待复核"),
        ("2025-02-29", "待复核"),
        ("20260501", "待复核"),
    ],
)
def test_verifies_the_business_date_not_the_computer_clock(when, status):
    assert review(as_of=when)["status"] == status


@pytest.mark.parametrize(
    "unknown",
    [
        {"valid_from": "未知"},
        {"valid_until": ""},
        {"valid_from": "2026-05-01", "valid_until": "2012-12-31"},
        {"effective": "未核实"},
        {"effective": "部分有效"},
        {"effective": ""},
        {"source": ""},
    ],
)
def test_never_infers_validity_from_the_date_range_alone(unknown):
    assert review({**DOCUMENT, **unknown})["status"] != "已核对"


def test_partial_repeal_has_priority_over_far_future_expiry_and_does_not_spread():
    for when in ("2025-03-24", "2026-12-24"):
        result = review(PARTIAL, as_of=when)
        assert result["status"] == "已失效"
        assert result["text_status"] == "匹配"
        assert "2025-03-24" in result["reason"]
    historical = review(PARTIAL, as_of="2025-03-23")
    assert historical["status"] == "待复核"
    assert "当期" in historical["reason"]
    other = review(PARTIAL, article="第二条", quote="附相关证明材料。")
    assert other["status"] == "部分失效"
    assert other["text_status"] == "匹配"


def test_no_whole_article_repeal_from_part_of_an_article_or_unrelated_text():
    for summary in (
        "本文第三条第二项自2025年3月24日起废止。",
        "《另一份公告》第三条自2025年3月24日起废止。",
        "本文第十三条及附件自2025年3月24日起废止。",
        "本文第三条自2025年2月30日起废止。",
    ):
        assert review({**PARTIAL, "summary": summary})["status"] == "部分失效"
    assert review({**PARTIAL, "effective": "现行有效"})["status"] != "已核对"


def test_ambiguous_negative_notes_and_superseded_versions_are_not_positive_evidence():
    assert review({**DOCUMENT, "summary": "部分条文已废止，详见后续公告。"})["status"] != "已核对"
    expired = {**DOCUMENT, "effective": "全文废止", "valid_until": "2024-12-31"}
    assert review(expired)["status"] == "已失效"
    assert review(expired, as_of="2024-01-01")["status"] == "待复核"


@pytest.mark.parametrize(
    "incomplete",
    [
        {"summary": "本公告第三条自…（已截断）"},
        {"content": DOCUMENT["content"] + "…（已截断）"},
        {"truncated": "true"},
    ],
)
def test_incomplete_record_keeps_only_literal_match(incomplete):
    result = review({**DOCUMENT, **incomplete})
    assert result["status"] == "待复核"
    assert result["text_status"] == "匹配"
    assert "不完整" in result["reason"]


def test_markdown_headings_in_knowledge_excerpt_do_not_merge_articles():
    source = {
        "source": "审小匠",
        "title": DOCUMENT["title"],
        "content": "## 第三条\n申请人应当留存纸质原件。\n**第四条** 可以电子方式报送。",
    }
    result = review(source, reference=source["title"])
    assert result["text_status"] == "匹配"
    assert result["status"] == "待复核"
    wrong = review(source, reference=source["title"], quote="可以电子方式报送。")
    assert wrong["text_status"] == "不匹配"


@pytest.mark.parametrize(
    ("content", "quote"),
    [
        ("第三条 甲 第四条 乙", "乙"),
        ("第三条 甲\n附件：另行规定\n第四条 乙", "乙"),
        ("附件：另行规定\n第三条 乙", "乙"),
        ("第三条 [已废止] 留存原件。", "留存原件。"),
        ("第三条 不得抵扣。", "抵扣。"),
        ("第三条 比例为15%。", "5%"),
        ("第三条 金额为15000元。", "金额为15"),
        ("第三条 比例为-5%。", "5%"),
        ("第三条 比例为1 5%。", "15%"),
    ],
)
def test_ambiguous_or_misleading_excerpt_is_not_verified(content, quote):
    assert review({**DOCUMENT, "content": content}, quote=quote)["status"] != "已核对"
