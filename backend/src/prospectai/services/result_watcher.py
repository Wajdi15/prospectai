"""Optional watcher for <exchange>/results (off by default).

Polls instead of using OS file events, so it behaves the same on every platform and needs
no extra dependency. A file is imported only after its size and modification time have
stayed the same for one full interval, so a file that Claude is still writing is not
read half-way.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from prospectai.paths import AppPaths
from prospectai.services.research_import import (
    FolderImport,
    import_result_file,
    pending_result_files,
)

logger = logging.getLogger(__name__)


class ResultWatcher:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        paths: AppPaths,
        interval: Callable[[], float],
    ) -> None:
        self.session_factory = session_factory
        self.paths = paths
        self.interval = interval
        self._seen: dict[Path, tuple[int, int]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="results-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None

    def poll_once(self) -> list[FolderImport]:
        """Import files that did not change since the previous poll."""
        results = []
        current: dict[Path, tuple[int, int]] = {}
        for file in pending_result_files(self.paths):
            try:
                stat = file.stat()
            except OSError:
                continue
            signature = (stat.st_size, stat.st_mtime_ns)
            if self._seen.get(file) == signature:
                with self.session_factory() as session:
                    outcome = import_result_file(session, self.paths, file)
                logger.info("Watcher: %s %s", outcome.file, outcome.status)
                results.append(outcome)
            else:
                current[file] = signature
        self._seen = current
        return results

    def _loop(self) -> None:
        while not self._stop.wait(self.interval()):
            try:
                self.poll_once()
            except Exception:
                logger.exception("Results watcher poll failed")
