"""Check column alignment without silently guessing which number was lost."""

import pytest

from octop.infra.agents.threads.answer_tables import check_answer_tables

QUESTION = (
    "报销表有100行，合计50000元。其中两个单据编号各出现两次，同号的两行金额相同，"
    "第一组每行750元，第二组每行1250元，其余编号均只出现一次。按每组暂保留一行，"
    "算可能重复的行数、金额和暂去重后合计。"
)
BROKEN = (
    "| 组别 | 单据编号出现次数 | 每行金额 | 组内行数 | 暂保留行数 | 暂去除行数 | 暂去除金额 |\n"
    "|------|:---:|:---:|:---:|:---:|:---:|:---:|\n"
    "| 第一组 | 2次 | 750元 | 2 | 1 | 1 | 750元 |\n"
    "| 第二组 | 2次 | 1250元 | 2 | 1 | 1250元 |\n"
    "| **合计** | — | — | 4 | 2 | **2** | **2000元** |"
)


def test_replace_bad_table_only_and_keep_evidence():
    before = "疑似重复金额2000元，暂去重后合计48000元。\n\n**一、可能重复的行数与金额**\n\n"
    after = "\n\n核对原始票据原件、业务审批与付款记录。不直接认定违规。"
    result = check_answer_tables(QUESTION, before + BROKEN + after)
    assert result.startswith(before) and result.endswith(after)
    assert "|" not in result and "多出的2行，金额2000元" in result
    assert "98行、48000元" in result
    assert check_answer_tables(QUESTION, result) == result


def test_different_amounts_and_extra_separator_cell():
    question = (
        "报销12行，共160元。2个凭证编号均出现4次，第1组每行15.25元，"
        "第2组每行20元，其他编号只出现1次。每组留2行，算去重后金额。"
    )
    table = "|分组|保留|金额|\r\n|---|---|---|---|\r\n|第一组|2|15.25元|\r\n"
    result = check_answer_tables(question, table)
    assert "多出的4行，金额70.5元" in result and "8行、89.5元" in result
    assert result.endswith("\r\n")


@pytest.mark.parametrize(
    "text",
    [
        BROKEN.replace("1 | 1250元 |", "1 | 1 | 1250元 |"),
        BROKEN.replace("组别", "证据"),
        BROKEN.replace("暂保留行数", "核查证据"),
        BROKEN.replace("第二组", "第二组（见银行流水）"),
        BROKEN.replace("第一组", "第一组\\|原件"),
        "```markdown\n" + BROKEN + "\n```",
        "~~~\n" + BROKEN + "\n~~~",
        "\n".join("> " + line for line in BROKEN.splitlines()),
        "核对原始发票与银行流水。",
    ],
)
def test_preserve_other_content(text: str):
    assert check_answer_tables(QUESTION, text) == text


@pytest.mark.parametrize("question", ["分析报表", QUESTION + "原样引用。", QUESTION + BROKEN])
def test_require_unambiguous_user_scope(question: str):
    assert check_answer_tables(question, BROKEN) == BROKEN
