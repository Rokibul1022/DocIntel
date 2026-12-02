"""The pipeline end to end, with the database and fake models: success and failure paths."""

import logging
import threading
import uuid

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.errors import ProcessingError, ReasonCode, TransientError
from app.db.models import (
    Document,
    DocumentPage,
    DocumentStatus,
    Embedding,
    Extraction,
    LineItem,
    ProcessingHistory,
    ValidationError,
)
from app.workers import pipeline, stages, tasks
from app.workers.queue import requeue
from tests.fakes import field, invoice_answer, read_answer
from tests.fixtures.make_fixtures import invoice_lines


def load(sessions, document_id):
    with sessions() as session:
        document = session.get_one(Document, document_id)
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == document_id)
            .order_by(DocumentPage.page_no)
        ).all()
        history = session.scalars(
            select(ProcessingHistory)
            .where(ProcessingHistory.document_id == document_id)
            .order_by(ProcessingHistory.id)
        ).all()
    return document, pages, history


def invoices(sessions, document_id, current=True):
    with sessions() as session:
        query = select(Extraction).where(Extraction.document_id == document_id)
        if current:
            query = query.where(Extraction.is_current)
        return session.scalars(query.order_by(Extraction.invoice_index, Extraction.version)).all()


def issues(sessions, document_id):
    with sessions() as session:
        return session.execute(
            select(Extraction.invoice_index, ValidationError.rule, ValidationError.field)
            .join(ValidationError, ValidationError.extraction_id == Extraction.id)
            .where(Extraction.document_id == document_id, Extraction.is_current)
            .order_by(Extraction.invoice_index, ValidationError.rule)
        ).all()


def count(sessions, model, document_id):
    with sessions() as session:
        return session.scalar(
            select(func.count()).select_from(model).where(model.document_id == document_id)
        )


def two_page_invoice(add_file, invoice_pdf):
    return add_file(
        invoice_pdf("one.pdf", invoice_lines("INV-2041"), ["Terms and conditions of sale apply."])
    )


def test_upload_to_done_stores_everything(sessions, add_file, invoice_pdf, process):
    document_id = two_page_invoice(add_file, invoice_pdf)

    process(document_id)

    document, pages, history = load(sessions, document_id)
    assert (document.status, document.progress, document.error_code) == ("done", 100, None)
    assert document.page_count == len(pages) == 2
    (invoice,) = invoices(sessions, document_id)
    assert (invoice.invoice_number, str(invoice.total)) == ("INV-2041", "199.10")
    assert (invoice.page_start, invoice.page_end, invoice.model) == (1, 2, "fake-model")
    assert invoice.field_meta["total"]["evidence"] == "Total: 199.10"
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(LineItem)) == 2
    assert count(sessions, Embedding, document_id) == 2
    assert [(h.stage, h.status) for h in history][1:] == [
        (stage, status)
        for stage in ("ingest", "extract", "validate", "index")
        for status in ("started", "completed")
    ]
    assert all(h.duration_ms is not None for h in history if h.status == "completed")


@pytest.mark.parametrize("name", ["invoice.xlsx", "legacy.xls", "utf8.csv", "utf16.csv"])
def test_spreadsheets_are_extracted_without_the_model(sessions, add_document, process, llm, name):
    document_id = add_document(name)

    process(document_id)

    (invoice,) = invoices(sessions, document_id)
    assert invoice.invoice_number == "INV-2041"
    assert invoice.model == "rules"
    assert llm.requests == []
    # No supplier or date column, so the record goes to review rather than being guessed.
    assert load(sessions, document_id)[0].status == "needs_review"
    assert {"R01", "R02"} <= {rule for _, rule, _ in issues(sessions, document_id)}


def test_free_form_sheet_falls_back_to_the_model(sessions, add_file, process, csv_file, llm):
    path = csv_file("form.csv", ["ACME SUPPLIES LTD,", "see attached invoice,"])
    llm.answers = [invoice_answer(**{n: field(None) for n in ("total", "subtotal", "tax")})]

    process(add_file(path))

    assert len(llm.requests) == 1


@pytest.mark.parametrize("name", ["clean.png", "multi.tiff", "mixed.pdf"])
def test_ocr_documents_complete(sessions, add_document, process, tesseract, name):
    document_id = add_document(name)

    process(document_id)

    document, pages, _ = load(sessions, document_id)
    assert document.status in {"done", "needs_review"}
    assert all(page.text for page in pages)
    assert invoices(sessions, document_id)


