"""Waiting for work that runs in threads: in order, and open to Ctrl-C."""

import threading
from concurrent.futures import Future, ThreadPoolExecutor

import pytest

from radget import parallel


def test_objects_that_end_together_are_taken_in_the_order_they_were_asked_for():
    futures = [Future() for _ in range(200)]
    for future in futures:
        future.set_result(None)
    assert list(parallel.as_they_end(futures)) == futures


def test_answers_come_in_the_order_of_what_was_asked():
    late = threading.Event()

    def work(number):
        if number == 0:
            late.wait(10)
        elif number == 3:
            late.set()
        return number * 2

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(parallel.in_order(pool, work, range(4))) == [0, 2, 4, 6]


def test_an_interrupted_wait_starts_nothing_new(monkeypatch):
    """Ctrl-C reaches a waiting thread, on Windows before Python 3.14 only between two waits."""
    started, begun, go_on = [], threading.Event(), threading.Event()

    def work(number):
        started.append(number)
        begun.set()
        go_on.wait(10)

    def interrupted(futures, timeout):
        assert timeout == parallel.WAKE_SECONDS and begun.wait(10)
        raise KeyboardInterrupt

    monkeypatch.setattr(parallel, "wait", interrupted)
    pool = ThreadPoolExecutor(max_workers=1)
    with pytest.raises(KeyboardInterrupt):
        list(parallel.in_order(pool, work, range(5)))
    go_on.set()
    pool.shutdown()
    assert started == [0]
