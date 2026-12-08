import os
from . import codec
from .durable import sync_directory, write_all
from .errors import InterruptedWrite


class Frames:
    def __init__(self, path, *, create=True):
        self.path = path
        self.end = 0
        if create and not path.exists():
            with path.open('xb', buffering=0) as stream:
                os.fsync(stream.fileno())
            sync_directory(path.parent)

    def scan(self):
        records = []
        with self.path.open('rb') as stream:
            while True:
                record = codec.decode(stream)
                if record is None:
                    break
                records.append(record)
                self.end = stream.tell()
        return records

    def append(self, record, *, short_after=None, hook=None):
        frame = codec.encode(record)
        with self.path.open('r+b', buffering=0) as stream:
            stream.seek(self.end)
            stream.truncate()
            if short_after is not None:
                write_all(stream, frame[:short_after])
                os.fsync(stream.fileno())
                if hook is not None:
                    hook('short')
                raise InterruptedWrite('catalog record interrupted')
            # The before-confirm gate is the read/write handoff boundary:
            # while the hook is parked the batch is still unconfirmed, so its
            # record must not yet be present in the catalog log that independent
            # reviewers scan.  Once the gate releases, the complete frame is
            # appended and fsynced, publishing the whole batch atomically.
            if hook is not None:
                hook('before-confirm')
            write_all(stream, frame)
            os.fsync(stream.fileno())
        self.end += len(frame)
