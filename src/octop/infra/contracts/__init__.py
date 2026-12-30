"""Contract document indexing and tracked revisions."""

from .index import Anchor, DocumentIndex, Paragraph, index_docx
from .revisions import Outcome, Revision, RevisionResult, revise_docx

__all__ = [
    "Anchor",
    "DocumentIndex",
    "Outcome",
    "Paragraph",
    "Revision",
    "RevisionResult",
    "index_docx",
    "revise_docx",
]
