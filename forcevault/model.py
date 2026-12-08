from dataclasses import dataclass


@dataclass(frozen=True)
class Ref:
    name: str
    key: str
    version: int
    offset: int
    size: int
    digest: str

    def encode(self):
        return [self.key, self.version, self.offset, self.size, self.digest]


@dataclass(frozen=True)
class Run:
    name: str
    rows: tuple

    @property
    def pending(self):
        return self.name.startswith('wal-')

    def encode(self):
        return [self.name, [row.encode() for row in self.rows]]

    @classmethod
    def decode(cls, value):
        name, rows = value
        return cls(name, tuple(Ref(name, *row) for row in rows))
