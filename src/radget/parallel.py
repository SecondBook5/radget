"""Waiting for work in threads so that Ctrl-C is noticed.

Before Python 3.14, Windows delivers no Ctrl-C to a thread that waits on others without a time
limit. Every wait here has one, so a run stops asking for more work as soon as it is interrupted.
What is running then still ends first, as a thread cannot be stopped from outside.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Executor, Future, wait

WAKE_SECONDS = 1.0  # how often a waiting run looks for Ctrl-C


def as_they_end[T](futures: Iterable[Future[T]]) -> Iterator[Future[T]]:
    """The futures as each one ends, those that end together in their order."""
    order = {future: place for place, future in enumerate(futures)}
    pending = set(order)
    while pending:
        ended, pending = wait(pending, timeout=WAKE_SECONDS, return_when=FIRST_COMPLETED)
        yield from sorted(ended, key=order.__getitem__)


def in_order[T, R](pool: Executor, work: Callable[[T], R], items: Iterable[T]) -> Iterator[R]:
    """What work gives for each item, in their order, as pool.map does.

    When the wait is interrupted or work fails, no other item is started.
    """
    futures = [pool.submit(work, item) for item in items]
    try:
        for future in futures:
            while not future.done():
                wait([future], timeout=WAKE_SECONDS)
            yield future.result()
    finally:
        for future in futures:
            future.cancel()