@pytest.fixture
def one_at_a_time(settings):
    return settings.model_copy(update={"llm_concurrency": 1})


def multi_invoice_pdf(invoice_pdf, count):
    return invoice_pdf("batch.pdf", *[invoice_lines(f"INV-{n:03d}") for n in range(1, count + 1)])


def test_many_invoices_in_one_file_are_split_and_processed_in_batches(
    sessions, settings, add_file, process, invoice_pdf, llm
):
    batched = settings.model_copy(update={"extraction_batch_size": 2})
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 5))

    runs = process(document_id, batched)

    stored = invoices(sessions, document_id)
    assert [i.invoice_number for i in stored] == [f"INV-{n:03d}" for n in range(1, 6)]
    assert [(i.page_start, i.page_end) for i in stored] == [(n, n) for n in range(1, 6)]
    assert runs == 3
    assert len(llm.requests) == 5
    history = load(sessions, document_id)[2]
    assert [h.status for h in history if h.stage == "extract"] == [
        "started",
        "partial",
        "started",
        "partial",
        "started",
        "completed",
    ]
    # Same supplier, date and total with different numbers: flagged as near duplicates.
    assert "R12" in {rule for _, rule, _ in issues(sessions, document_id)}


def test_one_unreadable_invoice_does_not_lose_the_others(
    sessions, add_file, process, invoice_pdf, llm, one_at_a_time
):
    good = invoice_answer(invoice_number=field("INV-001", "Invoice Number: INV-001"))
    llm.answers = [good, "garbage", "still garbage"]
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 3))

    process(document_id, one_at_a_time)

    stored = invoices(sessions, document_id)
    assert [i.invoice_number for i in stored] == ["INV-001", None, "INV-003"]
    assert stored[1].field_meta["_document"]["error"] == "LLM_INVALID_JSON"
    assert (2, "EXTRACTION_FAILED", None) in issues(sessions, document_id)
    assert load(sessions, document_id)[0].status == "needs_review"


def test_single_invoice_with_invalid_output_fails(sessions, add_document, process, llm):
    llm.answers = ["garbage", "still garbage"]
    document_id = add_document("digital.pdf")

    process(document_id)

    document, pages, history = load(sessions, document_id)
    assert (document.status, document.error_code) == ("failed", ReasonCode.LLM_INVALID_JSON)
    assert (history[-1].stage, history[-1].status) == ("extract", "failed")
    assert len(pages) == 2  # earlier work is kept


def test_rate_limit_failure_resumes_where_it_stopped(
    sessions, add_file, process, invoice_pdf, llm, one_at_a_time
):
    first = invoice_answer(invoice_number=field("INV-001", "Invoice Number: INV-001"))
    llm.answers = [first, ProcessingError(ReasonCode.LLM_RATE_LIMITED, "Quota used up.")]
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 3))
    process(document_id, one_at_a_time)
    assert load(sessions, document_id)[0].error_code == ReasonCode.LLM_RATE_LIMITED
    first_id = invoices(sessions, document_id)[0].id
    llm.requests.clear()

    with sessions() as session:
        requeue(session, [session.get_one(Document, document_id)], lambda _: None)
    process(document_id, one_at_a_time)

    document, _, history = load(sessions, document_id)
    stored = invoices(sessions, document_id)
    assert document.status in {"done", "needs_review"}
    assert len(stored) == 3
    assert stored[0].id == first_id  # not extracted again
    assert len(llm.requests) == 2
    assert [h.stage for h in history].count("ingest") == 2  # started and completed once


def test_full_reprocess_keeps_old_versions(sessions, add_document, process):
    document_id = add_document("digital.pdf")
    process(document_id)
    with sessions() as session:
        requeue(session, [session.get_one(Document, document_id)], lambda _: None)

    process(document_id)

    every = invoices(sessions, document_id, current=False)
    assert [(i.version, i.is_current) for i in every] == [(1, False), (2, True)]
    assert count(sessions, DocumentPage, document_id) == 2
    assert count(sessions, Embedding, document_id) == 2


def test_transient_model_error_keeps_progress_for_the_retry(
    sessions, add_file, invoice_pdf, process, llm
):
    llm.answers = [TransientError(ReasonCode.LLM_TIMEOUT, "No response.")]
    document_id = two_page_invoice(add_file, invoice_pdf)

    with pytest.raises(TransientError):
        process(document_id)
    assert load(sessions, document_id)[2][-1].status == "retrying"
    process(document_id)

    document, _, history = load(sessions, document_id)
    assert document.status == "done"
    assert [h.stage for h in history if h.stage == "ingest"] == ["ingest"] * 2


