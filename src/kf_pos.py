# Hero positions read from the replay keyframes (TempKeyFrameP1\<loop>Sync, one every 160 loops = 10 s).
# No script, no data change: the same playback the stats already use, only read more of each keyframe.
#
# A unit in a keyframe (found 2026-12-05 on the 2026-11-28 Braxis Holdout keyframes, a playback that matched the real
# game 10/10; checked against the replay tracker's position snapshots: floor(x), floor(y) equal for every hero):
#   ff ff ff ff ff ff ff ff 01 00 [t u16] [u32] [id u16][p u8][id u16][p u8] ...
#   ... at header + 73: [flags u8] 00 [p][p] [x i32][y i32][z i32]    x, y, z = world units * 4096 (x at header + 77)
#   p   = owning player (1-10 here; 11/12 the computer players are skipped)
#   id  = the unit's number (changes when a hero becomes another unit: Medivh's raven 478 -> 1012)
#   t   = stays the same for a player's hero through such forms (one value per player, 0x5600-0x5840 on that game)
#   z   = height (7.9 on the ground there, 12.9 flying)
# A player can own other units too (captured map objects: positions on the .0/.5 grid, the owner changes, the same id
# under several players). The hero is the player's own "t": the one seen in the most keyframes for that player only.
#   python kf_pos.py <folder with *Sync or positions.json.gz> [replay]   prints the tracks (+ checks them against the replay)
import re, sys, json, gzip, struct, pathlib, collections

HEAD = re.compile(rb"\xff{8}\x01\x00(..)(....)(..)([\x01-\x0a])\3\4", re.S)
Q = 4096
FILE = "positions.json.gz"


def units(b):
    """every player-owned unit in one keyframe: [p, id, t, x, y, z] (x, y, z as stored: world * 4096)"""
    out = []
    for m in HEAD.finditer(b):
        p = m.group(4)[0]
        s = m.start()
        # the position sits at a fixed place: header + 77, right after "[flags] 00 p p" (the flags byte is 01, 00, 04 …
        # by the unit's state: searching for "01 ? 00 p p" missed Abathur 22 times of 147 on 2026-12-04 Garden)
        if len(b) < s + 89 or b[s + 75] != p or b[s + 76] != p:
            continue
        x, y, z = struct.unpack_from("<iii", b, s + 77)
        if 0 < x < 300 * Q and 0 < y < 300 * Q and -8 * Q < z < 64 * Q:
            out.append([p, struct.unpack("<H", m.group(3))[0], struct.unpack("<H", m.group(1))[0], x, y, z])
    return out


def add(frames, loop, b):
    """frames: {loop: [units]} — one keyframe more (a keyframe read twice just replaces itself)"""
    try:
        frames[int(loop)] = units(b)
    except Exception:
        pass
    return frames


def hero_types(frames):
    """player -> his hero's t: seen for that player in the most keyframes, never under another player"""
    seen = collections.defaultdict(collections.Counter)
    owners = collections.defaultdict(set)
    for us in frames.values():
        for p, uid, t, *_ in us:
            seen[p][t] += 1
            owners[t].add(p)
    out = {}
    for p, c in seen.items():
        mine = [(n, t) for t, n in c.items() if owners[t] == {p}]
        if mine:
            out[p] = max(mine)[1]
    return out


def tracks(frames):
    """{"q": 4096, "loops": [...], "p": {"1": [[x, y, z, id] or null per loop], ...}} — the .hsd "pos" block"""
    ht = hero_types(frames)
    loops = sorted(frames)
    out = {"q": Q, "src": "keyframe", "loops": loops, "p": {}}
    for p in range(1, 11):
        row = []
        for lp in loops:
            hit = [u for u in frames[lp] if u[0] == p and u[2] == ht.get(p)]
            row.append([hit[0][3], hit[0][4], hit[0][5], hit[0][1]] if hit else None)
        if any(row):
            out["p"][str(p)] = row
    return out


def save(frames, folder):
    data = json.dumps({str(k): v for k, v in frames.items()}, separators=(",", ":")).encode("utf-8")
    tmp = pathlib.Path(folder) / (FILE + ".tmp")
    tmp.write_bytes(gzip.compress(data, 9, mtime=0))
    tmp.replace(pathlib.Path(folder) / FILE)


def load(folder):
    """the keyframe units kept beside a playback's records ({} when that playback had none)"""
    f = pathlib.Path(folder) / FILE
    if not f.exists():
        return {}
    return {int(k): v for k, v in json.loads(gzip.decompress(f.read_bytes()).decode("utf-8")).items()}


def check(pos, replay):
    """compare with the replay's own position snapshots (tracker, whole tiles, every 240 loops) at the loops both
    have: -> {player: [matched, compared]}, [(loop, player, ours, tracker)] for the ones that differ"""
    sys.path.insert(0, str(pathlib.Path(__file__).parent / "vendor"))
    import mpyq, protocol91756 as P
    arc = mpyq.MPQArchive(str(replay))
    hero, main, snap = {}, {}, collections.defaultdict(dict)
    for e in P.decode_replay_tracker_events(arc.read_file("replay.tracker.events")):
        t = e["_event"]
        if t.endswith("SUnitBornEvent"):
            n, pid, idx = e["m_unitTypeName"].decode(), e["m_controlPlayerId"], e["m_unitTagIndex"]
            hero.pop(idx, None)
            if n.startswith("Hero") and 1 <= pid <= 10:
                main.setdefault(pid, n)
                if main[pid] == n:
                    hero[idx] = pid
        elif t.endswith("SUnitPositionsEvent"):
            idx = e["m_firstUnitIndex"]
            it = e["m_items"]
            for i in range(0, len(it), 3):
                idx += it[i]
                if idx in hero:
                    snap[e["_gameloop"]][hero[idx]] = (it[i + 1], it[i + 2])
    score, bad = collections.defaultdict(lambda: [0, 0]), []
    for i, lp in enumerate(pos["loops"]):
        for p, (tx, ty) in snap.get(lp, {}).items():
            row = pos["p"].get(str(p))
            v = row[i] if row else None
            score[p][1] += 1
            if v and abs(v[0] / Q - tx) <= 1 and abs(v[1] / Q - ty) <= 1:
                score[p][0] += 1
            else:
                bad.append((lp, p, v and (round(v[0] / Q, 2), round(v[1] / Q, 2)), (tx, ty)))
    return dict(score), bad


if __name__ == "__main__":
    folder = pathlib.Path(sys.argv[1])
    frames = load(folder)                       # a playback's folder (kf\<time>\ or 통계 결과\원본\<game>\)
    for f in sorted(folder.glob("*Sync")):      # or a folder of keyframes
        add(frames, f.name[:10], f.read_bytes())
    pos = tracks(frames)
    print("keyframes", len(pos["loops"]), "heroes", sorted(pos["p"], key=int), "types", hero_types(frames))
    for p, row in sorted(pos["p"].items(), key=lambda kv: int(kv[0])):
        got = sum(1 for v in row if v)
        print(f"  p{p}: {got}/{len(row)}", " ".join(f"({v[0] / Q:.1f},{v[1] / Q:.1f})" if v else "-" for v in row[:8]))
    if len(sys.argv) > 2:
        score, bad = check(pos, sys.argv[2])
        print("tracker check", {p: f"{a}/{b}" for p, (a, b) in sorted(score.items())})
        for b in bad[:20]:
            print("  differs", b)
