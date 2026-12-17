"""One pace per web site, shared by every reader and thread of a run.

Several entries in a profile can live on the same site (two Oracle career
sites on one host, many Workable companies on www.workable.com). Each request
books its start time here by host, so the site sees about one request every
``gap`` seconds however many entries and threads read it.
"""

import asyncio
import threading
import time


class Pace:
    """Spaces the requests to one host across every thread of the run."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next: dict[str, float] = {}

    def wait_for(self, host: str, gap: float) -> float:
        """Book the next start time; returns the seconds to wait for it. A gap of 0 is not paced."""
        if gap <= 0:
            return 0.0
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next.get(host, 0.0))
            self._next[host] = start + gap
            return start - now

    def wait(self, host: str, gap: float) -> None:
        """Wait for this host's turn (for readers that do not use asyncio)."""
        seconds = self.wait_for(host, gap)
        if seconds > 0:
            time.sleep(seconds)

    async def wait_async(self, host: str, gap: float) -> None:
        seconds = self.wait_for(host, gap)
        if seconds > 0:
            await asyncio.sleep(seconds)


PACE = Pace()
