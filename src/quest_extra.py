# -*- coding: utf-8 -*-
# Quests that need more than "+n a hit" (2026-12-14): each is a small function over one player's game, read from the
# game's XML / scripts and scored against the true counts of the test playbacks (조사_퀘스트완료/정답대조/ex.py).
# quest_table.XML_RULES points here with {"fn": name}; a function gives its events [(loop, n)] - n: +n, or a
# function count -> count - or None when the game's record lacks what it needs (then the page says "기록 없음").
#   ex (load): what only a full game has - where and when every minion died and who took the last hit (tracker), where the
#   heroes stood (1/8 s), each hero's life / energy once a second, the regeneration globes picked up
import bisect, collections, pathlib

XP_R = 12.75            # libGame "HeroParticipatedInNPCTakedown": the heroes within the experience radius + the killer
UNITS = ("ProbiusPhotonCannonGatherMineralsMineralPickup", "NecromancerRaiseSkeleton", "NecromancerRaiseSkeletonBonePrisonTalentJailor")
MINION = ("FootmanMinion", "RangedMinion", "WizardMinion", "CatapultMinion")


def load(replay, folder, picks=None, casts=True):
    """{"md": [(loop, type, owner, x, y, killer)], "where": hero positions, "vit": {p: [(loop, life, max, energy)]}, "gl": {p: [loop]},
    "un": {p: {unit: [(born, died)]}}, "siege": {p: [(loop, score)]}, "tal": {(p, talent): loop picked},
    "cmd": {p: {ability link: [loops]}} (Thrall only: his self-cast commands)}"""
    import minion_stats as MS, pos_script, quest_table as Q
    born, md, un, ev = {}, [], {}, MS.tracker(replay)
    for e in ev:
        n = e["_event"]
        if n.endswith("SUnitBornEvent"):
            born[e["m_unitTagIndex"], e["m_unitTagRecycle"]] = (e["m_unitTypeName"].decode("utf-8", "replace"), e["m_controlPlayerId"], e["_gameloop"])
        elif n.endswith("SUnitDiedEvent"):
            u = born.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]))
            if u and u[0] in UNITS:
                un.setdefault(u[1], {}).setdefault(u[0], []).append((u[2], e["_gameloop"]))
            if u and u[0] in MINION and u[1] in (11, 12):
                md.append((e["_gameloop"], u[0], u[1], e["m_x"] + .5, e["m_y"] + .5, e["m_killerPlayerId"] or 0))
    f = pathlib.Path(folder)
    siege = collections.defaultdict(list)
    try:
        import gzip, json
        sc = json.loads(gzip.decompress((f / "scores.json.gz").read_bytes()))
        for lp in sorted(sc, key=int):
            for p, v in sc[lp].items():
                siege[int(p)].append((int(lp), v.get("siege") or 0))
    except Exception:
        pass
    vit = {}
    for p, rows in (pos_script.quest_track(pos_script.load(f)) or {}).items():
        vit[p] = [(r[0], r[5], r[6], r[8], r[10] if len(r) > 10 else 0, r[11] + r[13] if len(r) > 13 else None) for r in rows if len(r) >= 9 and all(-10 < x < 10 ** 6 for x in r[1:9])]
    return {"md": md, "where": MS.Where(f), "vit": vit, "gl": Q.globe_pickups(replay), "un": un, "siege": dict(siege),
            "cmd": self_casts(replay) if casts else {}, "tal": picks or {}}


def self_casts(replay):
    """{player: {ability link: [loops]}}: commands without a target that at most two players of the game give (mounts,
    the hearthstone and the like are everybody's)"""
    import replay_events as RE
    try:
        arc = RE.mpyq.MPQArchive(str(replay))
        det = RE.protocol.decode_replay_details(arc.read_file("replay.details"))
        ini = RE.protocol.decode_replay_initdata(arc.read_file("replay.initData"))
        slots = {s.get("m_workingSetSlotId"): s["m_userId"] for s in ini["m_syncLobbyState"]["m_lobbyState"]["m_slots"] if s["m_userId"] is not None}
        who = {slots.get(q["m_workingSetSlotId"]): i + 1 for i, q in enumerate(det["m_playerList"])}
        out = collections.defaultdict(lambda: collections.defaultdict(list))
        for e in RE.protocol.decode_replay_game_events(arc.read_file("replay.game.events")):
            if e["_event"].endswith("SCmdEvent") and e.get("m_abil") and "None" in e["m_data"]:
                p = who.get(e["_userid"]["m_userId"])
                if p and not e["m_abil"]["m_abilCmdIndex"]:
                    out[p][e["m_abil"]["m_abilLink"]].append(e["_gameloop"])
        n = collections.Counter(l for v in out.values() for l in v)
        return {p: {l: x for l, x in v.items() if n[l] <= 2} for p, v in out.items()}
    except Exception:
        return {}


