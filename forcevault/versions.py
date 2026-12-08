from .bounds import includes


def selected(runs, start=None, stop=None):
    result = {}
    for run in runs:
        for row in run.rows:
            if not includes(row.key, start, stop):
                continue
            previous = result.get(row.key)
            if previous is None or previous.version < row.version:
                result[row.key] = row
    return tuple(result[key] for key in sorted(result))


def latest(runs, key, exclude=None):
    winner = None
    for run in runs:
        if run.name == exclude:
            continue
        for row in run.rows:
            if row.key == key and (winner is None or winner.version < row.version):
                winner = row
    return winner
