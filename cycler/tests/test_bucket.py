# file: tests/test_bucket.py
from ghost_cycler import SlidingWindowBucket


def test_fills_then_rejects():
    now = [1000.0]
    bucket = SlidingWindowBucket(3, 60, clock=lambda: now[0])
    assert bucket.has_slot()
    for _ in range(3):
        bucket.consume()
    assert not bucket.has_slot()
    assert len(bucket.calls) == 3


def test_frees_after_window():
    now = [1000.0]
    bucket = SlidingWindowBucket(2, 60, clock=lambda: now[0])
    bucket.consume()
    bucket.consume()
    assert not bucket.has_slot()
    now[0] += 61
    assert bucket.has_slot()
    assert len(bucket.calls) == 0


def test_consume_records_current_time():
    now = [2000.0]
    bucket = SlidingWindowBucket(5, 60, clock=lambda: now[0])
    bucket.consume()
    now[0] = 2010.0
    bucket.consume()
    assert list(bucket.calls) == [2000.0, 2010.0]
