"""The ORM models must match the migrated database."""

from sqlalchemy import inspect

from app.db.models import Base


def test_models_match_migrated_tables(sessions):
    inspector = inspect(sessions.kw["bind"])
    assert set(Base.metadata.tables) <= set(inspector.get_table_names())

    for name, table in Base.metadata.tables.items():
        actual = {column["name"]: column["nullable"] for column in inspector.get_columns(name)}
        expected = {column.name: column.nullable for column in table.columns}
        assert actual == expected, name


def test_search_and_vector_indexes_exist(sessions):
    inspector = inspect(sessions.kw["bind"])
    indexes = {i["name"] for t in Base.metadata.tables for i in inspector.get_indexes(t)}

    assert {"ix_document_pages_tsv", "ix_embeddings_embedding"} <= indexes
