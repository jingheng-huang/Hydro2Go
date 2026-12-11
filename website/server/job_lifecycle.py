"""Cross-process lock between the cleanup and the retry of a finished job.

Lock files live next to the database; acquisition is non-blocking."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from typing import Iterator
from server import core


@contextmanager
def job_lifecycle_lock(job_id: str, database_path: Path | None = None) -> Iterator[bool]:
    database = Path(database_path if database_path is not None else core.DB_PATH).resolve()
    namespace = hashlib.sha256((str(database) + '\0' + str(job_id)).encode()).hexdigest()
    folder = database.parent / '.job_lifecycle_locks'
    folder.mkdir(parents=True, exist_ok=True)
    acquired = False
    with (folder / (namespace + '.lock')).open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b'\0'); handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except (BlockingIOError, OSError):
            # Permission/I/O failures also fail closed; never clear without a lock.
            pass
        try:
            yield acquired
        finally:
            if acquired:
                if os.name == 'nt':
                    import msvcrt
                    handle.seek(0); msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def has_unconfirmed_local_build(metadata: dict) -> bool:
    if metadata.get('build_process'):
        return True
    orphan = metadata.get('orphan_build_process')
    if not orphan:
        return False
    if not isinstance(orphan, dict):
        return True
    result = orphan.get('last_stop_result')
    return not isinstance(result, str) or result not in {'none', 'not_running', 'stopped', 'killed'}
