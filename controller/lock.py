"""Single-controller lock: at most one process may orchestrate (start lives, restore).

Read-only dashboards (`--public`) do not take the lock and never write run state.
"""
from __future__ import annotations

import os
from pathlib import Path


class ControllerLockHeld(RuntimeError):
    pass


class ControllerLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.fh = None

    def acquire(self) -> "ControllerLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            raise ControllerLockHeld(f"another ASHES controller holds {self.path}")
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self.fh = fh
        return self

    def release(self) -> None:
        if self.fh:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            self.fh.close()
            self.fh = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
