import argparse
from contextlib import ExitStack
import ctypes
import hashlib
import json
import os
from pathlib import Path
import resource
import selectors
import signal
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import zlib

from forcevault import Damaged, Review, Store, peak_to_peak


MIB = 1 << 20
LANE_SIZE = 8 * MIB
KEYS = ('p0', 'p1', 'p2', 'p3')
WATCHDOG = 30
MARKER = 'FORCEVAULT_INDEPENDENT_REVIEW_MISMATCH'


def emit(message):
    print(json.dumps(message, sort_keys=True), flush=True)


def counts(batch, lane):
    return -101 * batch - 7 * lane, 37 * batch + 11 * lane


def material(batch):
    if batch == 4:
        return {'p0': struct.pack('<hh', -999, 777), 'unconfirmed': b''}
    if batch == 5:
        return {'tail': b''}
    return {key: struct.pack('<hh', *counts(batch, lane)) * (LANE_SIZE // 4)
            for lane, key in enumerate(KEYS)}


def expected_batch(batch):
    expected = []
    for lane, key in enumerate(KEYS):
        low, high = counts(batch, lane)
        block = struct.pack('<hh', low, high) * (16 * 1024)
        digest = hashlib.sha256()
        for _ in range(LANE_SIZE // len(block)):
            digest.update(block)
        expected.append({'key': key, 'bytes': LANE_SIZE, 'sha256': digest.hexdigest(), 'peak_to_peak': high - low})
    return expected


def reading(key, raw):
    return {'key': key, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
            'peak_to_peak': peak_to_peak(raw)}


def drain(view, count):
    found = []
    while count is None or len(found) < count:
        try:
            key, raw = next(view)
        except StopIteration:
            break
        except Damaged as exc:
            found.append({'key': exc.key, 'damaged_version': exc.version})
        else:
            found.append(reading(key, raw))
            del raw
    return found


def idle_rss():
    if sys.platform.startswith('linux'):
        resident_pages = int(Path('/proc/self/statm').read_text().split()[1])
        return resident_pages * os.sysconf('SC_PAGE_SIZE')
    if sys.platform == 'darwin':
        system = ctypes.CDLL(None)
        port = ctypes.c_uint.in_dll(system, 'mach_task_self_')
        # MACH_TASK_BASIC_INFO reports resident_size as its second 64-bit field.
        info = (ctypes.c_uint32 * 12)()
        count = ctypes.c_uint(len(info))
        status = system.task_info(port, 20, info, ctypes.byref(count))
        if status or count.value != len(info):
            raise RuntimeError(f'mach task_info failed: {status}, {count.value}')
        return struct.unpack_from('=Q', info, 8)[0]
    raise RuntimeError(f'RSS measurement unavailable on {sys.platform}')


def peak_rss():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == 'darwin' else peak * 1024


def checkpoint(event, wanted):
    if event == wanted:
        emit({'gate': event})
        line = sys.stdin.readline()
        if not line or json.loads(line) != {'op': 'resume'}:
            raise RuntimeError(f'{event}: missing release')


def write_worker(root):
    store = Store(root)
    emit({'ready': 'writer', 'pid': os.getpid()})
    for line in sys.stdin:
        command = json.loads(line)
        if command['op'] == 'write':
            def hook(event):
                checkpoint(event, command.get('gate'))

            serial = store.write(material(command['batch']), hook=hook, short_after=command.get('short_after'))
            emit({'serial': serial})
        elif command['op'] == 'compact':
            emit({'segment': store.compact()})
        else:
            raise ValueError(f'unknown writer command {command!r}')


def review_worker(root):
    review = Review(root)
    emit({'ready': 'review', 'pid': os.getpid(), 'idle_rss': idle_rss()})
    views = {}
    try:
        for line in sys.stdin:
            command = json.loads(line)
            operation = command['op']
            if operation == 'open':
                name = command['name']
                if name in views:
                    raise ValueError(f'read point already open: {name}')

                def hook(event):
                    checkpoint(event, command.get('gate'))

                views[name] = review.snapshot(command.get('start'), command.get('stop'), hook=hook)
                emit({'open': name})
            elif operation == 'read':
                name = command['name']
                rows = drain(views[name], command.get('count'))
                if command.get('close', True):
                    views.pop(name).close()
                emit({'rows': rows})
            elif operation == 'rss':
                emit({'peak_rss': peak_rss()})
            else:
                raise ValueError(f'unknown review command {command!r}')
    finally:
        for view in views.values():
            view.close()


class Worker:
    def __init__(self, role, root):
        self.role = role
        argv = [sys.executable, '-B', __file__, '--worker', role, str(root)]
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, bufsize=1)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=WATCHDOG)
        finally:
            self.process.stdout.close()

    def send(self, op, **fields):
        self.process.stdin.write(json.dumps({'op': op, **fields}) + '\n')
        self.process.stdin.flush()

    def receive(self):
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            if not selector.select(WATCHDOG):
                raise TimeoutError(f'{self.role} did not respond')
            line = self.process.stdout.readline()
        if not line:
            raise RuntimeError(f'{self.role} ended before responding, status {self.process.poll()}')
        return json.loads(line)

    def call(self, op, **fields):
        self.send(op, **fields)
        return self.receive()

    def stop_at_short_write(self):
        if self.process.poll() is not None:
            raise RuntimeError('writer ended before forced stop')
        self.process.kill()
        status = self.process.wait(timeout=WATCHDOG)
        if status != -signal.SIGKILL:
            raise RuntimeError(f'writer did not exit by SIGKILL: {status}')
        return status