class C:
    """one player's game as the functions see it (loops from the pick on unless said)"""

    def __init__(s, recs, name_of, players, p, since, cap, deaths, dth, hu):
        s.p, s.since, s.cap, s.players, s.dth, s.hu = p, since, cap, players, dth or {}, hu or ()
        s.hero, s.team, s.name = players[p]["hero"][4:], players[p]["team"], name_of
        s.recs, s.deaths = recs, sorted(deaths)
        s.ex, s.td = s.dth.get("_ex") or {}, s.dth.get("_td")
        s.hup = {u[1] for u in s.hu}
        s._dk = s._dead = None

    def side(s, r):
        import quest_table as Q
        t = Q.target(r, s.players, s.team)
        return "I" if t == "H" and r["tgt"][1] in s.hup and r["tgt"] not in s.hu else t        # I: an enemy's summon

    def hits(s, d, t="H", k=0, since=None, src=None):
        """the player's records of the effects d (None: any) on targets t ("*": all). k: 0 damage, 3 healing"""
        d = None if d is None else {d} if isinstance(d, str) else set(d)
        since = s.since if since is None else since
        if k and s._dk is None:
            s._dk = {(r["effect"], r["loop"], r["src"]) for r in s.recs if r["kind"] == 0}
        o = []
        for r in s.recs:
            if r["loop"] < since or r["src"][1] != (src or s.p) or r["kind"] != (0 if k == 0 else 2):
                continue
            if k and (2 if (r["effect"], r["loop"], r["src"]) in s._dk else 3) != k:
                continue
            h = s.players[src]["hero"][4:] if src else s.hero
            if d is not None and s.name(r["effect"], h, k) not in d:
                continue
            if t != "*" and s.side(r) not in t:
                continue
            o.append(r)
        return sorted(o, key=lambda r: r["loop"])

    def dead(s, d, cls, dur, since=None):
        """loops at which units of the classes (M minion, H enemy hero) died at most dur loops after the player's hit
        by one of the effects d (None: any), from the last hits every dying unit keeps"""
        if s._dead is None:
            g = collections.defaultdict(list)
            for k, e in s.dth.items():
                if k.startswith("u") and e.get("died"):
                    g[e.get("tag"), e["died"]].append(e)
            s._dead = []
            for (_, died), es in g.items():
                ut, w = es[0].get("utype") or "", es[0].get("dead")
                c = "M" if "Minion" in ut else "H" if ut.startswith("Hero") and w in s.players and s.players[w]["team"] != s.team else None
                if c:
                    s._dead.append((died, c, [(e["t"], e.get("effect")) for e in es if e.get("owner") == s.p]))
        since = s.since if since is None else since
        return sorted(round(died / 256) for died, c, es in s._dead if c in cls and round(died / 256) >= since
                      and any((d is None or e in d) and 0 <= (died - t) / 256 <= dur for t, e in es))

    def takes(s, since=None, alive=False):
        """loops of the enemy heroes' deaths the player is credited with (the replay's own; else from the last hits)"""
        since = s.since if since is None else since
        if s.td is not None:
            return [x for x, _, a in sorted(s.td.get(s.p, ())) if x >= since and (a or not alive)]
        import quest_table as Q
        return sorted(x for x in Q.kills(s.dth, s.p, s.players).get(("T", "H"), ()) if x >= since)

    def up(s, lp):
        """alive at loop lp, from its positions"""
        w = s.ex.get("where")
        return bool(w) and w.at(s.p, lp) is not None

    def minions(s, radius=XP_R, killer=True):
        """loops of enemy lane minions' deaths the game credits: within radius of the living hero, or killed by him"""
        w = s.ex.get("where")
        if not w:
            return None
        foe, o = 12 if s.team == 0 else 11, []
        for lp, ut, owner, x, y, k in s.ex["md"]:
            if owner == foe and lp >= s.since and ((killer and k == s.p) or w.near([s.p], lp, x, y, radius)):
                o.append(lp)
        return o


E = lambda loops, v=1: [(x, v) for x in loops]
H = lambda rs, v=1: [(r["loop"], v) for r in rs]


