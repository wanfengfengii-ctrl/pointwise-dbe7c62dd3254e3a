from .errors import InterruptedWrite
from .runs import stage


def repair(db, segment, hook, short_after):
    with db.maintenance:
        with db.lock:
            run = db.catalog.runs[segment]
            if run.pending:
                raise ValueError('only sorted segments may be replaced')
        replacement = stage(db.payloads, 'seg', ((r.key, r.version, db.reader.read(r)) for r in run.rows))
        hook('staged')
        with db.lock:
            try:
                db.catalog.publish(replacement, drop=(segment,), short_after=short_after)
            except InterruptedWrite:
                hook('short')
                raise
            hook('published')
            db.payloads.retire((segment,))
        return replacement.name