def test_indexing_failure_sends_the_document_to_review(sessions, add_document, process, services):
    def broken(texts):
        raise RuntimeError("model missing")

    services.embedder.encode = broken
    document_id = add_document("digital.pdf")

    process(document_id)

    document, _, history = load(sessions, document_id)
    assert document.status == "needs_review"
    assert history[-1].detail["warnings"][0].startswith("index_failed")
    assert invoices(sessions, document_id)


def test_stored_text_is_full_text_searchable(sessions, add_document, process):
    document_id = add_document("digital.pdf")
    process(document_id)

    with sessions() as session:
        hits = session.scalars(
            select(DocumentPage.page_no).where(
                DocumentPage.tsv.op("@@")(func.plainto_tsquery("simple", "northwind"))
            )
        ).all()
    assert sorted(hits) == [1, 2]


def test_large_file_is_committed_in_page_batches(sessions, settings, add_document, process):
    document_id = add_document("digital.pdf")

    process(document_id, settings.model_copy(update={"page_commit_batch": 1}))

    assert len(load(sessions, document_id)[1]) == 2


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("zero.pdf", ReasonCode.EMPTY_FILE),
        ("truncated.pdf", ReasonCode.CORRUPT_FILE),
        ("garbage.pdf", ReasonCode.CORRUPT_FILE),
        ("protected.pdf", ReasonCode.PASSWORD_PROTECTED),
        ("png_named.pdf", ReasonCode.UNSUPPORTED_TYPE),
        ("truncated.png", ReasonCode.CORRUPT_FILE),
        ("garbage.xlsx", ReasonCode.CORRUPT_FILE),
        ("protected.xlsx", ReasonCode.PASSWORD_PROTECTED),
        ("garbage.xls", ReasonCode.CORRUPT_FILE),
        ("empty.xlsx", ReasonCode.NO_CONTENT),
    ],
)
def test_bad_files_end_failed_with_reason(sessions, add_document, process, name, code):
    document_id = add_document(name)

    process(document_id)

    document, _, history = load(sessions, document_id)
    assert (document.status, document.error_code) == ("failed", code)
    assert document.error
    assert (history[-1].stage, history[-1].status) == ("ingest", "failed")
    assert history[-1].detail == {"code": code}


def test_missing_stored_file(sessions, settings, add_document, process):
    document_id = add_document("utf8.csv")
    for path in settings.upload_dir.iterdir():
        path.unlink()

    process(document_id)

    assert load(sessions, document_id)[0].error_code == ReasonCode.FILE_MISSING


def test_duplicate_delivery_of_finished_document_does_nothing(sessions, add_document, process):
    document_id = add_document("utf8.csv")
    process(document_id)
    before = len(load(sessions, document_id)[2])

    process(document_id)

    assert len(load(sessions, document_id)[2]) == before


def test_second_worker_cannot_process_the_same_document(sessions, settings, services, add_document):
    document_id = add_document("utf8.csv")

    with pipeline.document_lock(sessions, document_id) as first:
        assert first
        assert pipeline.run_pipeline(document_id, sessions, settings, services) is False

    assert load(sessions, document_id)[0].status == "queued"


def test_unknown_document_is_ignored(sessions, process):
    process(uuid.uuid4())


def test_unexpected_error_fails_without_leaking_content(
    sessions, add_document, process, monkeypatch, caplog
):
    secret = "SECRET DOCUMENT TEXT"

    def explode(*args):
        raise KeyError(secret)

    monkeypatch.setattr(stages, "ingest", explode)
    document_id = add_document("utf8.csv")

    with caplog.at_level(logging.INFO):
        process(document_id)

    document, _, history = load(sessions, document_id)
    assert (document.status, document.error_code) == ("failed", ReasonCode.INTERNAL_ERROR)
    for text in (document.error, history[-1].error, caplog.text):
        assert secret not in text


def test_pipeline_logs_no_document_text_or_keys(add_document, process, caplog):
    document_id = add_document("digital.pdf")

    with caplog.at_level(logging.DEBUG, logger="app"):
        process(document_id)

    for secret in ("Northwind", "INV-2041", "199.10", "test-groq-key", "test-api-key"):
        assert secret not in caplog.text