def gap(rs, dur):
    """one a target at most once in dur loops"""
    last, o = {}, []
    for r in rs:
        if r["loop"] - last.get(r["tgt"], -1e9) > dur:
            last[r["tgt"]] = r["loop"]
            o.append((r["loop"], 1))
    return o


def simple_geometry(c):         # a hero hit by a second arrow of the same shot
    last, o = {}, []
    for r in c.hits("HanzoScatterArrowRicochetDamage"):
        if r["loop"] - last.get(r["tgt"], -1e9) <= 20:
            o.append((r["loop"], 1))
        last[r["tgt"]] = r["loop"]
    return o


def target_practice(c):         # each enemy hero hit 3 times
    n, o = collections.Counter(), []
    for r in c.hits("HanzoStormBowDamage"):
        n[r["tgt"][1]] += 1
        if n[r["tgt"][1]] == 3:
            o.append((r["loop"], 1))
    return o


CL = ["ThrallChainLightningInitialDamage"] + [f"ThrallChainLightningBounce{i}Damage" for i in (1, 2, 3, 4)]


def crash_lightning(c):         # a cast that hits a second hero; a death takes 4 until it is done, never below 15
    o, n, last = [], 0, -1e9
    for r in c.hits(CL):
        if c.name(r["effect"], c.hero, 0) == CL[0] or r["loop"] - last > 32:
            n = 0
        n, last = n + 1, r["loop"]
        if n == 2:
            o.append((r["loop"], 1))
    return o + [(x, lambda n: n if n >= 30 else max(15 if n >= 15 else 0, n - 4)) for x in c.deaths if x >= c.since]


def thunderstorm(c):            # casts straight at heroes; the same hero twice in a row or a death empties it
    o, last, dl = [], None, [x for x in c.deaths if x >= c.since]
    ev = sorted([(r["loop"], 0, r["tgt"]) for r in c.hits(CL[0])] + [(x, 1, None) for x in dl], key=lambda e: e[:2])
    for lp, d, t in ev:
        o.append((lp, (lambda n: 0) if d or t == last else 1))
        last = t
    return o


def amulet(c):                  # seconds with the beam at full strength: the 11th hit fills it, 6 s without one empties it
    o, n, last = [], 0, -1e9
    hs = c.hits("TassadarResonanceBeamDamage", "*")
    for r in hs + [{"loop": 1e9}]:
        if r["loop"] - last > 96:
            if n >= 11:
                o += E(range(int(full + 16), int(last + 97), 16))
            n = 0
        n, last = n + 1, r["loop"]
        if n == 11:
            full = last
    return o


AZ = ("AzmodanGlobeOfAnnihilationDamage", "AzmodanGlobeOfAnnihilationTideOfSinTalentDamage")


def azmodan(per_hero, per_minion, wrath=False):
    """the globe's hits on heroes + the minions dying within 3 s of one; + what the level 7 talents add (each also counts
    on the talent's own quest): Art of Chaos 2 a globe that hits two heroes, Master of Destruction 1 a hero its last blast
    hits, Bombardment 1 a basic attack on a hero while its buff is on (3 s from the cast)"""
    def f(c):
        tal = c.ex.get("tal", {})
        g = c.hits(AZ)
        o = H(g, per_hero) + E(c.dead(set(AZ), "M", 48), per_minion)
        if (t := tal.get((c.p, "AzmodanArtOfChaos"))) is not None:
            n = collections.Counter(r["loop"] for r in g if r["loop"] >= t)
            o += [(lp, 2) for lp, k in n.items() if k >= 2]
        if (t := tal.get((c.p, "AzmodanMasterofDestruction"))) is not None:
            o += H(c.hits("AzmodanAllShallBurnFinalExplosionDamage", since=max(t, c.since)))
        w = c.hits("AzmodanHeroWeaponDamage")
        if wrath:
            o += H(w, .5)
        if (t := tal.get((c.p, "AzmodanBombardment"))) is not None:
            z = sorted(r["loop"] for r in c.hits(AZ, "*"))
            for r in w:
                i = bisect.bisect_right(z, r["loop"]) - 1
                if r["loop"] >= t and (i >= 0 and r["loop"] - z[i] <= BOMB[1] or i + 1 < len(z) and z[i + 1] - r["loop"] <= BOMB[0]):
                    o.append((r["loop"], 1))
        return o
    return f


BOMB = (16, 56)


def insight(c):                 # every third basic attack; the combo is lost after 3 s without one
    o, n, last = [], 0, -1e9
    for r in c.hits("MonkWeaponDamage", "*"):
        if r["amt"].get(100, 0) <= 0:
            continue
        n = n + 1 if r["loop"] - last <= 48 else 1
        last = r["loop"]
        if n == 3:
            o.append((last, 1))
            n = 0
    return o


