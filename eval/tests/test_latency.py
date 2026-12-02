from latency import summarise


def entry(stage, status, at, duration_ms=None):
    return {
        "stage": stage,
        "status": status,
        "created_at": f"2026-12-01T12:00:{at:06.3f}+00:00",
        "duration_ms": duration_ms,
    }


def test_stage_times_and_queue_wait_come_from_the_history():
    detail = {
        "filename": "a.pdf",
        "status": "done",
        "invoice_count": 2,
        "history": [
            entry("queue", "queued", 0.0),
            entry("ingest", "started", 0.25),
            entry("ingest", "completed", 1.0, 750),
            entry("extract", "completed", 3.0, 1500),
            entry("extract", "completed", 4.0, 1000),  # a second batch adds up
            entry("validate", "completed", 4.1, 40),
            entry("index", "completed", 4.2, None),  # no duration recorded
        ],
    }

    row = summarise(detail, 4.567)

    assert row == {
        "file": "a.pdf",
        "status": "done",
        "invoices": 2,
        "total_s": 4.57,
        "queue_s": 0.25,
        "ingest_s": 0.75,
        "extract_s": 2.5,
        "validate_s": 0.04,
        "index_s": 0.0,
    }
