from .batch import normalize
from .runs import stage


def commit(catalog, payloads, batch, *, hook=None, short_after=None):
    items = normalize(batch)
    version = catalog.version + 1
    run = stage(payloads, 'wal', ((key, version, raw) for key, raw in items))
    catalog.publish(run, version=version, hook=hook, short_after=short_after)
    return version