def ready(stack, role, root):
    worker = stack.enter_context(Worker(role, root))
    report = worker.receive()
    if report.get('ready') != role or report.get('pid') != worker.process.pid:
        raise RuntimeError(f'unexpected worker readiness: {report!r}')
    return worker, report


def require_gate(worker, name):
    event = worker.receive()
    if event != {'gate': name}:
        raise RuntimeError(f'expected {name!r} gate from {worker.role}, observed {event!r}')


def new_read(reviewer, name, **bounds):
    reviewer.call('open', name=name, **bounds)
    return reviewer.call('read', name=name)['rows']


def check(failures, name, observed, *allowed):
    match = observed in allowed
    emit({'case': name, 'observed': observed, 'match': match})
    if not match:
        failures.append(name)


def accident(root, case, failures):
    a, b, c = (expected_batch(batch) for batch in (1, 2, 3))
    with ExitStack() as stack:
        writer, _ = ready(stack, 'writer', root)
        check(failures, 'confirmed-a', writer.call('write', batch=1)['serial'], 1)
        writer.call('compact')
        reviewer, boot = ready(stack, 'review', root)
        reviewer.call('open', name='old')
        first = reviewer.call('read', name='old', count=1, close=False)['rows']
        check(failures, 'old-point-first', first, a[:1])

        if case != 'reader-retirement':
            writer.send('write', batch=2, gate='before-confirm')
            require_gate(writer, 'before-confirm')
            during = new_read(reviewer, 'during')
            check(failures, 'reader-before-confirm', during, a)
            confirmed = writer.call('resume')
        else:
            confirmed = writer.call('write', batch=2)
        check(failures, 'confirmed-b', confirmed['serial'], 2)
        if case == 'reader-before-confirm':
            return

        reviewer.send('open', name='overlap', gate='opening')
        require_gate(reviewer, 'opening')
        check(failures, 'confirmed-c', writer.call('write', batch=3)['serial'], 3)
        compacted = writer.call('compact')
        emit({'case': 'compaction-during-opening', **compacted})
        if compacted['segment'] is None:
            failures.append('compaction-during-opening')
        reviewer.call('resume')
        overlap = reviewer.call('read', name='overlap')['rows']
        check(failures, 'reader-retirement', overlap, b, c)
        if case == 'reader-retirement':
            return

        writer.send('write', batch=4, gate='short', short_after=5)
        require_gate(writer, 'short')
        termination = writer.stop_at_short_write()
        emit({'case': 'torn-batch-stop', 'writer_pid': writer.process.pid, 'worker_exit': termination})
        restarted, restarted_boot = ready(stack, 'writer', root)
        emit({'case': 'same-directory-reopen', 'writer_pid': restarted_boot['pid'], 'review_pid': boot['pid']})
        check(failures, 'cold-read', new_read(reviewer, 'cold'), c)
        continuation = reviewer.call('read', name='old')['rows']
        check(failures, 'old-point-continuation', continuation, a[1:])
        check(failures, 'resumed-serial', restarted.call('write', batch=5)['serial'], 4)
        compacted = restarted.call('compact')
        emit({'case': 'compaction-after-reopen', **compacted})
        if compacted['segment'] is None:
            failures.append('compaction-after-reopen')
        empty_sample = {'key': 'tail', 'bytes': 0, 'sha256': hashlib.sha256(b'').hexdigest(), 'peak_to_peak': None}
        check(failures, 'resumed-read', new_read(reviewer, 'resumed'), c + [empty_sample])
        idle = boot['idle_rss']
        peak = reviewer.call('rss')['peak_rss']
        increase = max(0, peak - idle)
        emit({'case': 'review-rss', 'idle_bytes': idle, 'peak_bytes': peak, 'increase_bytes': increase})
        if increase > 28 * MIB:
            failures.append('review-rss')