def voodoo(c):                  # Voodoo Ritual: minions dying within 6 s of any of his damage; Blood Ritual: +3 a takedown
    blood = c.ex.get("tal", {}).get((c.p, "WitchDoctorBloodRitual"))
    return E(c.dead(None, "M", 17, 0)) + (E(c.takes(blood), 3) if blood is not None else [])


def last_rites(c):              # the hero dies during it or within 1.5 s after
    return E(c.dead({"MalthaelLastRitesDamage"}, "H", 24))


def warbreaker(c):              # stunned heroes hit by it; from the 5th on each one bleeds (one a hero, three ticks)
    v = c.ex.get("vit", {})
    o, seen = [], {}
    W = c.hits("GarroshGroundbreakerWarbreakerDamage")
    t5 = W[0]["loop"] if W else 1e9
    if not any(v.values()):
        return None
    for r in c.hits("GarroshGroundbreakerDamage"):
        if r["loop"] < t5 - 40:         # how long the hero had been stunned, read once a second: did it grow around the hit?
            rows = [x for x in v.get(r["tgt"][1], ()) if -20 <= x[0] - r["loop"] <= 24]
            if rows and rows[-1][4] > rows[0][4]:
                o.append((r["loop"], lambda n: min(5, n + 1)))
    if W:
        o.append((t5 - 1, lambda n: max(5, n)))
    for r in W:
        if r["loop"] - seen.get(r["tgt"], -1e9) > 56:
            o.append((r["loop"], 1))
            seen[r["tgt"]] = r["loop"]
    return o


def duelist(c):                 # human attack 1, worgen attack 3, six make one; a death halves it
    n, o = 0, []
    for lp, v in sorted(H(c.hits("HeroGreymaneWeaponDamage")) + H(c.hits("HeroGreymaneWorgenWeaponDamage"), 3)):
        n += v
        if n >= 6:
            o.append((lp, 1))
            n -= 6
    return o + [(x, lambda n: int(n / 2)) for x in c.deaths if x >= c.since]


def chaos_reigns(c):            # 15 hits +60, two heroes at once +60 (once), three at once the rest
    o, n, done = [], 0, set()
    by = collections.defaultdict(set)
    for r in c.hits("AlarakDiscordStrikeDamage"):
        by[r["loop"]].add(r["tgt"])
    for lp, ts in sorted(by.items()):
        was, n = n, n + len(ts)
        if was < 15 <= n and 15 not in done:
            done.add(15); o.append((lp, 60))
        if len(ts) >= 2 and 2 not in done:
            done.add(2); o.append((lp, 60))
        if len(ts) >= 3 and 3 not in done:
            done.add(3); o.append((lp, 100))
            if 15 not in done:
                done.add(15); o.append((lp, 60))
    return o


def extended_lightning(c):      # heroes between him and the target: +1 at 5, +1 at 15, all 3 with three at once
    n, o, by = 0, [], collections.Counter()
    for r in c.hits("AlarakLightningSurgeHeroDamage"):
        by[r["loop"]] += 1
    for lp, k in sorted(by.items()):
        was, n = n, n + k
        o.append((lp, 3 if k >= 3 else sum(was < x <= n for x in (5, 15))))
    return o


def subdue(c):                  # Punish on two heroes at once
    by = collections.defaultdict(set)
    for r in c.hits("CrusaderPunishDamage"):
        by[r["loop"]].add(r["tgt"])
    return E([lp for lp, t in sorted(by.items()) if len(t) >= 2][:1])


def high_king(c):               # 50 attacks on heroes, 15 globes, 5 takedowns: one each
    if not c.ex.get("gl"):
        return None
    W = c.hits(["VarianHeroWeaponDamageBase", "VarianHeroWeaponHeroicStrikeDamage", "VarianHeroWeaponDamage"])
    g = [x for x in sorted(c.ex["gl"].get(c.p, ())) if x >= c.since]
    last = [[r["loop"] for r in W], g, c.takes()]
    return E([a[n - 1] for a, n in zip(last, (50, 15, 5)) if len(a) >= n])


def npc(minion, hero, radius=XP_R, death=0, jump=None, killer=True, alive=False):
    """minions dying around him and hero takedowns"""
    def f(c):
        m = c.minions(radius, killer)
        if m is None:
            return None
        o = E(m, minion) + E(c.takes(alive=alive), hero)
        return o + ([(x, lambda n: max(0, n - death)) for x in c.deaths if x >= c.since] if death else [])
    return f


