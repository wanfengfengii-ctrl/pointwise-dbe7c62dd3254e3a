import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
import os
from pathlib import Path
import random
import selectors
import signal
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event

from forcevault import Damaged, InterruptedWrite, Store, peak_to_peak


MIB = 1 << 20
MARKER = 'FORCEVAULT_REPLACEMENT_READBACK_MISMATCH'
WATCHDOG = 20


def tape(lo, hi, length):
    return struct.pack('<hh', lo, hi) * (length // 4)


def samples(unit):
    rng = random.Random(9173)
    a, r, h, z, x = [tape(rng.randint(-400, -40), rng.randint(40, 400), size) for size in
                     (unit, unit, 2 * unit, 2 * unit, 2 * unit)]
    return a, tape(-3, 7, 2 * unit), r, h, tape(20, 21, 2 * unit), z, x


def damage(root, name, offset):
    with (root / 'data' / (name + '.raw')).open('r+b', buffering=0) as stream:
        stream.seek(offset)
        byte = stream.read(1)
        if len(byte) != 1:
            raise RuntimeError('fault offset is outside the fixture tape')
        stream.seek(offset)
        if stream.write(bytes([byte[0] ^ 1])) != 1:
            raise RuntimeError('fault write did not complete')
        os.fsync(stream.fileno())


def seed(root, unit, views=0, *, on_size=None):
    a, m, r, h, newer, z, x = samples(unit)
    db = Store(root, on_size=on_size)
    db.write({'a': a, 'm': m, 'r': r})
    target = db.flush()
    db.write({'h': h})
    donor = db.compact('h', 'n')
    old = [db.snapshot('a', 's') for _ in range(views)]
    db.write({'m': newer, 'z': z})
    db.flush()
    damage(root, target, unit)
    return db, target, donor, old, {'a': a, 'm': newer, 'r': r, 'h': h, 'z': z, 'x': x}


def describe(raw):
    if raw is None:
        return None
    return {'bytes': len(raw), 'first': [v for (v,) in struct.iter_unpack('<h', raw[:4])],
            'peak_to_peak': peak_to_peak(raw)}


def collect(view):
    try:
        return dict(view)
    except Damaged as exc:
        return {'damaged': [exc.key, exc.version]}


def interleave(db, target, views, current, hook, staged, resume):
    def write_and_read():
        confirmed = db.write({'x': current['x']})
        with db.snapshot() as fresh:
            observed = collect(fresh)
        return confirmed, observed, collect(views[0])

    with ThreadPoolExecutor(max_workers=2) as pool:
        replacement = pool.submit(db.repair, target, hook=hook)
        blocked = False
        try:
            if not staged.wait(WATCHDOG):
                replacement.result(timeout=WATCHDOG)
                raise RuntimeError('replacement did not reach staged gate')
            during = pool.submit(write_and_read)
            try:
                confirmed, fresh, continued = during.result(timeout=WATCHDOG)
            except TimeoutError:
                blocked = True
        finally:
            resume.set()
        replacement.result(timeout=WATCHDOG)
        if blocked:
            confirmed, fresh, continued = during.result(timeout=WATCHDOG)
    return confirmed, blocked, fresh, continued


def live(root):
    unit = 4 * MIB
    peak = 0
    measuring = False

    def count(size):
        nonlocal peak
        if measuring:
            peak = max(peak, size)

    db, target, _, views, current = seed(root, unit, views=3, on_size=count)
    peak = starting = db.disk_bytes()
    measuring = True
    staged, resume = Event(), Event()

    def hook(event):
        if event == 'staged':
            staged.set()
            if not resume.wait(3 * WATCHDOG):
                raise RuntimeError('replacement gate timed out')

    try:
        with db.payloads.open(target) as failed_extent:
            failed_byte = failed_extent.read(1, unit)
            first = next(views[0])
            confirmed, blocked, fresh, continued = interleave(db, target, views, current, hook, staged, resume)
            unchanged = failed_extent.read(1, unit) == failed_byte
        measuring = False
        replaced = collect(views[1])
        db.compact()
        settled = collect(views[2])
        old_m = samples(unit)[1]
        expected = {'a': current['a'], 'm': old_m, 'r': current['r'], 'h': current['h']}
        report = {'case': 'live-replacement', 'starting_bytes': starting, 'peak_bytes': peak,
                  'paused_confirmed': None if blocked else confirmed, 'old_first_key': first[0], 'failed_extent_unchanged': unchanged,
                  'continued_m': describe(continued.get('m')), 'new_m': describe(fresh.get('m')),
                  'replaced_m': describe(replaced.get('m')), 'settled_m': describe(settled.get('m')),
                  'old_reads': [list(result) for result in (continued, replaced, settled)]}
        print(json.dumps(report, sort_keys=True), flush=True)
        tail = {key: raw for key, raw in expected.items() if key != 'a'}
        return (unchanged and not blocked and starting == 48 * MIB and peak <= 72 * MIB and first == ('a', current['a'])
                and fresh == current and list(fresh) == sorted(current)
                and continued == tail and list(continued) == sorted(tail)
                and replaced == settled == expected and list(replaced) == list(settled) == sorted(expected))
    finally:
        for view in views:
            view.close()


def unavailable(root):
    unit = 16
    db, _, donor, views, current = seed(root, unit, views=1)
    damage(root, donor, 2 * unit)
    with views[0] as old:
        first = next(old)
        second = next(old)
        try:
            key, raw = next(old)
            missing = None
            observed = [key, describe(raw)]
        except Damaged as exc:
            missing = [exc.key, exc.version]
            observed = None
        last = next(old)
    print(json.dumps({'case': 'no-valid-source', 'damaged': missing, 'unexpected_row': observed,
                      'adjacent': [first[0], second[0], last[0]], 'current_m': describe(db.get('m'))}), flush=True)
    return (missing == ['m', 1] and first == ('a', current['a']) and second == ('h', current['h'])
            and last == ('r', current['r']) and db.get('m') == current['m'])


def child(root, target, mode):
    db = Store(root)

    def hook(event):
        if event == 'staged':
            db.write({'x': samples(16)[-1]})
        if event == mode:
            print('AT ' + event, flush=True)
            Event().wait(3 * WATCHDOG)
            raise RuntimeError('parent did not stop the worker')

    db.repair(target, hook=hook, short_after=5 if mode == 'short' else None)
    raise RuntimeError('worker returned without stopping at its fault boundary')


def stop_worker(root, target, mode):
    argv = [sys.executable, '-B', __file__, '--worker', str(root), target, mode]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as worker:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(worker.stdout, selectors.EVENT_READ)
                if not selector.select(WATCHDOG):
                    raise RuntimeError('worker did not report its fault boundary')
                message = worker.stdout.readline().strip()
            if message != 'AT ' + mode or worker.poll() is not None:
                raise RuntimeError(f'worker missed fault boundary {mode!r}, observed {message!r}')
            worker.kill()
            worker.communicate(timeout=WATCHDOG)
            if worker.returncode != -signal.SIGKILL:
                raise RuntimeError(f'worker did not terminate by SIGKILL: {worker.returncode}')
            return worker.returncode
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=WATCHDOG)


