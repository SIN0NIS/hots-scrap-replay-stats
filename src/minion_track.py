# Lane minion tracks from the replay alone (no playback, no script): the tracker has every minion's birth and death
# (game loop, whole-tile x y) and, every 240 loops, a whole-tile position of some units.
# A copy that reads minion positions in the game can't be made: one script object more (a single region, made once)
# already plays another game (drift tests 2026-12-11, scratchpad mt/: A1s / A1v), and every position function makes one.
# So the path between birth and death is modelled:
#   "walk"  the minion walks from its birth toward its death place at SPEED tiles/s, then stays there until it dies
#           (minions walk the lane, meet the enemy wave, fight and die about where they stopped)
#   "line"  straight line, birth -> death, evenly in time (for comparison)
#   "wave"  (chosen) minions born together move together: every member's birth, snapshots (240 loops), kills (the
#           killer stood near the victim) and death are known places of the whole wave; time-linear between them
#   python minion_track.py <replay> [--check]     --check: the models against the tracker's own snapshots (leave one out)
import re, struct, json, gzip, sys, math, pathlib, collections

HERE = pathlib.Path(__file__).parent
MINIONS = ("FootmanMinion", "RangedMinion", "WizardMinion", "CatapultMinion")
SPEED = 2.6
KILLS = True         # use the places of its kills as known points          # tiles per second of game loop time (16 loops); fitted by --check


def read(replay, want=None):
    """{(index, recycle): {"type", "p", "born": (loop, x, y), "died": (loop, x, y) or None, "snaps": [(loop, x, y)]}}
    want(type name, owner) picks the units (default: the lane minions)"""
    sys.path.insert(0, str(HERE / "vendor"))
    import mpyq, protocol91756 as P
    cur, out = {}, {}
    for e in P.decode_replay_tracker_events(mpyq.MPQArchive(str(replay)).read_file("replay.tracker.events")):
        t = e["_event"]
        if t.endswith("SUnitBornEvent"):
            idx, n = e["m_unitTagIndex"], e["m_unitTypeName"].decode()
            cur[idx] = None
            if (want(n, e["m_controlPlayerId"]) if want else n in MINIONS):
                k = (idx, e["m_unitTagRecycle"])
                cur[idx] = k
                out[k] = {"type": n, "p": e["m_controlPlayerId"], "born": (e["_gameloop"], e["m_x"], e["m_y"]),
                          "died": None, "snaps": [], "kills": []}
        elif t.endswith("SUnitDiedEvent"):
            k = cur.pop(e["m_unitTagIndex"], None)
            if k:
                out[k]["died"] = (e["_gameloop"], e["m_x"], e["m_y"])
            # the killer was there too (melee next to it, ranged a few tiles off): one more known point for it
            kk = (e.get("m_killerUnitTagIndex"), e.get("m_killerUnitTagRecycle"))
            if kk in out and out[kk]["died"] is None:
                out[kk]["kills"].append((e["_gameloop"], e["m_x"], e["m_y"]))
        elif t.endswith("SUnitPositionsEvent"):
            idx, it = e["m_firstUnitIndex"], e["m_items"]
            for i in range(0, len(it), 3):
                idx += it[i]
                k = cur.get(idx)
                if k:
                    out[k]["snaps"].append((e["_gameloop"], it[i + 1], it[i + 2]))
    return out


def at(m, loop, model="walk", speed=SPEED, use_snaps=True):
    """(x, y) of minion m at loop (None outside its life). Known points: birth, snapshots, death."""
    pts = [m["born"]] + (sorted(m["snaps"] + (m.get("kills") if KILLS else [])) if use_snaps else []) + ([m["died"]] if m["died"] else [])
    if loop < pts[0][0] or (m["died"] and loop > m["died"][0]):
        return None
    for (l0, x0, y0), (l1, x1, y1) in zip(pts, pts[1:]):
        if l0 <= loop <= l1:
            if l1 == l0:
                return x1, y1
            if model == "line":
                f = (loop - l0) / (l1 - l0)
            else:
                d = math.hypot(x1 - x0, y1 - y0)
                walk = d / speed * 16          # loops needed to walk there
                f = 1.0 if walk <= 0 else min(1.0, (loop - l0) / walk) if walk < (l1 - l0) else (loop - l0) / (l1 - l0)
            return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
    return pts[-1][1:]                          # alive at the end: last known place


