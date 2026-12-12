# Minion / mercenary kills and experience sources per hero (2026-12-11), for the stats page.
#
# Rules (the user's, 2026-12-11):
#   last hit      the tracker's death event names the killing player (m_killerPlayerId); matches the replay's own
#                 MinionKills score (4 games, 40 heroes: 37 equal, 3 off by 1-3)
#   took part     every player whose hits the dying unit's effect history holds (dth_script's every-unit reader: the
#                 unit's last 12 s, read the moment it dies) + the last hitter; n players share it 1/n, n == 1 = solo
#   XP globe      a minion no hero last-hit drops an experience globe (libGame_gt_ExperienceGlobeSpawn); only the hero
#                 who picks it up gets it (ExperienceGlobePickupSearch, 1.75 around the globe): the nearest hero of the
#                 globe's side within PICK of where it vanished, before it timed out (GLOBE_LIFE loops)
#   camps         the heroes standing in the camp when it is taken: within 3 + 5 of the camp (the game's own
#                 MercCampCaptures credit, mapmechanicslib: libMapM_gv_bALJungleCampCaptureRadius + 5); the camp's
#                 defenders' experience goes to them
#   objectives    map creatures that are not camp defenders (bosses, golems, ...): the heroes within XP_R of the death
#   structures    the game's rule: the heroes within XP_R (12.75) of it + the killer, else the whole team 1/5
#   hero kills    the kill's credited players (PlayerDeath KillingPlayer list) 1/n
#   time          the team's trickle experience: every hero the same, 1/5 each (not in the ExperienceContribution
#                 score: Blizzard adds it with GrantXPToPlayer only)
# Amounts: the replay's PeriodicXPBreakdown gives each team's experience per source every minute (exact); a minute's
# gain of a source is spread evenly over that team's events of the source in the minute.
# Positions: the heroes' 1/8 s positions (pos_script store, "fullpos" playbacks); without them globes, camps,
# objectives and structures fall back to the whole team 1/5 ("pos": false).
import bisect, collections, math
import pathlib, sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE / "vendor"))
XP_R = 12.75                # libCore_gv_bALXPRadius
CAMP_R = 8.0                # libMapM_gv_bALJungleCampCaptureRadius + 5 (score credit)
PICK = 3.5                  # globe pickup 1.75 + the tracker's whole tiles
GLOBE_LIFE = 96             # loops: a globe still there this long timed out (nobody picked it up)
NEAR = 4                    # loops: a live point this close counts (live points are 2 loops apart)
SRC = ("MinionXP", "CreepXP", "StructureXP", "HeroXP", "TrickleXP")
# event labels: ko, en
LAB = {"lh": ("돌격병 처치", "Minion last hits"), "globe": ("경험치 구슬", "XP globes"),
       "camp": ("용병 캠프", "Merc camps"), "obj": ("전장 목표", "Objectives"), "struct": ("구조물", "Structures"),
       "hero": ("영웅 처치", "Hero kills"), "time": ("시간 경과 (팀 공통)", "Over time (whole team)"),
       "team": ("팀 몫 (아무도 없음)", "Team share (nobody there)")}


def _tag(e):
    return (e["m_unitTagIndex"] << 22) | e["m_unitTagRecycle"]     # = Galaxy's UnitGetTag


def tracker(replay):
    import mpyq, protocol91756 as P
    return list(P.decode_replay_tracker_events(mpyq.MPQArchive(str(replay)).read_file("replay.tracker.events")))


