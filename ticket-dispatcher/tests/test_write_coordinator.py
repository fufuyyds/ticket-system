import threading
import time

from src.write_coordinator import CoalescingWriter


def test_concurrent_writes_are_persisted_in_one_short_window():
    batches = []
    barrier = threading.Barrier(20)

    def write_batch(values):
        batches.append(list(values))
        time.sleep(0.01)
        return [value * 2 for value in values]

    writer = CoalescingWriter(write_batch, window_seconds=0.03)
    results = [None] * 20

    def submit(index):
        barrier.wait()
        results[index] = writer.submit(index)

    threads = [threading.Thread(target=submit, args=(index,)) for index in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [index * 2 for index in range(20)]
    assert len(batches) == 1
    assert sorted(batches[0]) == list(range(20))
