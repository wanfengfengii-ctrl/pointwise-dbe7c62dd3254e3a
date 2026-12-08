from .bounds import includes
from .runs import stage
from .versions import selected


def compact(db, start, stop, *, pending_only=False):
    with db.maintenance:
        with db.lock:
            runs = tuple(run for run in db.catalog.runs.values() if not pending_only or run.pending)
            rows = selected(runs, start, stop)
            drop = [run.name for run in runs if all(includes(r.key, start, stop) for r in run.rows)]
        if not rows:
            return None
        replacement = stage(db.payloads, 'seg', ((r.key, r.version, db.reader.read(r)) for r in rows))
        with db.lock:
            db.catalog.publish(replacement, drop)
            db.payloads.retire(drop)
        return replacement.name