def test_soft_time_limit(sessions, add_document, process, monkeypatch):
    def slow(*args):
        raise SoftTimeLimitExceeded

    monkeypatch.setattr(stages, "ingest", slow)
    document_id = add_document("utf8.csv")

    process(document_id)

    assert load(sessions, document_id)[0].error_code == ReasonCode.TIME_LIMIT_EXCEEDED


def test_database_error_during_a_stage_is_transient(sessions, add_document, process, monkeypatch):
    def lost(*args):
        raise OperationalError("SELECT 1", {}, Exception("connection lost"))

    monkeypatch.setattr(stages, "ingest", lost)
    document_id = add_document("utf8.csv")

    with pytest.raises(TransientError) as caught:
        process(document_id)

    assert caught.value.code == ReasonCode.DATABASE_UNAVAILABLE
    assert load(sessions, document_id)[0].status == "ingesting"


def test_repeatedly_interrupted_document_is_failed(sessions, settings, add_document, process):
    document_id = add_document("utf8.csv")
    with sessions.begin() as session:
        for _ in range(settings.task_max_retries + 1):
            pipeline.add_history(session, document_id, "ingest", "started")

    process(document_id)

    assert load(sessions, document_id)[0].error_code == ReasonCode.WORKER_CRASHED


def test_task_retries_then_marks_failed(sessions, services, add_document, monkeypatch):
    attempts = []

    def unavailable(*args):
        attempts.append(1)
        raise TransientError(ReasonCode.LLM_TIMEOUT, "No response.")

    monkeypatch.setattr(tasks, "run_pipeline", unavailable)
    monkeypatch.setattr(tasks, "get_sessionmaker", lambda: sessions)
    monkeypatch.setattr(tasks, "get_services", lambda: services)
    document_id = add_document("utf8.csv")

    result = tasks.process_document.apply(args=[str(document_id)])

    assert result.failed()
    assert len(attempts) == tasks.process_document.max_retries + 1
    document = load(sessions, document_id)[0]
    assert (document.status, document.error_code) == (DocumentStatus.FAILED, "LLM_TIMEOUT")


def test_task_requeues_itself_when_more_work_remains(services, monkeypatch):
    queued = []
    monkeypatch.setattr(tasks, "run_pipeline", lambda *args: True)
    monkeypatch.setattr(tasks, "get_services", lambda: services)
    monkeypatch.setattr(tasks.process_document, "delay", queued.append)
    document_id = str(uuid.uuid4())

    tasks.process_document.run(document_id)

    assert queued == [document_id]


def test_task_has_limits_and_retry_policy():
    task = tasks.process_document
    assert task.soft_time_limit and task.time_limit > task.soft_time_limit
    assert TransientError in task.autoretry_for
    assert task.app.conf.task_acks_late is True


def test_invoices_of_one_file_are_requested_at_the_same_time(
    sessions, settings, add_file, process, invoice_pdf, llm
):
    together = threading.Barrier(3, timeout=10)

    def respond(user):
        together.wait()  # only passes if three requests are in flight at once
        return read_answer(user)

    llm.responder = respond
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 3))

    process(document_id, settings.model_copy(update={"llm_concurrency": 3}))

    stored = invoices(sessions, document_id)
    assert [i.invoice_number for i in stored] == ["INV-001", "INV-002", "INV-003"]
    assert [i.invoice_index for i in stored] == [1, 2, 3]


def test_a_failure_keeps_the_invoices_extracted_alongside_it(
    sessions, settings, add_file, process, invoice_pdf, llm
):
    together = threading.Barrier(3, timeout=10)

    def respond(user):
        together.wait()
        if "INV-002" in user:
            raise ProcessingError(ReasonCode.LLM_RATE_LIMITED, "Quota used up.")
        return read_answer(user)

    llm.responder = respond
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 3))

    process(document_id, settings.model_copy(update={"llm_concurrency": 3}))

    document, _, _ = load(sessions, document_id)
    assert document.error_code == ReasonCode.LLM_RATE_LIMITED
    assert [i.invoice_number for i in invoices(sessions, document_id)] == ["INV-001", "INV-003"]


def test_nothing_new_is_requested_after_the_quota_runs_out(
    sessions, add_file, process, invoice_pdf, llm, one_at_a_time
):
    llm.answers = [ProcessingError(ReasonCode.LLM_RATE_LIMITED, "Quota used up.")]
    document_id = add_file(multi_invoice_pdf(invoice_pdf, 3))

    process(document_id, one_at_a_time)

    assert len(llm.requests) == 1
    assert invoices(sessions, document_id) == []
