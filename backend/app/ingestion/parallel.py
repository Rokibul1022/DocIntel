"""Read several pages at once while still handing them on in order."""

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor

from app.ingestion.types import PageText

Job = Callable[[], PageText]


def in_page_order(items: Iterable[PageText | Job], workers: int) -> Iterator[PageText]:
    """Run OCR jobs on up to `workers` threads and yield pages in their original order.

    Pages that are already read pass straight through when nothing is waiting ahead of them.
    At most twice `workers` pages are held at once, so memory stays bounded for large files.
    The OCR engine runs in its own process and the image filters release the interpreter
    lock, so threads are enough.
    """
    if workers <= 1:
        for item in items:
            yield item() if callable(item) else item
        return
    pool = ThreadPoolExecutor(workers, thread_name_prefix="ocr")
    waiting: deque[PageText | Future[PageText]] = deque()

    def take() -> PageText:
        head = waiting.popleft()
        return head.result() if isinstance(head, Future) else head

    def head_ready() -> bool:
        return not isinstance(waiting[0], Future) or waiting[0].done()

    try:
        for item in items:
            if callable(item):
                waiting.append(pool.submit(item))
            elif waiting:
                waiting.append(item)
            else:
                yield item
                continue
            while waiting and (len(waiting) >= 2 * workers or head_ready()):
                yield take()
        while waiting:
            yield take()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