def deaths(replay, ev=None):
    """[(loop, kind 0 minion / 1 mercenary or map minion, owner, x, y, killer player, unit tag)]"""
    born, out = {}, []
    for e in ev or tracker(replay):
        n = e["_event"]
        if n.endswith("SUnitBornEvent"):
            born[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = (e["m_unitTypeName"].decode("utf-8", "replace"),
                                                                 e["m_controlPlayerId"])
        elif n.endswith("SUnitDiedEvent"):
            u = born.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]))
            if not u:
                continue
            t, owner = u
            if t.endswith("Minion") and t != "ExperienceGlobeMinion" and owner in (11, 12):
                kind = 0
            elif t.startswith("Merc") or t.endswith("Minion") and t != "ExperienceGlobeMinion":   # + map minions (mines)
                kind = 1
            else:
                continue
            out.append((e["_gameloop"], kind, owner, e["m_x"] + 0.5, e["m_y"] + 0.5, e["m_killerPlayerId"] or 0, _tag(e)))
    return out


class Where:
    """hero positions at a loop from the 1/8 s store (pos_script)"""

    def __init__(self, folder):
        self.pts = {}
        try:
            import pos_script
            store = pos_script.load(pathlib.Path(folder))
            dec = pos_script.decode(store) if store else None
            for p, v in (dec or {}).items():
                self.pts[int(p)] = ([a[0] for a in v], v)
        except Exception:
            self.pts = {}

    def __bool__(self):
        return bool(self.pts)

    def at(self, p, lp):
        L, v = self.pts.get(p, ((), ()))
        i = bisect.bisect_left(L, lp)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(L) and abs(L[j] - lp) <= NEAR and (best is None or abs(L[j] - lp) < abs(L[best] - lp)):
                best = j
        return None if best is None else (v[best][1] / 4096, v[best][2] / 4096)

    def near(self, ps, lp, x, y, r):
        out = []
        for p in ps:
            w = self.at(p, lp)
            if w and math.hypot(w[0] - x, w[1] - y) <= r:
                out.append((math.hypot(w[0] - x, w[1] - y), p))
        return [p for _, p in sorted(out)]


def hitters(folder):
    """dying unit tag -> {player: damage} from dth_script's every-unit reader (the unit's last 12 s)"""
    out = collections.defaultdict(collections.Counter)
    try:
        import dth_script as DS
        for k, e in DS.load(pathlib.Path(folder)).items():
            if k.startswith("u") and e.get("kind") == 0 and 1 <= e.get("owner", 0) <= 10:
                out[e["tag"]][e["owner"]] += e["amt"].get(96, 0) or 0.001
    except Exception:
        pass
    return out