def lanes(ms):
    """lane paths learnt from the game itself: births grouped by spawn place (one per team and lane); a lane = a spawn
    of team 1 + the spawn of team 2 whose minions die closest to its own; path = every birth, snapshot and death of
    both, binned along the spawn-to-spawn axis (median of each bin) -> {spawn key: polyline from that spawn}"""
    spawn = collections.defaultdict(list)
    for k, m in ms.items():
        b = m["born"]
        key = (m["p"], round(b[1] / 8), round(b[2] / 8))
        spawn[key].append(k)
    # merge keys of a few tiles apart (the same spawn)
    keys = sorted(spawn, key=lambda k: -len(spawn[k]))
    main = []
    for k in keys:
        hit = next((g for g in main if g[0] == k[0] and abs(g[1] - k[1]) <= 1 and abs(g[2] - k[2]) <= 1), None)
        if hit:
            spawn[hit] += spawn.pop(k)
        else:
            main.append(k)
    main = [k for k in main if len(spawn[k]) >= 6]
    pos = lambda k: (sum(ms[i]["born"][1] for i in spawn[k]) / len(spawn[k]), sum(ms[i]["born"][2] for i in spawn[k]) / len(spawn[k]))
    deaths = lambda k: [ms[i]["died"][1:] for i in spawn[k] if ms[i]["died"]]
    owners = sorted({k[0] for k in main})
    paths = {}
    if len(owners) != 2:
        return {}, {}
    A = [k for k in main if k[0] == owners[0]]
    B = [k for k in main if k[0] == owners[1]]
    for a in A:
        da = deaths(a)
        if not da or not B:
            continue
        cost = lambda b_: sum(min(math.hypot(x - u, y - v) for u, v in deaths(b_)) for x, y in da) / len(da) if deaths(b_) else 1e9
        b = min(B, key=cost)
        (ax, ay), (bx, by) = pos(a), pos(b)
        L = math.hypot(bx - ax, by - ay) or 1
        ux, uy = (bx - ax) / L, (by - ay) / L
        pts = []
        for i in spawn[a] + spawn[b]:
            m = ms[i]
            for q in [m["born"]] + m["snaps"] + ([m["died"]] if m["died"] else []):
                t = (q[1] - ax) * ux + (q[2] - ay) * uy
                o = -(q[1] - ax) * uy + (q[2] - ay) * ux
                pts.append((t, o))
        n = 24
        bins = collections.defaultdict(list)
        for t, o in pts:
            if -2 <= t <= L + 2:
                bins[min(n - 1, max(0, int(t / L * n)))].append(o)
        poly = [(0.0, 0.0)]
        for j in range(n):
            if bins[j]:
                os_ = sorted(bins[j])
                poly.append(((j + 0.5) / n * L, os_[len(os_) // 2]))
        poly.append((L, 0.0))
        world = [(ax + t * ux - o * uy, ay + t * uy + o * ux) for t, o in poly]
        paths[a] = world
        paths[b] = world[::-1]
    lane_of = {i: k for k, v in spawn.items() if k in paths for i in v}
    return paths, lane_of


def along(poly):
    """cumulative length at each vertex"""
    c = [0.0]
    for (x0, y0), (x1, y1) in zip(poly, poly[1:]):
        c.append(c[-1] + math.hypot(x1 - x0, y1 - y0))
    return c


def point_at(poly, cum, s):
    s = max(0.0, min(cum[-1], s))
    for j in range(1, len(poly)):
        if s <= cum[j]:
            f = (s - cum[j - 1]) / ((cum[j] - cum[j - 1]) or 1)
            return poly[j - 1][0] + (poly[j][0] - poly[j - 1][0]) * f, poly[j - 1][1] + (poly[j][1] - poly[j - 1][1]) * f
    return poly[-1]


def project(poly, cum, x, y):
    """arc length of the closest point of the path to (x, y), and the distance to it"""
    best = (1e9, 0.0)
    for j in range(1, len(poly)):
        (x0, y0), (x1, y1) = poly[j - 1], poly[j]
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy or 1
        f = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
        px, py = x0 + dx * f, y0 + dy * f
        d = math.hypot(x - px, y - py)
        if d < best[0]:
            best = (d, cum[j - 1] + f * math.sqrt(L2))
    return best[1], best[0]


def at_lane(m, loop, poly, speed=SPEED, use_snaps=True):
    """"lane": walk the lane path from the last known point toward the next one at speed, then stand there"""
    pts = [m["born"]] + (sorted(m["snaps"] + (m.get("kills") if KILLS else [])) if use_snaps else []) + ([m["died"]] if m["died"] else [])
    if loop < pts[0][0] or (m["died"] and loop > m["died"][0]):
        return None
    cum = along(poly)
    for (l0, x0, y0), (l1, x1, y1) in zip(pts, pts[1:]):
        if l0 <= loop <= l1:
            s0, d0 = project(poly, cum, x0, y0)
            s1, d1 = project(poly, cum, x1, y1)
            if d0 > 6 or d1 > 6 or s1 < s0:      # off the lane (chasing, pushed back): straight walk
                return at({"born": (l0, x0, y0), "snaps": [], "died": (l1, x1, y1)}, loop, "walk", speed, False)
            s = min(s1, s0 + speed * (loop - l0) / 16)
            if s1 - s0 > speed * (l1 - l0) / 16:   # can't get there walking: spread evenly
                s = s0 + (s1 - s0) * (loop - l0) / ((l1 - l0) or 1)
            px, py = point_at(poly, cum, s)
            # pull from the lane centre toward the known end points' own offsets
            f = (s - s0) / ((s1 - s0) or 1)
            ox0, oy0 = (lambda q: (x0 - q[0], y0 - q[1]))(point_at(poly, cum, s0))
            ox1, oy1 = (lambda q: (x1 - q[0], y1 - q[1]))(point_at(poly, cum, s1))
            return px + ox0 + (ox1 - ox0) * f, py + oy0 + (oy1 - oy0) * f
    return pts[-1][1:]


def waves(ms):
    """minions born together (same owner, spawn within 6 tiles, within 3 s) walk and fight together: every member's
    birth, snapshots, kills and death are known places of the whole wave -> {minion key: wave id}, {wave id: [keys]}"""
    order = sorted(ms, key=lambda k: ms[k]["born"][0])
    wid, groups = {}, collections.defaultdict(list)
    for k in order:
        l, x, y = ms[k]["born"]
        hit = None
        for w in range(len(groups) - 1, max(-1, len(groups) - 40), -1):
            f = ms[groups[w][0]]
            if f["p"] == ms[k]["p"] and l - f["born"][0] <= 48 and math.hypot(f["born"][1] - x, f["born"][2] - y) <= 6:
                hit = w
                break
        if hit is None:
            hit = len(groups)
        wid[k] = hit
        groups[hit].append(k)
    return wid, groups


def at_wave(ms, groups, wid, k, loop, skip=None, speed=None):
    """position of minion k at loop from its wave's known places (time-linear between them, until its own death)"""
    m = ms[k]
    if loop < m["born"][0] or (m["died"] and loop > m["died"][0]):
        return None
    pts = []
    for j in groups[wid[k]]:
        o = ms[j]
        pts += ([o["born"]] if j == k else []) + o["snaps"] + o["kills"] + ([o["died"]] if o["died"] else [])
    pts = [q for q in pts if q[0] >= m["born"][0]]     # its own birth first (the others' make it zigzag at the spawn)
    if m["died"]:
        pts = [q for q in pts if q[0] <= m["died"][0]] + [m["died"]]
    pts = sorted(q for q in pts if q != skip)
    before = [q for q in pts if q[0] <= loop]
    after = [q for q in pts if q[0] >= loop]
    if not before:
        return None
    a = before[-1]
    # several places at the same loop (a fight): their mean
    a = [sum(v) / len(v) for v in zip(*[q for q in before if q[0] == a[0]])]
    if not after:
        return a[1], a[2]
    b = after[0]
    b = [sum(v) / len(v) for v in zip(*[q for q in after if q[0] == b[0]])]
    if b[0] == a[0]:
        return b[1], b[2]
    f = (loop - a[0]) / (b[0] - a[0])
    if speed:      # walk there at speed, then wait (when there is time to spare)
        walk = math.hypot(b[1] - a[1], b[2] - a[2]) / speed * 16
        if walk < b[0] - a[0]:
            f = min(1.0, (loop - a[0]) / walk) if walk > 0 else 1.0
    return a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f


def tracks(replay, step=8):
    """{"<index>.<recycle>": {"type", "p", "born": [loop, x, y], "died": [loop, x, y] or None, "path": [[loop, x, y], ...]}}
    every step loops (8 = half a second), x y in tenths of a tile; the "wave" model (median 2.6 tiles off the
    tracker's own snapshots, 90 % within 5 tiles, 6 games on 5 maps, 2026-12-11)"""
    ms = read(replay)
    wid, groups = waves(ms)
    out = {}
    for k, m in ms.items():
        end = m["died"][0] if m["died"] else max([m["born"][0]] + [q[0] for q in m["snaps"] + m["kills"]])
        path = []
        for lp in list(range(m["born"][0], end, step)) + [end]:
            p = at_wave(ms, groups, wid, k, lp)
            if p:
                path.append([lp, round(p[0] * 10), round(p[1] * 10)])
        out[f"{k[0]}.{k[1]}"] = {"type": m["type"], "p": m["p"], "born": list(m["born"]),
                                 "died": list(m["died"]) if m["died"] else None, "path": path}
    return out


def check(ms, speed=SPEED):
    """leave each snapshot out, predict it from the rest -> {model: [errors in tiles]}"""
    out = collections.defaultdict(list)
    global LANE, k_of
    LANE = lanes(ms)
    global WV
    WV = waves(ms)
    k_of = {id(m): k for k, m in ms.items()}
    for m in ms.values():
        for s in m["snaps"]:
            if not m["died"]:
                continue
            mm = dict(m, snaps=[x for x in m["snaps"] if x != s])
            for model in ("line", "walk"):
                p = at(mm, s[0], model, speed)
                if p:
                    out[model].append(math.hypot(p[0] - s[1], p[1] - s[2]))
            p = at_wave(ms, WV[1], WV[0], k_of[id(m)], s[0], skip=s)
            if p:
                out["wave"].append(math.hypot(p[0] - s[1], p[1] - s[2]))
            p = at_wave(ms, WV[1], WV[0], k_of[id(m)], s[0], skip=s, speed=speed)
            if p:
                out["wave+walk"].append(math.hypot(p[0] - s[1], p[1] - s[2]))
            if LANE[1].get(k_of[id(m)]) in LANE[0]:
                p = at_lane(mm, s[0], LANE[0][LANE[1][k_of[id(m)]]], speed)
                if p:
                    out["lane"].append(math.hypot(p[0] - s[1], p[1] - s[2]))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ms = read(sys.argv[1])
    died = [m for m in ms.values() if m["died"]]
    print(len(ms), "minions,", len(died), "died,", sum(len(m["snaps"]) for m in ms.values()), "snapshots")
    if "--check" in sys.argv:
        q = lambda v, f: sorted(v)[int(len(v) * f)] if v else None
        for kl, sp in ((False, 2.6), (False, 3.0), (True, 2.3), (True, 2.6), (True, 3.0)):
            KILLS = kl
            print("kills" if kl else "no kills", end=" ")
            e = check(ms, sp)
            print(f"speed {sp}: " + "  ".join(f"{k} n={len(v)} median {q(v, .5):.2f} p90 {q(v, .9):.2f}" for k, v in e.items()))


# ---- the .hsd block for the 2D view (2026-12-11) -------------------------------------------------------------------
KF_FILE = "units.json.gz"           # keyframe unit positions kept beside a playback (donut_app Collector, units2)
REC = re.compile(rb"(..)(..)(....)(..)([\x00-\x0f])\4\5", re.S)


def kf_units(b):
    """one keyframe -> {"index.recycle": [owner, x, y]} (x, y: world * 4096). Every unit record of the keyframe:
    [recycle u16][tracker index * 64 u16][4][type id u16][owner][type id u16][owner] ... owner owner at +67, x y z
    int32 at +69 (found 2026-12-11: all alive minions, snapshots exact)"""
    out = {}
    for m in REC.finditer(b):
        s = m.start()
        p = m.group(5)[0]
        if len(b) < s + 81 or b[s + 67] != p or b[s + 68] != p:
            continue
        x, y, z = struct.unpack_from("<iii", b, s + 69)
        if not (0 < x < 300 * 4096 and 0 < y < 300 * 4096 and -8 * 4096 < z < 64 * 4096):
            continue
        rc, t = struct.unpack("<HH", m.group(1) + m.group(2))
        if t & 63:
            continue
        out[f"{t >> 6}.{rc}"] = [p, x, y]
    return out


def kf_load(folder):
    try:
        f = pathlib.Path(folder) / KF_FILE
        return {int(k): v for k, v in json.loads(gzip.decompress(f.read_bytes())).items()} if f.exists() else {}
    except (OSError, ValueError):
        return {}


def kf_save(frames, folder):
    tmp = pathlib.Path(folder) / (KF_FILE + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps({str(k): v for k, v in frames.items()}, separators=(",", ":")).encode(), 9, mtime=0))
    tmp.replace(pathlib.Path(folder) / KF_FILE)


def _want(n, owner):
    return n in MINIONS or n.startswith("Merc") and "Dummy" not in n and owner in (0, 11, 12, 15)


def export(replay, folder=None, gates=0):
    """{"v": 1, "q": 10, "types": [...], "u": [[type, side, born loop, died loop or -1, loop0, x0, y0, dloop, x, y, ...]]}
    every lane minion and mercenary: its exact places (birth and death: the tracker's tile, the 10 s keyframes when the
    playback kept them: the game's own value) and what its wave mates add where it has none for 5 s; the viewer draws
    a straight line between them. x, y * 10; loops are game loops."""
    ms = read(replay, _want)
    frames = kf_load(folder) if folder else {}
    for lp, us in frames.items():
        for key, (p, x, y) in us.items():
            a, b = key.split(".")
            k = (int(a), int(b))
            if k in ms:
                ms[k].setdefault("kf", []).append((lp, x / 4096 - 0.5, y / 4096 - 0.5))   # -0.5: tracker tiles get +0.5 below
    lane = {k: m for k, m in ms.items() if m["type"] in MINIONS}
    wid, groups = waves(lane)
    types, ti, out = [], {}, []
    for k, m in ms.items():
        died = m["died"]
        melee = m["type"] in ("FootmanMinion",)
        # hard: its own places (birth, death, the tracker's snapshots, the keyframes); soft: where it killed something
        # (the victim's tile: right for melee, up to 6 tiles off for ranged) and its wave mates' places
        hard = [m["born"]] + m["snaps"] + m.get("kf", []) + ([died] if died else [])
        soft = list(m["kills"]) if melee else []
        live = lambda l: l >= m["born"][0] and (not died or l <= died[0])
        own = sorted((l, x + 0.5, y + 0.5, 1) for l, x, y in hard if live(l)) + \
            [(l, x + 0.5, y + 0.5, 0) for l, x, y in soft if live(l)]
        own.sort()
        if k in wid:
            extra = []
            for j in groups[wid[k]]:
                if j == k:
                    continue
                o = ms[j]
                for l, x, y in o["snaps"] + o["kills"] + o.get("kf", []) + ([o["died"]] if o["died"] else []):
                    if m["born"][0] < l < (died[0] if died else 1 << 30) and min(abs(l - q[0]) for q in own) > 80:
                        extra.append((l, x + 0.5, y + 0.5, 0))
            own = sorted(own + extra)
        # a soft place that would make it run faster than any minion walks (5 tiles/s) is someone else's: drop it
        while True:
            drop = None
            for i, q in enumerate(own):
                if q[3]:
                    continue
                for j in (i - 1, i + 1):
                    if 0 <= j < len(own):
                        r = own[j]
                        if math.hypot(q[1] - r[1], q[2] - r[2]) > 5 * max(abs(q[0] - r[0]), 1) / 16 + 1:
                            drop = i
                            break
                if drop is not None:
                    break
            if drop is None:
                break
            own.pop(drop)
        pts, last = [], None
        for l, x, y, _ in own:
            if last is not None and l == last:
                continue
            pts.append((l, x, y))
            last = l
        if m["type"] not in ti:
            ti[m["type"]] = len(types)
            types.append(m["type"])
        side = 0 if m["p"] == 11 else 1 if m["p"] == 12 else -1
        row = [ti[m["type"]], side, m["born"][0], died[0] if died else -1]
        pl = 0
        for l, x, y in pts:
            row += [l - pl, round(x * 10), round(y * 10)]
            pl = l
        out.append(row)
    return {"v": 1, "q": 10, "kf": bool(frames), "types": types, "u": out}
