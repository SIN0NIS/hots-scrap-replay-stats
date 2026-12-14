# -*- coding: utf-8 -*-
# Fights a hero came close to dying in (2026-12-14), from the life read once a second (h["vit"]) and the hits taken.
#   fight  = enemy heroes' hits on the hero, less than 5 s apart
#   alive  = the lowest life (%) it stood at in the fight while not dead: the page counts the fights under 20 / 10 / 5 /
#            3 / 1 %. 119 games, 1,164 heroes, 4,516 deaths (2026-12-14): once there and still standing, 38 / 41 / 41 /
#            41 / 38 % died within 5 s, so the lines differ in how rare they are, not in how deadly: a hero lived
#            through 3.0 / 1.7 / 0.9 / 0.6 / 0.2 a game.
#   over   = the fight's damage was at least the life + shield the hero had when it began: dead without healing
#   others = the same for structures, minions and mercenaries: a chain of hits with theirs in it that took the hero under
#            20 % (or killed it) outside those fights. Not "over": a hero laning is hit for minutes on end
#   died   = it died in the fight or within 5 s of its last hit
import bisect, collections

GAP, AFTER, LOW = 80, 80, 0.2
BODY = ("HeroUther", "HeroTyrael")                        # life held at 1 after the death blow, before the death is told
NOT = ("HeroLostVikingsController", "HeroAbathur")        # several bodies / a body that doesn't fight: one life says nothing


def ghosts(v, hero):
    """Leoric's deaths, which no score or event tells: his life is read as 2, then fills as a ghost"""
    if hero != "HeroLeoric":
        return []
    return [l for k, l in enumerate(v["l"]) if 0 < v["hp"][k] <= 3 and not (k and 0 < v["hp"][k - 1] <= 3)]


def vitals(folder):
    """{player: {l, hp, mx, sh}}: life once a second ("passq" playbacks), {} when the game has none"""
    import pathlib, pos_script
    f = pathlib.Path(folder)
    out = {}
    for p, rows in (pos_script.quest_track(pos_script.load(f if f.is_dir() else f.parent)) or {}).items():
        rows = [r for r in rows if all(-10 < x < 10 ** 6 for x in r[1:])]
        if rows and len(rows[0]) >= 9:
            out[p] = {"l": [r[0] for r in rows], "hp": [r[5] for r in rows], "mx": [r[6] for r in rows], "sh": [r[7] for r in rows]}
            for j, k in enumerate(pos_script.QCC_KEYS[:4]):       # seconds stunned / rooted / silenced / slowed so far
                if len(rows[0]) > 10 + j:
                    out[p][k] = [r[10 + j] / 8 for r in rows]
    return out


def lows(v, ev, dead, hero=None):
    """[(loop, life in %)] of a hero standing: the readings once a second, and between two of them the life after each hit
    (the reading - life lost + healed since). A second where that misses the next reading by over 2 % of the full life
    (healing with no record) keeps its readings only, and so does a value at or under 0"""
    L, hp, mx = v["l"], list(v["hp"]), v["mx"]
    for d in dead + ghosts(v, hero):          # a body that stays after a death is no survivor (Leoric's ghost fills from 0, Uther's spirit and
        k = bisect.bisect_left(L, d)            # Tyrael's blast are read as life 1): nothing until its life is full again
        while k < len(L) and not (mx[k] > 0 and hp[k] >= 0.95 * mx[k]):
            hp[k] = 0
            k += 1
    out = []
    for k in range(len(L)):
        if hp[k] <= 0 or mx[k] <= 0:
            continue
        out.append((L[k], 100 * hp[k] / mx[k]))
        if k + 1 >= len(L) or hp[k + 1] <= 0:
            continue
        w = ev[bisect.bisect_right(ev, (L[k], 1e9)):bisect.bisect_right(ev, (L[k + 1], 1e9))]
        miss = hp[k + 1] - hp[k] - sum(x for _, x in w)
        if not w or abs(miss) > 0.02 * mx[k]:
            continue
        h = hp[k]
        for loop, x in w:
            h += x
            y = h + miss * (loop - L[k]) / (L[k + 1] - L[k])
            if x < 0 and y > 0:
                out.append((loop, 100 * y / mx[k]))
    return sorted(out)


