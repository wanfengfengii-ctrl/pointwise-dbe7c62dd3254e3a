import hashlib
import os
import uuid
from .durable import sync_directory
from .model import Ref, Run


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def stage(payloads, kind, rows):
    name = kind + '-' + uuid.uuid4().hex
    refs = []
    path = payloads.path(name)
    try:
        with path.open('xb', buffering=0) as stream:
            for key, version, raw in rows:
                refs.append(Ref(name, key, version, stream.tell(), len(raw), digest(raw)))
                payloads.append(stream, raw)
            os.fsync(stream.fileno())
        sync_directory(payloads.directory)
    except BaseException:
        payloads.retire((name,))
        raise
    return Run(name, tuple(refs))
