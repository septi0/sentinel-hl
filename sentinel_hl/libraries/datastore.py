import os
import dbm
import glob
import fcntl
import errno
import shelve
import logging
from contextlib import contextmanager
from typing import Any, Generator

class Datastore:
    def __init__(self, filename: str):
        self._filename = filename

    def get(self, key: str, default: Any = None) -> Any:
        with self._open() as db:
            if key not in db:
                return default

            return dict(db[key])

    def set(self, key: str, value: Any) -> None:
        # best effort: a failed write must not stop a shutdown
        try:
            with self._open() as db:
                db[key] = value
        except dbm.error as e:
            logging.error(f'Failed to save "{key}" to datastore {self._filename}: {e}')

    @contextmanager
    def _open(self) -> Generator[shelve.Shelf, None, None]:
        # dbm backends do not support concurrent access, so processes take turns via an exclusive file lock
        with open(f'{self._filename}.lock', 'a') as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)

            try:
                db = shelve.open(self._filename)
            except dbm.error as e:
                # missing permissions or a read-only filesystem aren't damage
                if getattr(e, 'errno', None) in (errno.EACCES, errno.EPERM, errno.EROFS):
                    raise

                # a damaged file would stop every start
                logging.error(f'Datastore {self._filename} is damaged ({e}), moving it aside and starting empty')

                for path in glob.glob(glob.escape(self._filename) + '*'):
                    if not path.endswith(('.corrupt', '.lock')):
                        os.replace(path, path + '.corrupt')

                db = shelve.open(self._filename)

            with db:
                yield db
