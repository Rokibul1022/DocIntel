"""docs/database-schema.md must mention every table and column of the models."""

import re
from pathlib import Path

import pytest

from app.db.models import Base

DOCUMENT = Path(__file__).resolve().parents[2] / "docs" / "database-schema.md"


def test_schema_document_is_complete():
    if not DOCUMENT.is_file():
        pytest.skip("docs/ is not part of the container image")
    sections = dict(
        re.findall(r"^### (\w+)\n(.*?)(?=^### |\Z)", DOCUMENT.read_text("utf-8"), re.M | re.S)
    )

    assert set(sections) == set(Base.metadata.tables)
    for name, table in Base.metadata.tables.items():
        listed = set(re.findall(r"^\| `(\w+)` \|", sections[name], re.M))
        assert listed == {column.name for column in table.columns}, name
