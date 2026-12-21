"""Jedna blokada na ciężkie zapisy do SQLite (pobieranie z API, przeliczanie list, poranny cykl).

SQLite przyjmuje jeden zapis naraz; pobieranie dużego konta trzyma bazę minutami, więc równoległe
przeliczenie kończyło się „database is locked". Poranny cykl to osobny proces (Harmonogram zadań / systemd),
dlatego blokada jest plikowa (między procesami) + wątkowa (w obrębie serwera).
"""
from __future__ import annotations

import sys
import threading
import time

from .config import settings

BUSY_MSG = "Trwa pobieranie lub przeliczanie danych — spróbuj ponownie za kilka minut (duże konto: do ~10 min)."


class _HeavyLock:
    def __init__(self) -> None:
        self._thread = threading.Lock()
        self._fh = None

    def _lock_file(self) -> bool:
        fh = open(settings.data_dir / "heavy.lock", "a+b")  # noqa: SIM115
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def acquire(self, blocking: bool = True) -> bool:
        if not self._thread.acquire(blocking=blocking):
            return False
        while not self._lock_file():
            if not blocking:
                self._thread.release()
                return False
            time.sleep(2)
        return True

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            fh.close()
        self._thread.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


heavy_lock = _HeavyLock()
