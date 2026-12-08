import json
import struct
import zlib


HEADER = struct.Struct('<II')
LIMIT = 64 * 1024 * 1024


def encode(record):
    body = json.dumps(record, ensure_ascii=True, separators=(',', ':')).encode('ascii')
    if len(body) > LIMIT:
        raise ValueError('catalog record too large')
    return HEADER.pack(len(body), zlib.crc32(body)) + body


def decode(stream):
    header = stream.read(HEADER.size)
    if len(header) != HEADER.size:
        return None
    size, checksum = HEADER.unpack(header)
    if not 0 < size <= LIMIT:
        return None
    body = stream.read(size)
    if len(body) != size or zlib.crc32(body) != checksum:
        return None
    return json.loads(body)
