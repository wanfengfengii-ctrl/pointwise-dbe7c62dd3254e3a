from collections.abc import Mapping


def normalize(batch):
    if not isinstance(batch, Mapping) or not batch:
        raise ValueError('a batch must be a nonempty mapping')
    for key, raw in batch.items():
        if not isinstance(key, str) or not key:
            raise ValueError('keys must be nonempty strings')
        if type(raw) is not bytes or len(raw) % 2:
            raise ValueError('samples must be complete signed 16-bit counts')
    return sorted(batch.items())
