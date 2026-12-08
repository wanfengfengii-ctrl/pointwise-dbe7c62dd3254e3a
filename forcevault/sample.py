import struct


def peak_to_peak(raw):
    if not raw:
        return None
    points = (point for (point,) in struct.iter_unpack('<h', raw))
    low = high = next(points)
    for point in points:
        if point < low:
            low = point
        if point > high:
            high = point
    return high - low