def unending_hatred(c):
    o = npc(.2, 1)(c)
    if o is None:
        return None
    n, out = 0, []
    for lp, v in sorted(o):
        out.append((lp, v + (20 if n < 20 <= n + v + 1e-6 else 0)))
        n += v
    return out


def essence(c):                 # 50 essence one: minions 2 (One Who Collects 3), heroes 10 (Hero Stalker 20), globes 10
    m = c.minions()
    if m is None:
        return None
    tal = lambda t: c.ex.get("tal", {}).get((c.p, t), 1e12)
    one, stalk = tal("DehakaEssenceCollectionOneWhoCollectsTalent"), tal("DehakaEssenceCollectionTalentHeroStalker")
    ev = sorted([(x, 3 if x >= one else 2) for x in m] + [(x, 20 if x >= stalk else 10) for x in c.takes(alive=True)]
                + E([x for x in c.ex["gl"].get(c.p, ()) if x >= c.since], 10))
    n, o = 0, []
    for lp, v in ev:
        k = int((n + v) / 50) - int(n / 50)
        n += v
        if k:
            o.append((lp, k))
    return o


def max_charge(c):              # seconds at 50 energy or more
    v = c.ex.get("vit", {}).get(c.p)
    if not v:
        return None
    return E([lp for lp, hp, mx, en in v if lp >= c.since and en >= 50 and hp > 0])


def reservoir(c):               # Ray of Heaven with the energy full: it is emptied by the cast
    v = c.ex.get("vit", {}).get(c.p)
    if not v:
        return None
    o, top = [], 475
    for a, b in zip(v, v[1:]):
        if b[0] >= c.since and b[0] - a[0] <= 40 and a[3] >= top - 1 and b[3] < a[3] - 100:
            o.append((b[0], 1))
            top += 55
    return o


def living_dream(c):            # +5 every 15 s alive, all lost at death
    w = c.ex.get("where")
    if not w:
        return None
    o, pts = [], [x for x in w.pts.get(c.p, ((),))[0] if x >= c.since]
    t0 = last = None
    for x in pts:
        if last is None or x - last > 32:
            if t0 is not None:
                o.append((last, lambda n: 0))
            t0, k = x, 1
        if x - t0 >= 240 * k:
            o.append((x, 5))
            k += 1
        last = x
    return o


def recklessness(c):            # "You Want Axe?" with Recklessness: attacks below half life count twice; a death takes 3
    v = c.ex.get("vit", {}).get(c.p)
    if not v:
        return None
    L = [x[0] for x in v]
    t0 = c.ex.get("tal", {}).get((c.p, "ZuljinRecklessness"), 0)

    def low(lp):
        i = min(max(0, bisect.bisect_right(L, lp) - 1), len(v) - 1)
        return lp >= t0 and v[i][2] > 0 and v[i][1] < v[i][2] * .5
    return [(r["loop"], .4 if low(r["loop"]) else .2) for r in c.hits("ZuljinWeaponDamage")] + \
        [(x, lambda n: max(0, int(n + 1e-6) - 3)) for x in c.deaths]


def party_mix(c):               # an eighth of a second for each other ally in range, every eighth: positions
    w = c.ex.get("where")
    if not w:
        return None
    al = [p for p, v in c.players.items() if v["team"] == c.team and p != c.p]
    o, L = [], w.pts.get(c.p, ((),))[0]
    for x in range(int(c.since), int(L[-1]) if L else 0, 16):
        at = w.at(c.p, x)
        if at:
            o.append((x, len(w.near(al, x, at[0], at[1], 7))))
    return o


def maelstrom(c):               # attacks on heroes within Windfury's 4 s (attacks make it a little longer): his own casts
    v = c.ex.get("cmd", {}).get(c.p) or {}
    best = max(v.values(), key=len, default=())
    if len(best) < 4:
        return None
    o = []
    for r in c.hits("ThrallWeaponAttackDamage"):
        i = bisect.bisect_right(best, r["loop"]) - 1
        if i >= 0 and r["loop"] - best[i] <= 66:
            o.append((r["loop"], 1))
    return o


def minerals(c):                # every mineral picked up is a unit that goes before its 15 s are over
    u = c.ex.get("un")
    return None if u is None else E([d for b, d in u.get(c.p, {}).get(UNITS[0], ()) if d >= c.since and d - b < 239])


def skeletons(c):
    u = c.ex.get("un")
    return None if u is None else E([b for n in UNITS[1:] for b, d in u.get(c.p, {}).get(n, ()) if b >= c.since])