def analyze(replay, folder, team, gates=0):
    """team: {player: 0 / 1}. -> {"mn": the .hsd block, "xp": {player: [(loop, source key, amount), ...]}}"""
    ev = tracker(replay)
    W = Where(folder)
    hit = hitters(folder)
    side_of = lambda owner: 0 if owner == 11 else 1 if owner == 12 else -1
    of = lambda t: [p for p in team if team[p] == t]
    # ---- the events, each with the players who share it: (loop, team gaining, source, key, players)
    E = []
    born, camps, caps, defenders = {}, {}, [], []
    kills = []          # the minion block: [clock s, kind, side, killer, [took part]]
    globes = []         # [clock s, player or 0]
    clock = lambda lp: round(max(0, (lp - gates) / 16), 1)
    for e in ev:
        n = e["_event"]
        if n.endswith("SUnitBornEvent"):
            born[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = (e["m_unitTypeName"].decode("utf-8", "replace"),
                                                                 e["m_controlPlayerId"], e["_gameloop"])
        elif n.endswith("SStatGameEvent"):
            nm = e["m_eventName"]
            iv = {x["m_key"]: x["m_value"] for x in e["m_intData"] or ()}
            fv = {x["m_key"]: x["m_value"] for x in e["m_fixedData"] or ()}
            if nm == b"JungleCampInit":
                camps[iv.get(b"CampID")] = (fv[b"PositionX"] / 4096, fv[b"PositionY"] / 4096)
            elif nm == b"JungleCampCapture":
                caps.append((e["_gameloop"], iv.get(b"CampID"), round(fv.get(b"TeamID", 0) / 4096) - 1))
            elif nm == b"PlayerDeath":
                vic = iv.get(b"PlayerID")
                ks = [x["m_value"] for x in e["m_intData"] if x["m_key"] == b"KillingPlayer" and x["m_value"] in team]
                if vic in team:
                    E.append((e["_gameloop"], 1 - team[vic], "HeroXP", "hero", ks or of(1 - team[vic])))
    # deaths second (camps and captures known)
    capd = collections.defaultdict(list)
    for lp, cid, t in caps:
        capd[cid].append((lp, t))
    for e in ev:
        if not e["_event"].endswith("SUnitDiedEvent"):
            continue
        u = born.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]))
        if not u:
            continue
        t, owner, b = u
        lp, x, y, k = e["_gameloop"], e["m_x"] + 0.5, e["m_y"] + 0.5, e["m_killerPlayerId"] or 0
        side = side_of(owner)
        if t == "ExperienceGlobeMinion":
            gs = 0 if owner == 11 else 1
            if lp - b >= GLOBE_LIFE:
                continue                                    # timed out: nobody's
            got = W.near(of(gs), lp, x, y, PICK)[:1] if W else []
            globes.append([clock(lp), got[0] if got else 0])
            E.append((lp, gs, "MinionXP", "globe", got or of(gs)))
            continue
        lane = t.endswith("Minion") and owner in (11, 12)
        merc = t.startswith("Merc") or t.endswith("Minion")
        if lane or merc:
            foe = [p for p in team if team[p] != side]
            took = [p for p in hit.get(_tag(e), {}) if p in foe]
            hk = k if k in team and team[k] != side else 0
            if hk and hk not in took:
                took.append(hk)
            if took:
                kills.append([clock(lp), 0 if lane else 1, side, hk, sorted(took)])
            if lane:
                if hk:
                    E.append((lp, team[hk], "MinionXP", "lh", [hk]))
                continue
        if t.startswith(("Town", "KingsCore")):
            gain = 1 - side if side >= 0 else (team.get(k, -1))
            if gain < 0:
                continue
            there = W.near(of(gain), lp, x, y, XP_R) if W else []
            if k in team and team[k] == gain and k not in there:
                there.append(k)
            E.append((lp, gain, "StructureXP", "struct", there or of(gain)))
            continue
        if owner in (0, 15) or t.startswith("Merc"):
            gain = team.get(k, -1) if side < 0 else 1 - side
            if gain < 0:
                # killed by a non-hero: the side of the nearest hero (a camp's own minions, a summon)
                gain = -1
            cid = min(camps, key=lambda c: math.dist(camps[c], (x, y))) if camps else None
            if cid is not None and math.dist(camps[cid], (x, y)) <= 12 and "Defender" in t:
                nxt = [(cl, ct) for cl, ct in capd.get(cid, ()) if cl >= lp and cl - lp <= 16 * 60]
                cl, ct = nxt[0] if nxt else (lp, gain)
                if ct < 0:
                    continue
                there = W.near(of(ct), cl, *camps[cid], CAMP_R) if W else []
                E.append((lp, ct, "CreepXP", "camp", there or of(ct)))
            elif gain >= 0:
                there = W.near(of(gain), lp, x, y, XP_R) if W else []
                E.append((lp, gain, "CreepXP", "obj", there or of(gain)))
    # ---- amounts: each minute's gain of a source spread over the team's events of it
    per = []
    for e in ev:
        if e["_event"].endswith("SStatGameEvent") and e["m_eventName"] == b"PeriodicXPBreakdown":
            iv = {x["m_key"]: x["m_value"] for x in e["m_intData"]}
            per.append((e["_gameloop"], iv[b"Team"] - 1, {x["m_key"].decode(): x["m_value"] / 4096 for x in e["m_fixedData"]}))
    E.sort(key=lambda x: x[0])
    xp = collections.defaultdict(list)
    prev = {0: (-1, collections.Counter()), 1: (-1, collections.Counter())}
    rate = {0: {}, 1: {}}            # team -> source -> (amount per event, or the time XP gain, of the last minute; loops)
    for lp, tm, d in per:
        if tm not in prev:
            continue
        a, pd = prev[tm]
        for src in SRC:
            gain = d.get(src, 0) - pd.get(src, 0)
            if gain <= 0:
                continue
            if src == "TrickleXP":
                for p in of(tm):
                    xp[p].append((lp, "time", gain / 5))
                rate[tm][src] = (gain, lp - a if a >= 0 else lp)
                continue
            es = [x for x in E if a < x[0] <= lp and x[1] == tm and x[2] == src]
            if not es:
                for p in of(tm):
                    xp[p].append((lp, "team", gain / 5))
                continue
            for x in es:
                for p in x[4]:
                    xp[p].append((x[0], x[3], gain / len(es) / len(x[4])))
            rate[tm][src] = (gain / len(es), lp - a)
        prev[tm] = (lp, collections.Counter(d))
    # the game ends between two minutes: no breakdown after the last one. Its events take the last minute's amount per
    # event, the time XP the last minute's rate (2026-12-11: an ARAM game ended 52 s after the last breakdown, -10%)
    end = ev[-1]["_gameloop"] if ev else 0
    for tm, (a, pd) in prev.items():
        if a < 0 or end <= a:
            continue
        for src in SRC:
            if src not in rate[tm]:
                continue
            one, span = rate[tm][src]
            if src == "TrickleXP":
                for p in of(tm):
                    xp[p].append((end, "time", one * (end - a) / max(1, span) / 5))
                continue
            for x in E:
                if a < x[0] <= end and x[1] == tm and x[2] == src:
                    for p in x[4]:
                        xp[p].append((x[0], x[3], one / len(x[4])))
    mn = {"v": 1, "pos": bool(W), "hits": bool(hit), "k": kills, "g": globes}
    return {"mn": mn, "xp": dict(xp)}


