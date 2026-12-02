"""The deterministic review decision."""

from collections.abc import Iterable

from app.db.models import DocumentStatus
from app.validation.rules import Severity

WARNINGS_FOR_REVIEW = 2
ALWAYS_REVIEW = frozenset({"UNVERIFIED"})


def needs_review(issues: Iterable) -> bool:
    """Any error, two or more warnings, or any unverified value. Accepts rules or rows."""
    issues = list(issues)
    if any(issue.severity == Severity.ERROR or issue.rule in ALWAYS_REVIEW for issue in issues):
        return True
    return sum(issue.severity == Severity.WARNING for issue in issues) >= WARNINGS_FOR_REVIEW


def status_for(invoices: Iterable[Iterable], document_warnings: Iterable[str] = ()) -> str:
    """Document status from the issues of each invoice and any document-level warnings."""
    invoices = list(invoices)
    review = (
        not invoices or any(document_warnings) or any(needs_review(issues) for issues in invoices)
    )
    return DocumentStatus.NEEDS_REVIEW if review else DocumentStatus.DONE
