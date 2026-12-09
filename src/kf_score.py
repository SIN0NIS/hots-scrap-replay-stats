"""Per-player game scores in each keyframe (every 160 loops = 10 s).

The game state keeps one score record per player slot: 32 slots, slot 0 empty, slots 1..10 the players. Every slot
has an int N 96 bytes before the record and the slots are 8N+337 bytes apart: N grows with the battleground's own
score fields (Braxis Holdout N=196 -> 1905 bytes, Garden of Terror 197 -> 1913), so the first run of 32 anchors N at
that spacing is it (N tried outward from 196).
Fields are 8 bytes apart (ints; healing is fixed point x4096). Found with the ground truth runs of 2026-12-06: every
field only grows, and the hero / siege values match the end-of-game scores. The record is zeroed once the game ends
(the last keyframes), so the end of the game comes from the replay's own score screen.

scores.json.gz in a playback session: {"<loop>": {"<player>": {field: value}}}
"""
import gzip, json, struct

SLOTS = 32
FIELDS = {"hero": 0, "struct": 1, "siege": 2, "minion": 3, "creep": 4, "summon": 5, "xp": 11, "taken": 23,
          "self": -9}
HEAL = -8                           # x4096
FILE = "scores.json.gz"
_last = [196]                       # the anchor found last (same map for a whole playback)
_ok = [False]                       # _last read real scores in this playback (then a zeroed record = the game ended)


def reset():
    """a new playback (maybe another map): forget the anchor of the one before"""
    _last[0], _ok[0] = 196, False


def _chain(b, n):
    stride, pat = 8 * n + 337, n.to_bytes(4, "little")
    s, i = set(), b.find(pat)
    while i >= 0:
        s.add(i)
        i = b.find(pat, i + 1)
    for x in sorted(s):
        if x - stride not in s and all(x + stride * k in s for k in range(1, SLOTS)):
            return x + 96, stride
    return None


def locate(b, skip=()):
    """(offset of slot 0's record, bytes between slots) or None. skip: anchors N already found wrong"""
    for n in dict.fromkeys([_last[0]] + [196 + d * s for d in range(0, 60) for s in (1, -1)]):
        if n in skip:
            continue
        got = _chain(b, n)
        if got:
            return n, got
    return None


def read(b, players=range(1, 11)):
    """{player: {field: value}} or None (not found, or zeroed at the end of the game).
    A run of 32 anchors can also turn up elsewhere in the game state (found 2026-12-09: in a run of games played one
    after another, the anchor kept from the map before matched such a run on the next map, every keyframe read as
    "zeroed" and the 10 s check was lost for 13 games of 23), so a record that does not look like scores moves on to
    the next anchor instead of giving up."""
    skip = set()
    while True:
        hit = locate(b, skip)
        if hit is None:
            return None
        n, got = hit
        out = _read_at(b, got, players)
        if out is not None:
            _last[0], _ok[0] = n, True
            return out
        if n == _last[0] and _ok[0]:
            return None                 # the scores of this playback, zeroed: the end of the game
        skip.add(n)


def _read_at(b, got, players):
    if got[0] + got[1] * SLOTS > len(b):
        return None
    off, stride = got
    out = {}
    for p in players:
        base = off + stride * p
        r = {k: struct.unpack_from("<i", b, base + 8 * i)[0] for k, i in FIELDS.items()}
        r["heal"] = round(struct.unpack_from("<i", b, base + 8 * HEAL)[0] / 4096, 1)
        out[p] = r
    if not any(r["xp"] for r in out.values()):
        return None
    if any(not 0 <= r[k] < 10 ** 8 for r in out.values() for k in ("hero", "siege", "xp", "taken")):
        return None
    return out


def add(table, loop, data):
    sc = read(data)
    if sc:
        table[int(loop)] = sc


def save(table, session):
    import os, pathlib
    p = pathlib.Path(session) / FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps({str(k): v for k, v in sorted(table.items())},
                                             separators=(",", ":")).encode(), 6))
    os.replace(tmp, p)


def load(folder):
    """{loop: {player: {field: value}}} from a session or a kept game folder, {} if it has none"""
    import pathlib
    p = pathlib.Path(folder) / FILE
    if not p.exists():
        return {}
    raw = json.loads(gzip.decompress(p.read_bytes()))
    return {int(k): {int(q): r for q, r in v.items()} for k, v in raw.items()}
