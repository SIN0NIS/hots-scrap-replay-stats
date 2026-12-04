# Lossless read/write of Blizzard "versioned" serialized data (replay.details, initData...).
# Every value carries its own kind byte, so the tree round-trips byte-for-byte without typeinfos;
# callers edit struct fields by tag number (see protocolNNNNN.py for the tags).
import struct

ARRAY, BITBLOB, BLOB, CHOICE, OPTIONAL, STRUCT, U8, U32, U64, VINT = range(10)


class Reader:
    def __init__(self, data):
        self.d, self.i = data, 0

    def byte(self):
        b = self.d[self.i]
        self.i += 1
        return b

    def take(self, n):
        out = self.d[self.i:self.i + n]
        self.i += n
        return out

    def vint(self):
        b = self.byte()
        neg, val, bits = b & 1, (b >> 1) & 0x3F, 6
        while b & 0x80:
            b = self.byte()
            val |= (b & 0x7F) << bits
            bits += 7
        return -val if neg else val

    def node(self):
        k = self.byte()
        if k == ARRAY:
            return [ARRAY, [self.node() for _ in range(self.vint())]]
        if k == BITBLOB:
            n = self.vint()
            return [BITBLOB, n, self.take((n + 7) // 8)]
        if k == BLOB:
            return [BLOB, self.take(self.vint())]
        if k == CHOICE:
            return [CHOICE, self.vint(), self.node()]
        if k == OPTIONAL:
            return [OPTIONAL, self.node() if self.byte() else None]
        if k == STRUCT:
            return [STRUCT, [[self.vint(), self.node()] for _ in range(self.vint())]]
        if k == U8:
            return [U8, self.take(1)]
        if k == U32:
            return [U32, self.take(4)]
        if k == U64:
            return [U64, self.take(8)]
        if k == VINT:
            return [VINT, self.vint()]
        raise ValueError(f"unknown kind {k} at {self.i - 1}")


def _vint(v):
    neg = 1 if v < 0 else 0
    v = abs(v)
    out = bytearray()
    first = ((v & 0x3F) << 1) | neg
    v >>= 6
    out.append(first | (0x80 if v else 0))
    while v:
        b = v & 0x7F
        v >>= 7
        out.append(b | (0x80 if v else 0))
    return bytes(out)


def write(node):
    k = node[0]
    if k == ARRAY:
        return bytes([k]) + _vint(len(node[1])) + b"".join(write(n) for n in node[1])
    if k == BITBLOB:
        return bytes([k]) + _vint(node[1]) + node[2]
    if k == BLOB:
        return bytes([k]) + _vint(len(node[1])) + node[1]
    if k == CHOICE:
        return bytes([k]) + _vint(node[1]) + write(node[2])
    if k == OPTIONAL:
        return bytes([k, 1 if node[1] is not None else 0]) + (write(node[1]) if node[1] is not None else b"")
    if k == STRUCT:
        return bytes([k]) + _vint(len(node[1])) + b"".join(_vint(t) + write(n) for t, n in node[1])
    if k in (U8, U32, U64):
        return bytes([k]) + node[1]
    if k == VINT:
        return bytes([k]) + _vint(node[1])
    raise ValueError(k)


def parse(data):
    r = Reader(data)
    n = r.node()
    if r.i != len(data):
        raise ValueError(f"trailing bytes: {len(data) - r.i}")
    return n


def field(struct_node, tag):
    for t, n in struct_node[1]:
        if t == tag:
            return n
    return None


def set_field(struct_node, tag, value):
    for pair in struct_node[1]:
        if pair[0] == tag:
            pair[1] = value
            return
    struct_node[1].append([tag, value])


def blob(b):
    return [BLOB, b]


def array(items):
    return [ARRAY, items]


def optional(n):
    return [OPTIONAL, n]
