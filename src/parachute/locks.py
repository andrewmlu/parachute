"""Small cross-platform file-locking adapter used by background runs."""

from __future__ import annotations

import os
import time

LOCK_SH = 1
LOCK_EX = 2
LOCK_NB = 4


if os.name == "nt":
    import msvcrt

    _LOCK_BYTES = 1

    def _prepare(fd: int) -> None:
        """Give msvcrt.locking a byte to lock and reset its starting position."""
        if os.fstat(fd).st_size < _LOCK_BYTES:
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)

    def flock(fd: int, operation: int) -> None:
        """Provide the subset of fcntl.flock used by the job runner on Windows."""
        _prepare(fd)
        shared = bool(operation & LOCK_SH) and not bool(operation & LOCK_EX)
        nonblocking = bool(operation & LOCK_NB)
        mode = msvcrt.LK_NBRLCK if shared else msvcrt.LK_NBLCK
        while True:
            try:
                msvcrt.locking(fd, mode, _LOCK_BYTES)
                return
            except OSError as exc:
                if nonblocking:
                    raise BlockingIOError(exc.errno, exc.strerror) from exc
                time.sleep(0.1)

else:
    import fcntl

    LOCK_SH = fcntl.LOCK_SH
    LOCK_EX = fcntl.LOCK_EX
    LOCK_NB = fcntl.LOCK_NB

    def flock(fd: int, operation: int) -> None:
        fcntl.flock(fd, operation)
