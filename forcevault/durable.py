import os


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_all(stream, raw):
    view = memoryview(raw)
    while view:
        count = stream.write(view)
        if not count:
            raise OSError('write made no progress')
        view = view[count:]
