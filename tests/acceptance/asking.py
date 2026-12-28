"""A request of a service's while the test plays its job executor (JOB-05), and its error as SVC-18 has it."""
import threading
import time

from acceptance.services import ask


class Asked(threading.Thread):
    """One request, answered while the test plays the executor: `.answer(within)`."""

    def __init__(self, home, op, args, identity=None, name="credentials"):
        super().__init__(daemon=True)
        self.asked, self.said = (home, op, args, identity, name), None
        self.began, self.took = time.monotonic(), None
        self.start()

    def run(self):
        try:
            self.said = ask(*self.asked)
        except OSError as e:  # the service killed meanwhile
            self.said = {"lost": str(e)}
        self.took = time.monotonic() - self.began

    def answer(self, within: float = 30):
        self.join(within)
        assert not self.is_alive(), f"{self.asked[1]}: no answer within {within:g} s"
        return self.said


def failed(said, kind, *named) -> str:
    assert said.get("error", {}).get("kind") == kind, f"not the kind {kind}: {said}"
    for n in named:
        assert n in said["error"]["message"], f"the message does not name {n}: {said}"
    return said["error"]["message"]
