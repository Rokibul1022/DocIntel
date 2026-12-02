import json
from collections import Counter
from decimal import Decimal

import pytest

from app.core.config import Settings
from app.core.errors import ProcessingError
from app.extraction.segment import segment_pages
from app.extraction.types import SourcePage
from app.ingestion.router import ingest
from generate_dataset import generate, generate_large


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    directory = tmp_path_factory.mktemp("dataset")
    generate(directory, n=60, seed=42)
    return directory, json.loads((directory / "labels.json").read_text(encoding="utf-8"))


def test_every_labelled_file_exists_and_names_are_unique(dataset):
    directory, labels = dataset
    names = [d["file"] for d in labels["documents"]]

    assert labels["count"] == len(names) == 60
    assert len(set(names)) == 60
    assert all((directory / name).is_file() for name in names)


def test_all_formats_categories_and_defects_are_present(dataset):
    documents = dataset[1]["documents"]

    suffixes = {d["file"].rsplit(".", 1)[1] for d in documents}
    assert suffixes == {"pdf", "png", "jpg", "tiff", "xlsx", "xls", "csv"}
    assert set(Counter(d["category"] for d in documents)) == {
        "clean",
        "corrupt",
        "cross_check",
        "defect",
        "exact_duplicate",
        "multi_invoice",
        "near_duplicate",
    }
    defects = {defect for d in documents for defect in d["defects"]}
    assert {"wrong_total", "wrong_subtotal", "missing_invoice_number", "missing_date"} <= defects
    assert {"cross_mismatch", "password_protected", "wrong_extension"} <= defects


def test_same_seed_gives_the_same_ground_truth(dataset, tmp_path):
    generate(tmp_path, n=60, seed=42)

    assert json.loads((tmp_path / "labels.json").read_text(encoding="utf-8")) == dataset[1]


def test_labels_are_arithmetically_consistent_unless_a_defect_says_otherwise(dataset):
    for document in dataset[1]["documents"]:
        for invoice in document["invoices"]:
            subtotal, tax, total = (Decimal(invoice[k]) for k in ("subtotal", "tax", "total"))
            lines = sum(Decimal(line["amount"]) for line in invoice["line_items"])
            if "wrong_subtotal" not in document["defects"]:
                assert lines == subtotal, document["file"]
            if not {"wrong_total", "wrong_subtotal"} & set(document["defects"]):
                assert subtotal + tax == total, document["file"]


def test_missing_fields_are_null_in_the_labels(dataset):
    for document in dataset[1]["documents"]:
        for defect, name in (
            ("missing_invoice_number", "invoice_number"),
            ("missing_date", "invoice_date"),
        ):
            if defect in document["defects"]:
                assert document["invoices"][0][name] is None


@pytest.mark.parametrize("category", ["corrupt"])
def test_corrupt_files_fail_ingestion_with_the_labelled_reason(dataset, category):
    directory, labels = dataset
    for document in labels["documents"]:
        if document["category"] != category:
            continue
        with pytest.raises(ProcessingError) as caught:
            list(ingest(directory / document["file"], document["file"], Settings()).pages)
        assert caught.value.code == document["expected_error_code"], document["file"]


def test_digital_files_contain_the_labelled_values(dataset):
    directory, labels = dataset
    for document in labels["documents"]:
        if document["format"] not in {"pdf", "csv"} or document["category"] == "corrupt":
            continue
        pages = list(ingest(directory / document["file"], document["file"], Settings()).pages)
        text = " ".join(page.text for page in pages).replace(",", "")
        for invoice in document["invoices"]:
            assert (invoice["invoice_number"] or "") in text


def test_small_sets_are_refused(tmp_path):
    with pytest.raises(ValueError):
        generate(tmp_path, n=10, seed=1)


def test_large_pdf_splits_into_its_invoices(tmp_path):
    labels = generate_large(tmp_path, pages=60, seed=7)
    path = tmp_path / "large" / labels["file"]
    stream = ingest(path, path.name, Settings())

    pages = [SourcePage(p.page_no, p.text) for p in stream.pages]
    segments = segment_pages(pages)

    assert stream.total_pages == labels["pages"] >= 60
    assert len(segments) == len(labels["invoices"])
