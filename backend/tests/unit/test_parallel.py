"""Pages read in parallel keep their order, stay bounded and report failures."""

import threading
import time

import pytest

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.parallel import in_page_order
from app.ingestion.types import ExtractionMethod, PageText


def page(number: int) -> PageText:
    return PageText(number, f"page {number}", ExtractionMethod.OCR)


def job(number: int, delay: float = 0.0):
    def run() -> PageText:
        time.sleep(delay)
        return page(number)

    return run


@pytest.mark.parametrize("workers", [1, 4])
def test_order_is_kept_when_later_pages_finish_first(workers):
    items = [job(1, 0.05), page(2), job(3, 0.01), job(4), page(5)]

    result = list(in_page_order(items, workers))

    assert [p.page_no for p in result] == [1, 2, 3, 4, 5]


def test_jobs_run_at_the_same_time():
    together = threading.Barrier(3, timeout=5)

    def meet(number):
        def run():
            together.wait()  # only passes if three jobs are running at once
            return page(number)

        return run

    assert len(list(in_page_order([meet(n) for n in (1, 2, 3)], 3))) == 3


def test_ready_pages_are_not_held_back():
    produced = []

    def source():
        for number in range(1, 100):
            produced.append(number)
            yield page(number)

    next(in_page_order(source(), 4))

    assert produced == [1]


def test_only_a_bounded_number_of_pages_is_held():
    release = threading.Event()
    produced = []

    def source():
        for number in range(1, 100):
            produced.append(number)

            def run(number=number):
                if number == 1:
                    release.wait(0.2)
                return page(number)

            yield run

    pages = in_page_order(source(), 2)
    next(pages)

    assert len(produced) <= 4  # twice the number of workers
    pages.close()


def test_a_failing_page_is_reported():
    def broken():
        raise ProcessingError(ReasonCode.OCR_FAILED, "OCR failed.")

    with pytest.raises(ProcessingError):
        list(in_page_order([job(1), broken, job(3)], 4))
