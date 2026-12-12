"""Candidates for the healing no record shows ("(기록 없음)"): what most likely made it, best first (1 to 3).

Healing that leaves no effect record: regeneration globes and healing fountains (CEffectCreateHealer from a buff),
shields the game counts as healing / self healing (Kerrigan's Assimilation, Tyrael's Righteousness, ...), heal over
time buffs. Evidence:
  regeneration globes  the tracker's RegenGlobe deaths: picked up when a hero of the team that may take it is within
                       3 of it, and then every hero of that team within 12 is healed (the pickup search) - matches the
                       game's RegenGlobes score (Garden of Terror 39/39, 34/34, 47/48 ...). 1.8% of max life a second
                       for 5 s (RegenGlobePercentBuff).
  healing fountains    TownMoonwell units of the hero's team; a hero within 4.5 of a living one, at most every 120 s
                       (HealingFountainCooldown): 1.95% of max life a second for 20 s (HealingFountainRestoreL2).
                       Passing by is not drinking, so it counts half.
  the hero's own       heal_sources.json: abilities and talents whose tooltip (game strings, kokr) speaks of shields
                       (s), restoring life (h) or life steal (l), and whether allies get it (1). Talents only when
                       picked. Made from hots_xml 2.57.0.98304 tooltips by the 2026-12-06 session.
Each candidate's weight: globes / fountains the part of the unrecorded amount (per 10 s window) they could have healed,
the hero's own the rest, the first of them most. Candidates under 15% of the best are dropped.
"""
import json, math, bisect, pathlib, collections

HERE = pathlib.Path(__file__).resolve().parent
_TABLE = None
GLOBE, FOUNTAIN = "재생의 구슬", "치유의 샘"
EN = {GLOBE: "Regeneration Globe", FOUNTAIN: "Healing Fountain"}


def table():
    global _TABLE
    if _TABLE is None:
        try:
            _TABLE = json.loads((HERE / "heal_sources.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _TABLE = {}
    return _TABLE


def _d(s):
    return s.decode("utf-8", "replace") if isinstance(s, bytes) else s


def evidence(replay, folder, players, trk, kfl, build_no):
    """{player: (globe Counter{window: life}, fountain Counter{window: life})}; empty without positions"""
    import gzip
    import gamedata as GD
    import replay_events as RE
    f = pathlib.Path(folder) / "loops.json.gz"
    if not kfl or not f.exists():
        return {}
    pos = {int(p): {int(l): xy for l, xy in d.items()} for p, d in json.loads(gzip.decompress(f.read_bytes())).items() if p.isdigit()}   # "q": the 1 s vitals block
    arc = RE.mpyq.MPQArchive(str(replay))
    units, wells, globes, dead = {}, [], [], {}
    for e in RE.protocol.decode_replay_tracker_events(arc.read_file("replay.tracker.events")):
        ev = e["_event"].rsplit(".", 1)[-1]
        if ev == "SUnitBornEvent":
            tag = (e["m_unitTagIndex"], e["m_unitTagRecycle"])
            nm = _d(e["m_unitTypeName"])
            units[tag] = nm
            if nm.startswith("TownMoonwell"):
                wells.append((e["m_x"], e["m_y"], e["m_controlPlayerId"] - 11, tag))
        elif ev == "SUnitDiedEvent":
            tag = (e["m_unitTagIndex"], e["m_unitTagRecycle"])
            dead[tag] = e["_gameloop"]
            if units.get(tag, "").startswith("RegenGlobe"):
                globes.append((e["_gameloop"], e["m_x"], e["m_y"], (e.get("m_killerPlayerId") or 0) - 11))

    def at(p, loop):
        d = pos.get(p, {})
        for k in (loop, loop - 1, loop + 1, loop - 2, loop + 2, loop - 3, loop + 3):
            if k in d:
                return d[k][0] / 4096, d[k][1] / 4096
        return None

    life = {v["unitId"]: v.get("life") or {} for v in GD.herodata(build_no).values() if v.get("unitId")}

    def maxhp(p, loop):
        lf = life.get(players[p]["hero"]) or {}
        lv = 1
        for l, at_ in trk.get("team_level", {}).get(players[p]["team"], {}).items():
            if at_ <= loop:
                lv = max(lv, int(l))
        return (lf.get("amount") or 0) * (1 + (lf.get("scale") or 0)) ** (lv - 1)

    def spread(acc, start, secs, total):
        for s in range(secs):
            acc[bisect.bisect_left(kfl, start + 16 * s + 8)] += total / secs

    out = {p: (collections.Counter(), collections.Counter()) for p in players}
    for loop, x, y, team in globes:
        ds = {}
        for p in players:
            if players[p]["team"] == team and (xy := at(p, loop)):
                ds[p] = math.dist(xy, (x, y))
        if ds and min(ds.values()) <= 3:
            for p, dd in ds.items():
                if dd <= 12:
                    spread(out[p][0], loop, 5, 0.09 * maxhp(p, loop))
    for p in players:
        mine = [(x, y, tag) for x, y, t, tag in wells if t == players[p]["team"]]
        last = -10 ** 9
        for loop in sorted(pos.get(p, {})):
            if loop < last + 120 * 16:
                continue
            xy = pos[p][loop][0] / 4096, pos[p][loop][1] / 4096
            if any(math.dist(xy, (x, y)) <= 4.5 and dead.get(tag, 10 ** 9) > loop for x, y, tag in mine):
                spread(out[p][1], loop, 20, 0.39 * maxhp(p, loop))
                last = loop
    return out


def rank(unrec_w, hero, picked, recorded_btns, ally, ev=None, globes=0, skip=()):
    """[(name key, weight)] best first, at most 3. unrec_w: {window: unrecorded amount} (or {None: total} without
    windows); hero: unit id; picked: talent ids picked; recorded_btns: buttons that left heal records (a plain heal
    that did is not the missing part); ally: healing given to allies (no globes / fountains: they heal the hero)."""
    cands = collections.Counter()
    rest = sum(max(0.0, x) for x in unrec_w.values())
    if not ally and ev:
        g, f = ev
        for i, u in unrec_w.items():
            u = max(0.0, u)
            eg = min(u, g.get(i, 0))
            ef = min(u - eg, f.get(i, 0)) * 0.5
            cands[GLOBE] += eg
            cands[FOUNTAIN] += ef
            rest -= eg + ef
    elif not ally and globes:
        cands[GLOBE] += 0.2 * rest
    own = []
    rows = table().get(hero, [])
    by_talent = {btn for btn, tid, _, _ in rows if tid}      # granted by a talent: only when that talent was picked
    for btn, tid, kinds, to_ally in rows:
        if (tid and tid not in picked) or (not tid and btn in by_talent) or btn in skip:
            continue
        if kinds == "h" and btn in recorded_btns:
            continue
        # self: shields first (the score counts them), allies: what names allies first, heals before shields
        order = ((not to_ally, "h" not in kinds) if ally else ("s" not in kinds,), 1 if tid else 0)
        own.append((order, btn))
    seen = []
    for _, btn in sorted(own):
        if btn not in seen:
            seen.append(btn)
    for k, btn in enumerate(seen[:3]):
        cands["@" + btn] += max(0.0, rest) * 0.6 ** k
    if not cands:
        return []
    top = max(cands.values())
    return [(k, v) for k, v in cands.most_common(3) if v > 0 and v >= 0.15 * top]
