# -*- coding: utf-8 -*-
# Fights a hero came close to dying in (2026-12-14), from the life read once a second (h["vit"]) and the hits taken.
#   fight  = enemy heroes' hits on the hero, less than 5 s apart
#   crisis = life under 20 % in it. In 8 games (80 heroes, 319 times) that ended in death 58 % of the time, 25 % when the
#            lowest was 20-30 %, under 10 % from 35 % up: under 20 % dying is the likelier end.
#   over   = the fight's damage was at least the life + shield the hero had when it began: dead without healing
#   died   = it died in the fight or within 5 s of its last hit
import bisect, collections

GAP, AFTER, LOW = 80, 80, 0.2
NOT = ("HeroLostVikingsController", "HeroAbathur")        # several bodies / a body that doesn't fight: one life says nothing


def fights(recs, players, heroes, deaths, vit):
    """{player: [[first hit, last hit, damage, life + shield at the start, lowest life in % (0: died), over, died]]},
    only the fights that were a crisis, over or a death"""
    hit = collections.defaultdict(list)
    for r in recs:
        a, b = r["src"][1], r["tgt"][1]
        if r["kind"] == 0 and r["tgt"] in heroes and a in players and b in players and players[a]["team"] != players[b]["team"]:
            x = r["amt"].get(32, 0) + r["amt"].get(92, 0)
            if x > 0:
                hit[b].append((r["loop"], x))
    dead = collections.defaultdict(list)
    for d in deaths:
        dead[d["player"]].append(d["loop"])
    out = {}
    for p, v in vit.items():
        if p not in players or players[p]["hero"] in NOT:
            continue
        fs = []
        for loop, x in sorted(hit[p]):
            if fs and loop - fs[-1][1] <= GAP and not any(fs[-1][1] <= d < loop for d in dead[p]):
                fs[-1][1] = loop
                fs[-1][2] += x
            else:
                fs.append([loop, loop, x])
        rows = []
        for a, b, x in fs:
            i = bisect.bisect_left(v["l"], a) - 1           # the last reading before the first hit
            if i < 0 or v["hp"][i] <= 0 or v["mx"][i] <= 0 or a - v["l"][i] > 48:
                continue
            life = v["hp"][i] + max(0, v["sh"][i])
            died = any(a <= d <= b + AFTER for d in dead[p])
            j = bisect.bisect_right(v["l"], b + 24)
            low = min((v["hp"][k] / v["mx"][k] for k in range(i + 1, j) if v["hp"][k] > 0 and v["mx"][k] > 0), default=1)
            if died or low < LOW or x >= life:
                rows.append([a, b, round(x), round(life), 0 if died else int(low * 100), int(x >= life), int(died)])
        out[p] = rows
    return out
