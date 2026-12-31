"""MP4 container inspector: frame count, fps, dimensions from mp4 boxes.

Usage: py tests/mp4_inspect.py file1.mp4 [file2.mp4 ...]
Pure stdlib; reads stts (samples), mdhd (timescale), tkhd (dimensions).
"""
import struct
import sys


def find_boxes(data, kind, start=0, end=None):
    """Yield (payload_start, payload_end) of every box of a kind."""
    end = len(data) if end is None else end
    pos = start
    while pos + 8 <= end:
        size = struct.unpack(">I", data[pos:pos + 4])[0]
        name = data[pos + 4:pos + 8]
        header = 8
        if size == 1:
            size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
            header = 16
        elif size == 0:
            size = end - pos
        if name == kind:
            yield pos + header, pos + size
        pos += size


def inspect(path):
    with open(path, "rb") as fh:
        data = fh.read()
    if data[4:8] != b"ftyp":
        print(f"{path}: not an MP4")
        return
    frames = 0
    fps = 0.0
    dims = (0, 0)
    moov = list(find_boxes(data, b"moov"))
    traks = [t for ms, me in moov for t in find_boxes(data, b"trak", ms, me)]
    for s, e in traks:
        for s2, e2 in find_boxes(data, b"tkhd", s, e):
            version = data[s2]
            off = s2 + (88 if version else 76)
            w, h = struct.unpack(">II", data[off:off + 8])
            dims = (w >> 16, h >> 16)
        for s2, e2 in find_boxes(data, b"mdia", s, e):
            for s3, e3 in find_boxes(data, b"mdhd", s2, e2):
                version = data[s3]
                ts_off = s3 + 4 + (16 if version else 8)
                timescale = struct.unpack(">I", data[ts_off:ts_off + 4])[0]
                dur_off = ts_off + 4
                duration = (struct.unpack(">Q", data[dur_off:dur_off + 8])[0]
                            if version else
                            struct.unpack(">I", data[dur_off:dur_off + 4])[0])
            for s3, e3 in find_boxes(data, b"minf", s2, e2):
                for s4, e4 in find_boxes(data, b"stbl", s3, e3):
                    for s5, e5 in find_boxes(data, b"stts", s4, e4):
                        count = struct.unpack(">I", data[s5 + 4:s5 + 8])[0]
                        entries = []
                        for i in range(count):
                            n, delta = struct.unpack(
                                ">II", data[s5 + 8 + i * 8:s5 + 16 + i * 8])
                            entries.append((n, delta))
                        frames = sum(n for n, _ in entries)
                        if entries and entries[0][1]:
                            fps = timescale / entries[0][1]
                        if any(d != entries[0][1] for _, d in entries):
                            print(f"  variable deltas: {entries[:4]}...")
                    if fps and duration:
                        avg = frames * timescale / duration if frames else 0
                        print(f"  mdhd: timescale={timescale} duration={duration} "
                              f"avg_fps={avg:.4g}")
    print(f"{path}: frames={frames} fps={fps:.4g} dims={dims[0]}x{dims[1]} "
          f"size={len(data)//1024} KiB")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        inspect(arg)