def fights(recs, players, heroes, deaths, vit):
    """{player: [[first hit, last hit, damage, life + shield at the start, lowest life in % (0: died), over, died, alive,
    the loop of that lowest life, 1 if not a fight with heroes: structures, minions, mercenaries]]},
    only the fights that were a crisis, over or a death"""
    hit, npc, ev = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list)
    for r in recs:
        a, b = r["src"][1], r["tgt"][1]
        if r["tgt"] in heroes and r["kind"] in (0, 2):
            x = -r["amt"].get(32, 0) if r["kind"] == 0 else r["amt"].get(44, 0)
            if x:
                ev[b].append((r["loop"], x))
        if r["kind"] == 0 and r["tgt"] in heroes and a in players and b in players and players[a]["team"] != players[b]["team"]:
            x = r["amt"].get(32, 0) + r["amt"].get(92, 0)
            if x > 0:
                hit[b].append((r["loop"], x))
        elif r["kind"] == 0 and r["tgt"] in heroes and a not in players and b in players:
            x = r["amt"].get(32, 0) + r["amt"].get(92, 0)
            if x > 0:
                npc[b].append((r["loop"], x))
    dead = collections.defaultdict(list)
    for d in deaths:
        dead[d["player"]].append(d["loop"])
    out = {}
    for p, v in vit.items():
        if p not in players or players[p]["hero"] in NOT:
            continue
        dead[p] += ghosts(v, players[p]["hero"])

        def chain(hits):
            fs = []
            for loop, x in sorted(hits):
                if fs and loop - fs[-1][1] <= GAP and not any(fs[-1][1] <= d < loop for d in dead[p]):
                    fs[-1][1] = loop
                    fs[-1][2] += x
                else:
                    fs.append([loop, loop, x])
            return fs
        rows, std = [], lows(v, sorted(ev[p]), sorted(dead[p]), players[p]["hero"])
        if players[p]["hero"] in BODY:
            std = [x for x in std if x[1] > 0.05]
        for a, b, x, other in [f + [0] for f in chain(hit[p])] + [f + [1] for f in chain(hit[p] + npc[p]) if npc[p]]:
            i = bisect.bisect_left(v["l"], a) - 1           # the last reading before the first hit
            if i < 0 or v["hp"][i] <= 0 or v["mx"][i] <= 0 or a - v["l"][i] > 48:
                continue
            life = v["hp"][i] + max(0, v["sh"][i])
            if players[p]["hero"] == "HeroDVaMech":     # her mech blowing up is no death: its life says nothing here
                life = 1e9
            died = any(a <= d <= b + AFTER for d in dead[p])
            w = std[bisect.bisect_left(std, (a, 0)):bisect.bisect_right(std, (b + 24, 1e9))]
            if other:           # only what no fight with heroes tells already
                told = [f for f in rows if len(f) == 9]
                if died and any(f[6] and f[0] <= d <= f[1] + AFTER for d in dead[p] if a <= d <= b + AFTER for f in told):
                    continue
                if not died and v["hp"][i] < LOW * v["mx"][i]:      # low already when they began
                    continue
                w = [x for x in w if not any(f[0] - 24 <= x[0] <= f[1] + 160 for f in told)]
            low, at = min(((y, l) for l, y in w), default=(100, b))
            if died or low < LOW * 100 or x >= life and not other:
                rows.append([a, b, round(x), round(life) if life < 1e9 else 0, 0 if died else int(low), int(x >= life and not other), int(died),
                             round(low, 1), at] + [1] * other)
        out[p] = sorted(rows)
    return out


def suffered(v, key):
    """[(loop, seconds)] of one state (st / ro / si) a hero was under; a stretch over 10 s is left out (after the game ends
    the heroes stand frozen: 37 s of silence)"""
    out, prev = [], 0
    for loop, x in zip(v["l"], v.get(key) or ()):
        if x > prev:
            if out and loop - out[-1][1] <= 32:
                out[-1][1:] = [loop, out[-1][2] + x - prev]
            else:
                out.append([loop, loop, x - prev])
        prev = x
    return [(a, x) for a, _, x in out if x <= 10]