def table(mn, players):
    """per player: [minion last hits, took part, solo, with others, share, merc last hits, merc took part, globes]"""
    out = {p: [0, 0, 0, 0, 0.0, 0, 0, 0] for p in players}
    for t, kind, side, k, took in mn["k"]:
        if kind == 0:
            if k in out:
                out[k][0] += 1
            for p in took:
                if p in out:
                    out[p][1] += 1
                    out[p][2 if len(took) == 1 else 3] += 1
                    out[p][4] += 1 / len(took)
        else:
            if k in out:
                out[k][5] += 1
            for p in took:
                if p in out:
                    out[p][6] += 1
    for t, p in mn.get("g", ()):
        if p in out:
            out[p][7] += 1
    return out


if __name__ == "__main__":
    folder = pathlib.Path(sys.argv[1])          # <results>/원본/<game>
    import hsd
    o = hsd.load(sys.argv[2])                   # its .hsd (heroes, teams, the replay's score)
    team = {h["p"]: h["team"] for h in o["heroes"]}
    names = {h["p"]: h.get("name") for h in o["heroes"]}
    r = analyze(next(folder.glob("*.StormReplay")), folder, team, o.get("gates", 0))
    print("pos", r["mn"]["pos"], "hits", r["mn"]["hits"], "kills", len(r["mn"]["k"]), "globes", len(r["mn"]["g"]))
    xpsc = {h["p"]: h["sc"][7] for h in o["heroes"]}
    for p, row in table(r["mn"], names).items():
        c = collections.Counter()
        for _, key, v in r["xp"].get(p, ()):
            c[key] += v
        contrib = sum(v for kk, v in c.items() if kk != "time")
        print(f"{p:2} {str(names[p])[:6]:6} 처치 {row[0]:3} 관여 {row[1]:3} 단독 {row[2]:3} 함께 {row[3]:3} 몫 {row[4]:5.1f} 구슬 {row[7]:3}"
              f" | 기여 계산 {contrib:6.0f} 점수 {xpsc[p]:6} ({100 * (contrib / xpsc[p] - 1) if xpsc[p] else 0:+.1f}%) "
              + " ".join(f"{k} {v:.0f}" for k, v in sorted(c.items())))