def countdown(top):             # starts full, one less at every death
    return lambda c: [(c.since, top)] + [(x, lambda n: max(0, n - 1)) for x in c.deaths if x >= c.since]


def silver_touch(c):            # enemy heroes' hits on someone he has just given the armour of Devotion
    buff = collections.defaultdict(list)
    for r in c.hits(None, "A", 3):
        e = c.name(r["effect"], c.hero, 3) or ""
        if e.startswith(("UtherHolyLight", "UtherFlashOfLight", "UtherHolyRadiance", "HolyRadiance", "HolyLight", "FlashofLight", "UtherHolyShock")):
            buff[r["tgt"]].append(r["loop"])
    o = []
    for r in c.recs:
        if r["kind"] == 0 and r["loop"] >= c.since and r["tgt"] in buff and r["src"][1] in c.players \
                and c.players[r["src"][1]]["team"] != c.team and r["amt"].get(100, 0) > 0:
            if any(0 <= r["loop"] - x <= 32 for x in buff[r["tgt"]]):
                o.append((r["loop"], 1))
    return o


def double_trouble(c):          # Shadowflame on heroes burning from Cho's Consuming Blaze (4 s)
    cho = next((p for p, v in c.players.items() if v["hero"] == "HeroCho" and v["team"] == c.team), None)
    if not cho:
        return None
    burn = collections.defaultdict(list)
    for r in c.recs:
        if r["kind"] == 0 and r["src"][1] == cho and "ConsumingBlaze" in (c.name(r["effect"], "Cho", 0) or ""):
            burn[r["tgt"]].append(r["loop"])
    return [(r["loop"], 1) for r in c.hits("GallShadowflameDamage") if any(-17 <= r["loop"] - x <= 16 for x in burn[r["tgt"]])]


def zanshin(c):                # every hit Deflect takes whole, from the game's start: the hits blocked while its bolts fly
    bolts = [r["loop"] for r in c.hits(["GenjiDeflectDamage", "GenjiDeflectDragonClawDamage"], "*", since=0)]
    o = []
    for r in c.recs:
        a = r["amt"]
        if r["kind"] == 0 and r["tgt"][1] == c.p and c.side({**r, "src": r["src"]}) == "A" and a.get(92, 0) > 0 and a[92] >= .99 * a.get(96, 0):
            i = bisect.bisect_left(bolts, r["loop"] - 20)
            if i < len(bolts) and bolts[i] <= r["loop"] + 20:
                o.append((r["loop"], a[92]))
    return o


def way_of_illusion(c):         # the images' critical strikes on heroes: their hits of 1.4 times the plain one and more
    W = [(r["loop"], r["amt"].get(100, 0)) for r in c.hits("SamuroMirrorImageWeaponDamage")]
    o = []
    for lp, a in W:
        near = sorted(x for m, x in W if abs(m - lp) <= 300 and x > 1)
        if near and a >= 1.4 * near[int(len(near) * .3)]:
            o.append((lp, 1))
    return o


def infest(c):                  # 1 for every 1,000 siege damage: the score, read every 10 s
    v = [x for x in c.ex.get("siege", {}).get(c.p, ())]
    before = max((n for lp, n in v if lp < c.since), default=0)
    return None if not v else [(b[0], (b[1] - max(a[1], before)) / 1000) for a, b in zip(v, v[1:]) if b[0] >= c.since and b[1] > max(a[1], before)]


def hungers(c):                 # each empowered attack that hits a hero, and minions dying within 1.5 s of one
    return H(c.hits("ArthasFrostmourneHungersDamage")) + E(c.dead({"ArthasFrostmourneHungersDamage"}, "M", 24))


def lunar_blaze(c):             # Lunar Flare on a hero, +1 when the hero dies within 3 s
    return H(c.hits("LunarFlareDamage")) + E(c.dead({"LunarFlareDamage"}, "H", 48))


def perfect_storm(c):           # attacks on heroes: stunned +2, slowed or rooted +1; a hero dying within 3 s of Storm Bolt +5
    vt, o, seen = c.ex.get("vit", {}), [], False
    for r in c.hits("MuradinWeaponDamage"):     # how long each has been stunned / slowed, read once a second: how much of that second
        v = vt.get(r["tgt"][1]) or ()
        i = bisect.bisect_right(v, r["loop"], key=lambda x: x[0])
        if 0 < i < len(v) and v[i][5] is not None and v[i - 1][5] is not None:
            seen, a, b = True, v[i - 1], v[i]
            d = max(1, (b[0] - a[0]) / 2)
            n = 2 if (b[4] - a[4]) / d >= .5 else 1 if (b[5] - a[5]) / d >= .5 else 0
            if n:
                o.append((r["loop"], n))
    return o + E(c.dead({"StormBoltDamage"}, "H", 48), 5) if seen else None


