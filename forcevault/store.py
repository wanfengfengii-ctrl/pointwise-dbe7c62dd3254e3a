from threading import Lock, RLock
from .bounds import check_bounds
from .catalog import Catalog
from .compact import compact
from .directory import Directory
from .journal import commit
from .payload import Payloads
from .reader import Reader
from .repair import repair
from .snapshot import Snapshot
from .versions import selected


class Store:
    def __init__(self, directory, *, on_size=None):
        self.directory = Directory(directory)
        self.lock = RLock()
        self.maintenance = Lock()
        self.catalog = Catalog(self.directory.catalog)
        self.directory.cleanup(self.catalog.runs)
        self.payloads = Payloads(self.directory.data, on_size)
        self.reader = Reader(self.catalog, self.payloads, self.lock)

    def write(self, batch, *, hook=None, short_after=None):
        if short_after is not None and (type(short_after) is not int or not 0 < short_after < 8):
            raise ValueError('short_after must be a proper prefix of the catalog header')
        with self.lock:
            return commit(self.catalog, self.payloads, batch, hook=hook, short_after=short_after)

    def get(self, key):
        return self.reader.get(key)

    def snapshot(self, start=None, stop=None):
        check_bounds(start, stop)
        with self.lock:
            return Snapshot(self.reader, selected(self.catalog.runs.values(), start, stop))

    def flush(self):
        return compact(self, None, None, pending_only=True)

    def compact(self, start=None, stop=None):
        check_bounds(start, stop)
        return compact(self, start, stop)

    def repair(self, segment, *, hook=None, short_after=None):
        if short_after is not None and not 0 < short_after < 8:
            raise ValueError('short_after must be a proper prefix of the catalog header')
        return repair(self, segment, hook or (lambda _: None), short_after)

    def disk_bytes(self):
        return self.payloads.size()
