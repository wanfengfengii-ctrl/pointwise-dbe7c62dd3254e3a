from pathlib import Path
from threading import RLock

from .bounds import check_bounds
from .catalog import Catalog
from .payload import Payloads
from .reader import Reader
from .snapshot import Snapshot
from .versions import selected


class Review:
    def __init__(self, directory):
        self.root = Path(directory)
        self.payloads = Payloads(self.root / 'data')

    def snapshot(self, start=None, stop=None, *, hook=None):
        check_bounds(start, stop)
        catalog = Catalog(self.root / 'catalog.fv1', create=False)
        rows = selected(catalog.runs.values(), start, stop)
        # Establish the read generation and pin every referenced payload extent
        # (open leases) before the opening gate is allowed to park.  A pause at
        # 'opening' may span writer confirmation and compaction that unlinks the
        # old segment files; the held leases keep this point reading the same
        # complete confirmed state it opened against.
        snapshot = Snapshot(Reader(catalog, self.payloads, RLock()), rows)
        try:
            if hook is not None:
                hook('opening')
        except BaseException:
            snapshot.close()
            raise
        return snapshot