FN = {
    "UtherCombatStyleHammerOfTheLightbringer": lambda c: H(c.hits("UtherWeaponDamage", "*")),
    "MalfurionEntanglingRootsDeepRootsTalent": lambda c: gap(c.hits("EntanglingRootsDamage"), 40),
    "MalfurionMasteryVengefulRoots": lambda c: gap(c.hits("EntanglingRootsDamage"), 40),
    "UtherMasteryWaveofLightHolyRadiance": lambda c: H(c.hits("HolyRadianceEnemyDamage")) + H(c.hits("HolyRadianceCreateHealer", "A", 3)),
    "HanzoSimpleGeometry": simple_geometry, "HanzoTargetPractice": target_practice,
    "ThrallEchooftheElements": lambda c: E(c.dead(set(CL), "MH", 30)),
    "ThrallCrashLightning": crash_lightning, "ThrallThunderstorm": thunderstorm,
    "RagnarosEmpowerSulfurasSulfurasHungers": lambda c: E(c.dead({"RagnarosEmpowerSulfurasNonHeroicSplashDamage"}, "M", 4)[:25]),
    "TassadarKhaydarinAmulet": amulet,
    "AzmodanGluttony": azmodan(4, 2), "AzmodanGreed": azmodan(2, 2), "AzmodanWrath": azmodan(2, 2, True),
    "MonkInsight": insight, "WitchDoctorThingOfTheDeep": voodoo, "WitchDoctorVileInfection": voodoo,
    "MalthaelLastRites": last_rites, "GarroshGroundbreakerWarbreaker": warbreaker,
    "AurielIncreasingClaritySacredSweepTalent": lambda c: H(c.hits("AurielSacredSweepHeroCenterDamage"))[:25],
    "GreymaneWizenedDuelist": duelist, "AlarakChaosReigns": chaos_reigns, "AlarakExtendedLightning": extended_lightning,
    "CrusaderMasteryPunishSubdue": subdue, "VarianHighKingsQuestQuest": high_king,
    "GenjiDeflectZanshin": zanshin, "SamuroWayOfIllusion": way_of_illusion, "ZagaraMasteryInfest": infest,
    "ThrallMaelstromWeapon": maelstrom, "ProbiusGatherMineralsPhotonCannonQuest": minerals, "NecromancerTalentJailors": skeletons,
    "StitchesSecondHelping": countdown(5), "CrusaderPassiveDivineFortress": countdown(5), "DehakaDragTalentFeedingFrenzy": countdown(3),
    "FalstadTailwindFrequentFlyer": npc(1, 5, 8.5, 10, killer=False), "IllidanUnendingHatredPassive": unending_hatred,
    "ChoTheWillofCho": npc(1, 10), "LeoricMithrilMaceTalent": npc(1, 10),
    "GallTheWillofGall": lambda c: E(c.takes(), 2),
    "DehakaEssenceCollectionTalentEnhancedAgility": essence, "DehakaEssenceCollectionTalentTissueRegeneration": essence,
    "ZaryaEnergyMaximumChargeQuest": max_charge, "AurielReservoirofHopeRayOfHeavenTalent": reservoir,
    "MurkyLivingtheDream": living_dream,
    "!Arthas": hungers, "!Tyrande": lunar_blaze, "!WitchDoctor": voodoo, "!Muradin": perfect_storm,
    "!Azmodan": lambda c: azmodan(4 if (c.p, "AzmodanGluttony") in c.ex.get("tal", {}) else 2, 2,
                                  (c.p, "AzmodanWrath") in c.ex.get("tal", {}))(c),
    "!Zuljin": recklessness, "LucioCrossfadePartyMixQuest": party_mix,
    "UtherHolyLightSilverTouch": silver_touch, "GallDoubleTrouble": double_trouble,
}


def count(fn, recs, name_of, players, p, since, cap=None, deaths=(), dth=None, hu=None):
    """[[loop, count], ...changes] as quest_table.count, or None: this game's record lacks what the quest needs"""
    ev = FN[fn](C(recs, name_of, players, p, since, cap, deaths, dth, hu))
    if ev is None:
        return None
    n, out = 0.0, []
    for lp, v in sorted(ev, key=lambda e: (e[0], callable(e[1]))):
        n = v(n) if callable(v) else n + v
        n, lp = min(n, cap) if cap else n, max(lp, since)
        if out and out[-1][0] == int(lp):
            out[-1][1] = int(n + 1e-6)
        elif not out or out[-1][1] != int(n + 1e-6):
            out.append([int(lp), int(n + 1e-6)])
    return out


