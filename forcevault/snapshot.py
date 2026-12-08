class Snapshot:
    def __init__(self, reader, rows):
        self.reader = reader
        self.leases = {}
        self.closed = False
        entries = []
        try:
            for row in rows:
                sources = reader.sources(row)
                entries.append((row, sources))
                for source in sources:
                    if source.name not in self.leases:
                        try:
                            self.leases[source.name] = reader.payloads.open(source.name)
                        except FileNotFoundError:
                            self.leases[source.name] = None
        except BaseException:
            self.close()
            raise
        self.rows = iter(entries)

    def __iter__(self):
        return self

    def __next__(self):
        if self.closed:
            raise StopIteration
        row, sources = next(self.rows)
        return row.key, self.reader.read_leased(row, sources, self.leases)

    def close(self):
        for lease in self.leases.values():
            if lease is not None:
                lease.close()
        self.leases.clear()
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
