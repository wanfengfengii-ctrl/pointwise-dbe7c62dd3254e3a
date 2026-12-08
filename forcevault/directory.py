from pathlib import Path
from .durable import sync_directory


class Directory:
    def __init__(self, path):
        self.root = Path(path)
        self.root.mkdir(parents=True, exist_ok=True)
        self.data = self.root / 'data'
        if not self.data.exists():
            self.data.mkdir()
            sync_directory(self.root)
        self.catalog = self.root / 'catalog.fv1'

    def cleanup(self, active):
        changed = False
        for path in self.data.glob('*.raw'):
            if path.stem not in active:
                path.unlink()
                changed = True
        if changed:
            sync_directory(self.data)