# how the page says a quest was counted (q[5].g): 3 the replay's unit records, 4 the deaths, 5 positions + the replay's
# deaths, 6 life / energy read once a second; flag 0 = exact, 1 = estimated
EXACT = {"ProbiusGatherMineralsPhotonCannonQuest": 3, "NecromancerTalentJailors": 3, "StitchesSecondHelping": 4,
         "CrusaderPassiveDivineFortress": 4, "DehakaDragTalentFeedingFrenzy": 4}
HOW = {**{k: 5 for k in ("FalstadTailwindFrequentFlyer", "IllidanUnendingHatredPassive", "ChoTheWillofCho", "LeoricMithrilMaceTalent",
                         "DehakaEssenceCollectionTalentEnhancedAgility", "DehakaEssenceCollectionTalentTissueRegeneration",
                         "LucioCrossfadePartyMixQuest", "MurkyLivingtheDream")},
       **{k: 6 for k in ("ZaryaEnergyMaximumChargeQuest", "AurielReservoirofHopeRayOfHeavenTalent", "!Zuljin", "!Muradin")}}
NO_GOAL = {"StitchesSecondHelping", "CrusaderPassiveDivineFortress", "DehakaDragTalentFeedingFrenzy"}      # starts full, goes down


def row(tal, info, recs, name_of, players, p, since, deaths, dth, hu, face=None):
    """the .hsd quest entry of a quest counted here: [id, goal, cap, changes, flag, {...}]; changes None = not in this game"""
    ch = count(tal, recs, name_of, players, p, since, info[2], deaths, dth, hu)
    if ch is None:
        return [tal, info[1], info[2], None, 3, {"r": 2 if tal == "ThrallMaelstromWeapon" else 1}] + ([face] if face else [])
    x = {"g": EXACT.get(tal) or HOW.get(tal)} if tal in EXACT or tal in HOW else {}
    return [tal, None if tal in NO_GOAL else info[1], info[2], ch, 0 if tal in EXACT else 1, x] + ([face] if face else [])


# heroes' own quests counted here (the "!" column of the game's talent panel; filmed there 2026-12-12, counted here: Arthas
# 32 = 32, Tyrande 26 = 26, Nazeebo 230 / 234, Muradin 112 / 110 and 19 = 19, Azmodan as the checked Gluttony / Greed / Wrath).
# hero -> [id, name ko, name en (the game's own), icon, goal, cap, talents that change it in a way not checked: then left out].
# Not here: Sylvanas (144 / 113), Kerrigan, Deathwing (no checked rule), Nova (a miss empties it and leaves no record)
_AT = "abilitytalents/storm_ui_icon_"
BASE = {
    "Arthas": ["!Arthas", "서리한이 굶주렸다", "Frostmourne Hungers", _AT + "arthas_frostmournehungers_off.png", None, None,
               ("ArthasDeathPact", "ArthasMasteryFrostStrikeFrostmourneHungers")],
    "Tyrande": ["!Tyrande", "이글거리는 달빛", "Lunar Blaze", _AT + "tyrande_lunarflare.png", 40, 40, ()],
    "WitchDoctor": ["!WitchDoctor", "부두 의식", "Voodoo Ritual", _AT + "nazeebo_voodooritual.png", None, None, ("WitchDoctorBadMedicine",)],
    "Muradin": ["!Muradin", "어디 두들겨 볼까!", "It's Hammer Time!", _AT + "muradin_stormbolt.png", 160, 160, ()],
    "Azmodan": ["!Azmodan", "파멸", "Annihilation", _AT + "azmodan_globeofannihilation.png", 450, 450, ()],
}


def base(hero, recs, name_of, players, p, deaths, dth, hu, pic):
    """the .hsd entry of the hero's own quest, or None: none here / a talent it can't follow"""
    b = BASE.get(hero)
    if not b or any((p, t) in ((dth or {}).get("_ex") or {}).get("tal", {}) for t in b[6]) or not any(k.startswith("u") for k in dth or ()):
        return None
    return row(b[0], [None, b[4], b[5]], recs, name_of, players, p, 0, deaths, dth, hu, [b[1], b[2], pic(b[3])])
