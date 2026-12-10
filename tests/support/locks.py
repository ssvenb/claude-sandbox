"""A lock that says when a thread finds it held: what a test of two things at once waits for, rather
than on how the threads happen to be scheduled."""
import threading


class Watched:
    """`lock`, setting `waited` whenever a thread finds it held by another and has to wait for it."""

    def __init__(self, lock, waited: threading.Event):
        self.lock, self.waited = lock, waited

    def acquire(self, blocking=True, timeout=-1):
        if self.lock.acquire(blocking=False):
            return True
        if not blocking:
            return False
        self.waited.set()
        return self.lock.acquire(timeout=timeout)

    def release(self):
        self.lock.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()
