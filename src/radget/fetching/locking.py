"""A lock file for each object, so that only one run at a time places it.

The system releases the lock however the process that holds it ends.
"""

from __future__ import annotations

import contextlib
import errno
import os
import sys
from collections.abc import Iterator
from pathlib import Path

if sys.platform == "win32":
    import msvcrt

    def _lock(descriptor: int) -> None:
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _lock(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


# the errors that mean another process holds the lock
BUSY = frozenset({errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES, errno.EDEADLK})


@contextlib.contextmanager
def held(path: Path) -> Iterator[bool]:
    """Hold the lock file at path during the block, and remove it afterwards.

    On a filesystem without locks the block runs unprotected, as there is nothing to protect it
    with.

    Args:
        path: the lock file.

    Yields:
        False when another run holds the lock, else True.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            _lock(descriptor)
        except OSError as e:
            if e.errno in BUSY:
                os.close(descriptor)
                yield False
                return
        if _is_at(descriptor, path):
            break
        # The holder removed the file between the open and the lock: open the new one.
        os.close(descriptor)
    try:
        yield True
    finally:
        # Remove the file while still holding it, so nobody locks a file that is going away.
        with contextlib.suppress(OSError):
            os.unlink(path)
        os.close(descriptor)
        # Windows removes only a closed file, and never one another run has open.
        if sys.platform == "win32":
            with contextlib.suppress(OSError):
                os.unlink(path)


def _is_at(descriptor: int, path: Path) -> bool:
    """Whether the open descriptor is still the file at path."""
    try:
        return os.path.samestat(os.fstat(descriptor), os.stat(path))
    except OSError:
        return False
