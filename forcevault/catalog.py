from .frames import Frames
from .model import Run
from .versions import latest


class Catalog:
    def __init__(self, path, *, create=True):
        self.frames = Frames(path, create=create)
        self.runs = {}
        self.version = 0
        for record in self.frames.scan():
            self._apply(record)

    def _apply(self, record):
        for name in record['drop']:
            self.runs.pop(name, None)
        if record['add'] is not None:
            run = Run.decode(record['add'])
            self.runs[run.name] = run
        self.version = max(self.version, record.get('version', 0))

    def publish(self, run=None, drop=(), *, version=None, short_after=None, hook=None):
        record = {'drop': list(drop), 'add': None if run is None else run.encode()}
        if version is not None:
            record['version'] = version
        self.frames.append(record, short_after=short_after, hook=hook)
        self._apply(record)

    def latest(self, key, exclude=None):
        return latest(self.runs.values(), key, exclude)
