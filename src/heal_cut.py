# -*- coding: utf-8 -*-
# Healing prevented by healing-reduction debuffs (2026-12-13).
#   The game shows it only as floating text ("치유량 방지"); nothing of it is saved: no score, no record. What the records
#   do hold is the healing that was left over, and every hit. So:
#     the debuff's window = the hit that puts it on + its duration (game XML)
#     prevented           = healed x cut / (1 - cut)         for the heals the target got inside the window
#     cut of 100 % (Ana)  = the same heal's usual amount     (the heal is recorded with nothing in it)
#   Cuts add up (HealTakenAdditiveMultiplier); the prevented amount is shared by each one's cut.
#   Only debuffs checked against kept games are in CUTS: inside the window the heals must drop to exactly 1 - cut of the
#   same heal outside it. Left out: those no record tells the moment of (D.Va's Aggression Matrix, Malthael's Touch of
#   Death, Valeera's Wound Poison) and those no kept game has (Garrosh, Dehaka, Deckard, Deathwing, Gall, Malfurion,
#   Rehgar, Nazeebo, Stitches' Blight).
import bisect, collections, statistics

# hero -> [(talent that gives it (None: the skill always does), button for the name, {hit effects}, {effects that renew it
#           while it is on}, seconds, share cut, {talent: seconds more})]
CUTS = {
    "HeroVarian": [("VarianMortalStrike", "VarianMortalStrike",
                    {"VarianHeroWeaponHeroicStrikeDamage", "VarianHeroWeaponHeroicStrikeDamageTwinBladesOfFury"}, set(), 4, 0.4, {})],
    "HeroStitches": [("StitchesHookMasterHooker", "StitchesHookMasterHooker", {"StitchesHookDamage"}, set(), 2, 0.75, {})],
    "HeroCrusader": [("CrusaderMasteryShieldGlareSinsExposed", "CrusaderMasteryShieldGlareSinsExposed",
                      {"CrusaderPunishDamage"}, {"CrusaderWeaponDamage"}, 3, 0.35, {})],
    "HeroLucio": [("LucioCrossfadeMixingFire", "LucioHighFiveMixingFire", {"LucioHighFiveMixingFireDamage"}, set(), 3, 0.5, {})],
    "HeroNecromancer": [("NecromancerTalentMortalWound", "NecromancerTalentMortalWound",
                         {"NecromancerSpectralScytheDamage"}, set(), 4, 0.75, {})],
    "HeroAna": [(None, "AnaBioticGrenade", {"AnaBioticGrenadeEnemyImpactDamage"}, set(), 1.75, 1.0,
                 {"AnaBioticGrenadeAntiHealer": 0.75})],
}
NEAR = 180 * 16        # the usual amount of a heal is read off the same heal this close in time


def prevented(recs, players, heroes, talents, name):
    """[(caster, button, is talent, hit effect, target unit's player, healer player, amount, loop)], one per heal cut.
    recs: the effect records; heroes: the hero units; talents: [{player, talent, loop}]; name(effect, player) -> its id."""
    team = {p: v["team"] for p, v in players.items()}
    got = {(t["player"], t["talent"]): t["loop"] for t in talents}
    wins = collections.defaultdict(list)            # target player -> [(from, to, caster, cut index)]
    cuts = []
    for p, v in players.items():
        for tal, btn, hit, again, secs, cut, more in CUTS.get(v["hero"], ()):
            since = 0 if tal is None else got.get((p, tal))
            if since is None:
                continue
            on = {}
            for r in recs:
                t = r["tgt"][1]
                if (r["kind"] != 0 or r["src"][1] != p or r["loop"] < since or r["tgt"] not in heroes or t not in team
                        or team[t] == team[p] or not r["amt"]):
                    continue
                eff = name(r["effect"], p)
                if eff in hit or (eff in again and on.get(t, -1) >= r["loop"]):
                    end = r["loop"] + round(16 * (secs + sum(x for k, x in more.items() if got.get((p, k), 1 << 30) <= r["loop"])))
                    if on.get(t, -1) >= r["loop"]:          # renewed: one window, its end moved
                        a = wins[t][-1]
                        wins[t][-1] = (a[0], max(a[1], end)) + a[2:]
                    else:
                        wins[t].append((r["loop"], end, p, len(cuts)))
                    on[t] = end
            if on:
                cuts.append((btn, tal is not None, sorted(hit)[0], cut))
                for t in wins:
                    wins[t] = [w if w[2] != p or len(w) == 5 else w + (cut,) for w in wins[t]]
    if not wins:
        return []

    def healed_one(r):          # a heal "on an enemy" is life steal: the attacker got it
        a, b = r["src"][1], r["tgt"][1]
        if a not in team:
            return None
        if r["amt"].get(32) or b not in team or team[a] != team[b]:
            return a
        return b if r["tgt"] in heroes else None

    heals = collections.defaultdict(list)           # (healer unit, effect, who) -> [(loop, amount, what it hit for)]
    for r in recs:
        if r["kind"] == 2 and (w := healed_one(r)) is not None:
            heals[r["src"], r["effect"], w].append((r["loop"], r["amt"].get(44, 0), r["amt"].get(96, 0)))
    out = []
    for (src, eff, who), hs in heals.items():
        ws = wins.get(who)
        if not ws:
            continue
        free = [h for h in hs if h[1] > 0 and not any(a <= h[0] <= b for a, b, *_ in ws)]
        for loop, v, dmg in hs:
            on = [w for w in ws if w[0] < loop <= w[1]]
            if not on:
                continue
            near = [x / d if dmg and d else x for l, x, d in free if abs(l - loop) <= NEAR and bool(d) == bool(dmg)]
            usual = statistics.median(near) * (dmg or 1) if len(near) >= 3 else None
            full = sum(w[4] for w in on)
            if full >= 1:
                lost = usual - v if usual is not None and v < usual * 0.5 else 0
            elif v <= 0 or (usual and abs(v / usual - 1) < 0.02):       # the very same as outside: this one wasn't cut
                lost = 0
            else:
                lost = v * full / (1 - full)
            if lost > 0:
                for w in on:
                    btn, tl, hit, _ = cuts[w[3]]
                    out.append((w[2], btn, tl, hit, who, src[1], lost * w[4] / full, loop))
    out.sort(key=lambda x: x[-1])
    return out