def cold(root, mode):
    _, target, _, _, expected = seed(root, 16)
    termination = stop_worker(root, target, mode)
    reopened = Store(root)
    with reopened.snapshot() as view:
        found = collect(view)
    serial = reopened.write({'after': b''})
    reopened.compact()
    again = Store(root)
    with again.snapshot() as view:
        continued = collect(view)
    print(json.dumps({'case': mode, 'worker_exit': termination, 'reopened_keys': list(found),
                      'reopened_r': describe(found.get('r')), 'reopened_x': describe(found.get('x')),
                      'continued_keys': list(continued), 'next_confirmed': serial}), flush=True)
    return (found == expected and list(found) == sorted(expected) and continued == dict(expected, after=b''))


def run(case='all'):
    scenarios = {'live-replacement': live, 'unavailable': unavailable,
                 'short': lambda root: cold(root, 'short'), 'published': lambda root: cold(root, 'published')}
    failures = []
    for name in scenarios if case == 'all' else [case]:
        with TemporaryDirectory(prefix='forcevault-') as directory:
            if not scenarios[name](Path(directory)):
                failures.append(name)
    if failures:
        print(MARKER + ' ' + ','.join(failures), flush=True)
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=('all', 'live-replacement', 'unavailable', 'short', 'published'), default='all')
    parser.add_argument('--worker', nargs=3, metavar=('ROOT', 'SEGMENT', 'MODE'))
    args = parser.parse_args()
    if args.worker:
        root, target, mode = args.worker
        child(Path(root), target, mode)
    try:
        return run(args.case)
    except (OSError, RuntimeError, TimeoutError) as exc:
        if isinstance(exc, Damaged):
            print(MARKER + f' unexpected damaged sample {exc.key!r} at {exc.version}', flush=True)
            return 1
        print(f'FORCEVAULT_EXECUTION_ERROR {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