def legacy(root, failures):
    raw = struct.pack('<hh', -9, 12)
    digest = hashlib.sha256(raw).hexdigest()
    folder = root / 'data'
    folder.mkdir()
    (folder / 'seg-v1.raw').write_bytes(raw)
    record = {'drop': [], 'version': 7, 'add': ['seg-v1', [['old', 7, 0, len(raw), digest]]]}
    body = json.dumps(record).encode('ascii')
    (root / 'catalog.fv1').write_bytes(struct.pack('<II', len(body), zlib.crc32(body)) + body)
    old = {'key': 'old', 'bytes': 4, 'sha256': digest, 'peak_to_peak': 21}
    new = {'key': 'new', 'bytes': 0, 'sha256': hashlib.sha256(b'').hexdigest(), 'peak_to_peak': None}
    with ExitStack() as stack:
        reviewer, _ = ready(stack, 'review', root)
        check(failures, 'v1-read-before-writer', new_read(reviewer, 'old'), [old])
        writer, _ = ready(stack, 'writer', root)
        check(failures, 'v1-continued-write', writer.call('write', batch=5)['serial'], 8)
        writer.call('compact')
        check(failures, 'v1-after-compaction', new_read(reviewer, 'fresh'), [old, {**new, 'key': 'tail'}])
        check(failures, 'empty-range', new_read(reviewer, 'empty', start='old', stop='old'), [])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=('all', 'reader-before-confirm', 'reader-retirement', 'normal'), default='all')
    parser.add_argument('--worker', nargs=2, metavar=('ROLE', 'ROOT'))
    args = parser.parse_args()
    if args.worker:
        role, root = args.worker
        workers = {'writer': write_worker, 'review': review_worker}
        workers[role](Path(root))
        return 0
    failures = []
    try:
        if args.case != 'normal':
            with TemporaryDirectory(prefix='forcevault-review-') as directory:
                accident(Path(directory), args.case, failures)
        if args.case in ('all', 'normal'):
            with TemporaryDirectory(prefix='forcevault-v1-') as directory:
                legacy(Path(directory), failures)
    except Exception as exc:
        print(f'FORCEVAULT_REVIEW_EXECUTION_ERROR {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 2
    if failures:
        print(MARKER + ' ' + ','.join(failures), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
