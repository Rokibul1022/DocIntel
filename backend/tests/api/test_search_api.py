import pytest

from app.search.embeddings import get_embedder
from tests.fixtures.make_fixtures import invoice_lines


@pytest.fixture
def corpus(add_file, add_document, process, invoice_pdf):
    documents = {
        "widgets": add_file(invoice_pdf("widgets.pdf", invoice_lines("INV-AA-100"))),
        "furniture": add_file(
            invoice_pdf(
                "furniture.pdf",
                invoice_lines(
                    "INV-BB-200",
                    supplier="Oak Furniture Ltd",
                    date="2026-05-10",
                    items=("Service Desks      4     25.00     100.00", "Walnut chairs"),
                ),
            )
        ),
        "failed": add_document("garbage.pdf"),
    }
    for document_id in documents.values():
        process(document_id)
    return {name: str(i) for name, i in documents.items()}


def search(client, **params):
    response = client.get("/api/search", params=params)
    assert response.status_code == 200, response.text
    return response.json()["results"]


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_best_match_comes_first(client, corpus, mode):
    results = search(client, q="walnut chairs", mode=mode)

    assert results[0]["document_id"] == corpus["furniture"]
    assert results[0]["page_no"] == 1
    assert results[0]["invoices"][0]["supplier_name"] == "Oak Furniture Ltd"
    assert "alnut" in results[0]["snippet"]


def test_keyword_matches_partial_invoice_number(client, corpus):
    results = search(client, q="BB-2", mode="keyword")
    assert [r["document_id"] for r in results] == [corpus["furniture"]]


def test_keyword_marks_the_match(client, corpus):
    results = search(client, q="walnut", mode="keyword")
    assert "«Walnut»" in results[0]["snippet"]
    assert results[0]["matched"] == ["keyword"]


def test_keyword_without_matches(client, corpus):
    assert search(client, q="zeppelin", mode="keyword") == []


def test_hybrid_reports_both_sources(client, corpus):
    results = search(client, q="walnut chairs", mode="hybrid")
    assert results[0]["matched"] == ["keyword", "semantic"]


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"supplier": "oak"}, "furniture"),
        ({"from": "2026-05-01"}, "furniture"),
        ({"to": "2026-04-01"}, "widgets"),
    ],
)
def test_filters_apply_in_every_mode(client, corpus, mode, filters, expected):
    results = search(client, q="invoice", mode=mode, **filters)

    assert {r["document_id"] for r in results} == {corpus[expected]}


def test_limit(client, corpus):
    assert len(search(client, q="invoice", mode="semantic", limit=1)) == 1


@pytest.mark.parametrize("query", ["'; DROP TABLE documents; --", "%_%", "a & | !", '"unclosed'])
def test_hostile_queries_are_just_text(client, corpus, query):
    search(client, q=query, mode="hybrid")
    assert client.get("/api/documents").json()["total"] == 3


@pytest.mark.parametrize(
    "params",
    [{}, {"q": ""}, {"q": "   "}, {"q": "a", "mode": "magic"}, {"q": "a", "limit": 51}],
)
def test_bad_requests(client, params):
    response = client.get("/api/search", params=params)
    assert response.status_code == 422


def test_broken_embedding_model_is_reported(app, client, corpus):
    class Broken:
        def encode(self, texts):
            raise RuntimeError("no model")

    app.dependency_overrides[get_embedder] = Broken

    response = client.get("/api/search", params={"q": "chairs", "mode": "semantic"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SEARCH_UNAVAILABLE"
    assert client.get("/api/search", params={"q": "chairs", "mode": "keyword"}).status_code == 200
