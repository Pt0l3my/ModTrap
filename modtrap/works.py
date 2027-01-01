"""One long piece of work at a time, for Claude to begin and then wait for (MT132, DESIGN§79): a dry run, a demaster, a tool of
the modlist, a download. Claude's call that begins it comes back at once; `wait` comes back when it has ended, or after some
minutes with how it stands, so that no call hangs for an hour. What it does is the caller's; here it is only held."""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import logbook

log = logbook.get("agent")
KEPT_WAIT = 240.0                       # seconds Claude itself waits for an answer in a job; after that the question waits, and the job goes on with the answer
WAIT = 9 * 60.0                         # seconds one wait takes at most: well under what Claude Code allows a silent tool


class Busy(Exception):
    """Something is going already; the text says what."""


class Works:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self.now: dict | None = None    # {"name", "text", "state": going, done, failed or stopped, "result", "since", "until"}
        self._stop: Callable[[], None] | None = None
        self.ended: Callable[[str], None] | None = None      # told of each end, with the conversation the work was for (mission.py)
        self.wait_most = WAIT           # shorter in tests

    def begin(self, name: str, do: Callable[[Callable[[str], None]], object], stop: Callable[[], None] | None = None, talk: str = "") -> dict:
        """Starts `do(say)` beside everything else; `say(text)` tells how it stands, and what it returns is the result."""
        with self._lock:
            if self.going():                            # one that is being stopped is still at work
                raise Busy("“%s” is still going: wait for it first" % self.now["name"])
            self._ended.clear()
            work = self.now = {"name": name, "text": "begun", "state": "going", "result": None, "since": time.time(), "until": 0.0, "talk": talk}
            self._stop = stop

        def say(text: str) -> None:
            work["text"] = text

        def run() -> None:
            try:
                got = do(say)
                state = "done"
            except Exception as e:
                got, state = str(e) if e.__class__.__name__ in ("Bad", "ToolError", "Refused") else logbook.why(e), "failed"
                log.warn("%s: %s", name, got)
            with self._lock:
                work.update(state="stopped" if work["state"] == "stopping" else state, result=got, until=time.time(), text="")
                self._ended.set()
            if self.ended is not None:
                try:
                    self.ended(talk)
                except Exception as e:
                    log.error("what follows a piece of work failed: %s", logbook.why(e))
        threading.Thread(target=run, name="work", daemon=True).start()
        return work

    def going(self) -> bool:
        return self.now is not None and self.now["state"] in ("going", "stopping")

    def wait(self, gone: Callable[[], bool] | None = None, seconds: float | None = None) -> dict:
        """The work as it is when it has ended, or when the wait is over."""
        if self.now is None:
            raise Busy("nothing was begun")
        end = time.monotonic() + (self.wait_most if seconds is None else seconds)
        while self.going() and time.monotonic() < end and not (gone is not None and gone()):
            self._ended.wait(0.5)
        return dict(self.now)

    def stop(self) -> None:
        with self._lock:
            if self.now is None or self.now["state"] != "going":
                return
            self.now["state"], stop = "stopping", self._stop
        if stop is not None:
            stop()

    def public(self) -> dict | None:
        w = self.now
        return None if w is None else {k: w[k] for k in ("name", "text", "state", "since", "until", "talk")}


__all__ = ["Busy", "WAIT", "Works"]
