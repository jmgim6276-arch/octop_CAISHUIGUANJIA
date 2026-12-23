"""Read the user's question without treating attached evidence as instructions."""

from __future__ import annotations

import re

from langchain_core.messages import HumanMessage

# build_content_from_message appends path hints and extracted documents as
# separate paragraphs. Only interpret these headers on an actual attachment turn.
_ATTACHMENT = re.compile(
    r"(?:\A|\r?\n\r?\n)(?:\[附件\] |\[Attachment\] |\[附件正文：|\[Attachment text: )"
)


def user_request_text(human: HumanMessage) -> str:
    """Return the question for routing only, leaving the model's full message intact."""
    if human.additional_kwargs.get("lc_source") == "summarization":
        return ""
    text = human.text
    if human.additional_kwargs.get("octop_inbound_attachments"):
        return _ATTACHMENT.split(text, maxsplit=1)[0]
    return text
