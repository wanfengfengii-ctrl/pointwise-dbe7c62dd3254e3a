import os
from threading import RLock
from .durable import sync_directory, write_all
from .lease import Lease


class Payloads:
    def __init__(self, directory, on_size=None):
        self.directory = directory
        self.on_size = on_size
        self.lock = RLock()
        self.fds = set()

    def path(self, name):
        return self.directory / (name + '.raw')

    def open(self, name):
        with self.lock:
            fd = os.open(self.path(name), os.O_RDONLY)
            self.fds.add(fd)
            return Lease(self, fd)

    def release(self, fd):
        with self.lock:
            self.fds.remove(fd)
            os.close(fd)

    def size(self):
        with self.lock:
            stats = [path.stat() for path in self.directory.iterdir() if path.is_file()]
            stats.extend(os.fstat(fd) for fd in self.fds)
            return sum({(s.st_dev, s.st_ino): s.st_size for s in stats}.values())

    def append(self, stream, raw):
        with self.lock:
            write_all(stream, raw)
            if self.on_size is not None:
                self.on_size(self.size())

    def retire(self, names):
        with self.lock:
            for name in names:
                self.path(name).unlink(missing_ok=True)
            if names:
                sync_directory(self.directory)
