def includes(key, start, stop):
    return (start is None or start <= key) and (stop is None or key < stop)


def check_bounds(start, stop):
    if any(bound is not None and not isinstance(bound, str) for bound in (start, stop)):
        raise TypeError('range bounds must be strings')
    if start is not None and stop is not None and stop < start:
        raise ValueError('reversed range')
