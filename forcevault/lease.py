import os


class Lease:
    def __init__(self, pool, fd):
        self._pool = pool
        self._fd = fd

    def read(self, size, offset):
        return os.pread(self._fd, size, offset)

    def close(self):
        if self._fd is not None:
            self._pool.release(self._fd)
            self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