# Damage blocked by blinding the attacker (2026-12-13). The game scores it as the blinder's Healing (StormBlind's
# ModifyScoreArray), and a basic attack made blind is recorded with nothing in it. Checked on the heroes who heal nobody:
# the sum of those attacks' usual damage against their Healing score (Artanis 5,273 / 5,268, Johanna 2,994 / 3,001, Mei
# 10,079 / 10,850). Evading (Illidan, Chen, Genji, Varian's parry) leaves no record at all, so it can't be told.
BLINDS = {            # hero -> [(hit effects that blind, seconds)]
    "HeroCrusader": [(("CrusaderShieldGlareDamage",), 1.5)],
    "HeroLiLi": [(("LiLiBlindingWindDamage",), 1.5)],
    "HeroAmazon": [(("AmazonBlindingLightDamage",), 2)],
    "HeroMeiOW": [(("MeiOWSnowBlindDamage",), 1.75)],
    "HeroXalatath": [(("XalatathVoidEruption",), 1)],
    "HeroArtanis": [(("ArtanisSpearofAdunSuppressionPulseDamage",), 4)],
    "HeroValeera": [(("ValeeraCheapShotDamage",), 2)],
}
FLY = 6               # loops: an attack let go while blind lands a little later


def blinded(recs, players, heroes, name, basic):
    """[(blinder, the blinding effect's number, the ally spared, usual damage, loop)], one per basic attack made blind.
    basic(effect, player) -> is it a basic attack"""
    team = {p: v["team"] for p, v in players.items()}
    on = collections.defaultdict(list)              # attacker -> [(from, to, blinder, effect)]
    usual = collections.defaultdict(list)           # (attacker unit, effect) -> [(loop, damage, victim)]
    empty = []
    for r in recs:
        a, b = r["src"][1], r["tgt"][1]
        if r["kind"] != 0 or a not in team or b not in team or team[a] == team[b] or r["tgt"] not in heroes:
            continue
        if r["amt"]:
            for effs, secs in BLINDS.get(players[a]["hero"], ()):
                if (name(r["effect"], a) or "").startswith(effs):
                    on[b].append((r["loop"], r["loop"] + round(secs * 16) + FLY, a, r["effect"]))
        if r["src"] in heroes:
            if r["amt"].get(96, 0) > 0:
                usual[r["src"], r["effect"]].append((r["loop"], r["amt"][96], b))
            elif not r["amt"]:
                empty.append(r)
    out = []
    for r in empty:
        a, b, lp = r["src"][1], r["tgt"][1], r["loop"]
        w = [x for x in on.get(a, ()) if x[0] <= lp <= x[1]]
        if not w or not basic(r["effect"], a):
            continue
        near = [(x, t) for l, x, t in usual[r["src"], r["effect"]] if abs(l - lp) <= NEAR]
        same = [x for x, t in near if t == b]
        if near:
            _, _, p, eff = max(w)
            out.append((p, eff, b, statistics.median(same if len(same) >= 3 else [x for x, _ in near]), lp))
    return out
