from .errors import Damaged
from .runs import digest


class Reader:
    def __init__(self, catalog, payloads, lock):
        self.catalog, self.payloads, self.lock = catalog, payloads, lock

    def sources(self, ref):
        alternatives = []
        for run in self.catalog.runs.values():
            if run.name == ref.name:
                continue
            for row in run.rows:
                if (row.key, row.version, row.size, row.digest) == (ref.key, ref.version, ref.size, ref.digest):
                    alternatives.append(row)
        return (ref, *alternatives)

    def _read(self, ref, lease):
        try:
            if lease is None:
                with self.payloads.open(ref.name) as source:
                    raw = source.read(ref.size, ref.offset)
            else:
                raw = lease.read(ref.size, ref.offset)
        except FileNotFoundError:
            return None
        if len(raw) == ref.size and digest(raw) == ref.digest:
            return raw
        return None

    def read(self, ref):
        with self.lock:
            for source in self.sources(ref):
                raw = self._read(source, None)
                if raw is not None:
                    return raw
        raise Damaged(ref.key, ref.version)

    def read_leased(self, ref, sources, leases):
        for source in sources:
            lease = leases[source.name]
            if lease is not None:
                raw = self._read(source, lease)
                if raw is not None:
                    return raw
        raise Damaged(ref.key, ref.version)

    def get(self, key):
        with self.lock:
            ref = self.catalog.latest(key)
            return None if ref is None else self.read(ref)
