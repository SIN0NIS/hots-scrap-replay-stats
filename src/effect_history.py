# The engine's own effect history (the death-recap source), read from a replay keyframe (TempKeyFrameP1\<loop>Sync)
# of a "histlimit" stats copy (stats_replay.py --variant histlimit: every hero keeps its whole history).
# Record layout (174 bytes, fixed): +2 kind (0 damage history, 2 healing history; damage that heals is in both),
# +6 ability, +10 root effect, +12 the effect itself, +22 game loop x256, +26 behavior, amounts /4096 at +32..+108
# (+96 damage dealt, +44 healed), unit refs at +112 (8 x [unit u16][u16][u16][player u8][-]): ref0 source, ref3 target.
# Field map (2026-12-04, names from core.stormmod TriggerLibs/NativeLib.TriggerLib presets EffectAmount / EffectUnit):
#   amounts = int32 /4096 at +28 + 4*i, i = c_effectAmount index: 0 Absorbed +28, 1 Damaged +32 (to life, after
#   armor), 2 Dodged +36, 3 Found +40, 4 Healed +44, 5 Killed +48, 6 Splashed +52, 7 LifeChanged +56 (life actually
#   lost/gained, overkill cut), 8 ShieldsChanged +60, 9 EnergyChanged +64, 10 LifeLeeched +68 (lifesteal), 11
#   ShieldsLeeched +72 (Kerrigan), 12 EnergyLeeched +76 (Auriel), 13-15 Life/Shields/EnergyGained +80/+84/+88,
#   16 BehaviorShield +92 (eaten by a shield behavior; its giver is not recorded), 17 DamageAttempted +96
#   (= Damaged + BehaviorShield (+ shields); still after armor: no pre-armor amount is stored), 18 LifeAttempted
#   +100 (includes what a shield ate; overkill = Damaged - LifeChanged), 19 EnergyAttempted +104, 20 ShieldsAttempted +108. Never seen non-zero:
#   Absorbed, Dodged (blinded hits leave no record), Found, Killed, Splashed, *Gained, EnergyAttempted.
#   +6 ability, +8 a weapon / behavior link (heals and weapons), +10 root effect, +12 effect, +22 loop x256 (u32),
#   +26 source behavior (DoTs; not the shield's).
#   unit refs (8 bytes: unit u16, recycle u16, u16, player u8, u8) at +112 + 8*k: 0 Caster, 1 Outer, 2 Source
#   (missile / summon), 3 Target, 4 TargetOuter, 5 Origin (unit + player only), 6 = Caster again, 7 the unit that
#   owns the weapon / healer when it is not the caster (minions, mercs, vehicles), else none.
# Effect numbers are the engine's internal ones: catalog_cal/<build>_effect_order.json (the game's listed order)
# shifted by a per-region offset that catalog_cal/<build>_effect_anchors.json pins down (names read off the game).
import re, json, struct, bisect, pathlib, pickle, collections

HERE = pathlib.Path(__file__).parent
CAL = HERE / "catalog_cal"
NONE = 65535
OK_TYPES = {0: {"CEffectDamage"}, 2: {"CEffectCreateHealer", "CEffectModifyUnit", "CEffectDamage"},
            3: {"CEffectCreateHealer", "CEffectModifyUnit"}}
# kind 3 = a heal record that is not life steal (no damage record of the same hit): a damage effect can't make it,
# nor a healer the game scores nowhere (mana: MonkComboWeaponInsightRegenMana took Kharazim's heals; score_rules.json
# heal_none, 2026-12-10 score audit: Deckard's potion read as DeckardHealingPotionSuicide, Rehgar's Chain Heal as
# RehgarGhostWolfHungerOfTheWolfDamage)
_RULES = None


def score_rules():
    """score_rules.json (score_flow.py): which score the game's XML gives heals, shields and life steal buffs"""
    global _RULES
    if _RULES is None:
        try:
            _RULES = json.loads((HERE / "score_rules.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _RULES = {}
        _RULES["_none"] = set(_RULES.get("heal_none", ()))
        _RULES["_self"] = set(_RULES.get("heal_self", ()))
    return _RULES
# a ModifyUnit is a heal only when its name says so (else cooldowns, dummies, turret turns): 98348 named Johanna's
# Laws of Hope heal CrusaderFallingSwordInitailStasisExpireDummy, one off (2026-12-10)
HEALISH = re.compile(r"Heal|Life|Regen|Leech|Vamp|Restore", re.I)


def type_ok(name, typ, kind):
    allowed = OK_TYPES.get(kind)
    if allowed is None:
        return True
    if typ not in allowed:
        return False
    if kind in (2, 3) and typ == "CEffectModifyUnit" and not HEALISH.search(name):
        return False
    return kind != 3 or name not in score_rules()["_none"]


def _u16(b, o):
    return b[o] | b[o + 1] << 8


def records(path):
    """path: one keyframe (...Sync), or a kf_watch session folder / its records.pkl (every keyframe of a playback
    merged: the game frees a hero's history entries when he dies and reuses the slots, so one keyframe alone loses
    the older ones)."""
    path = pathlib.Path(path)
    if path.is_dir():
        path = path / ("records.json.gz" if (path / "records.json.gz").exists() else "records.pkl")
    if path.name.endswith(".json.gz"):
        return load_json(path)
    if path.suffix == ".pkl":
        return pickle.loads(path.read_bytes())
    return parse(path.read_bytes())


def dump_json(recs, path):
    """the records as gzip JSON (kept beside the results so a later program can compute a game again, no replay)"""
    import gzip
    rows = [[r["kind"], r["abil"], r["root"], r["effect"], r["behavior"], r["loop"],
             {str(k): v for k, v in r["amt"].items()}, list(r["src"]), list(r["tgt"])] for r in recs]
    pathlib.Path(path).write_bytes(gzip.compress(json.dumps(rows, separators=(",", ":")).encode("utf-8"), 9, mtime=0))


def load_json(path):
    import gzip
    rows = json.loads(gzip.decompress(pathlib.Path(path).read_bytes()).decode("utf-8"))
    return [dict(kind=k, abil=a, root=ro, effect=e, behavior=b, loop=lo, amt={int(x): v for x, v in amt.items()},
                 src=tuple(s), tgt=tuple(t)) for k, a, ro, e, b, lo, amt, s, t in rows]


def key(r):
    return (r["kind"], r["abil"], r["root"], r["effect"], r["behavior"], r["loop"],
            tuple(sorted(r["amt"].items())), r["src"], r["tgt"])


def merge(seen, recs):
    """seen: {key: [record, count]}; a record present in several keyframes counts once (the most any one held)."""
    c = collections.Counter(key(r) for r in recs)
    first = {}
    for r in recs:
        first.setdefault(key(r), r)
    for k, n in c.items():
        if k not in seen:
            seen[k] = [first[k], n]
        elif n > seen[k][1]:
            seen[k][1] = n
    return seen


def flatten(seen):
    return sorted((r for r, n in seen.values() for _ in range(n)), key=lambda r: r["loop"])


def parse(b):
    rx = re.compile(rb"(?:\x00\x00|\x02\x00)\x01\x00.{8}\xff\xff\x00\x00\x00\x00\x10\x10\x00", re.S)
    out = []
    for m in rx.finditer(b):
        o = m.start() - 2
        r = b[o:o + 176]
        out.append(dict(
            kind=_u16(r, 2), abil=_u16(r, 6), root=_u16(r, 10), effect=_u16(r, 12), behavior=_u16(r, 26),
            loop=struct.unpack_from("<I", r, 22)[0] / 256,
            amt={k: v / 4096 for k in range(32, 112, 4) if (v := struct.unpack_from("<i", r, k)[0])},
            src=(_u16(r, 112), r[118]), tgt=(_u16(r, 136), r[142])))
    return out


class Names:
    """internal effect number -> effect id for one build."""

    def __init__(self, build, heroes=None):
        import gamedata
        tb = gamedata.effect_tables(build)     # catalog_cal (dev) or the build's pack
        order = tb["order"]
        pos = {n: i + 1 for i, n in enumerate(order)}
        self.order = order
        self.exact = {v: n for n, v in tb["anchors"].items()}
        self.anc = sorted((v, v - pos[n]) for n, v in tb["anchors"].items() if n in pos and n not in tb["unsure"])
        # past this build's last confirmed number: offsets borrowed from a later build's anchors (borrow_anchors.py;
        # 98348's ended at 20818, so Hogger's effects 22122 / 22150 / 22153 read as Xal'atath's, 2026-12-10)
        last = self.anc[-1][0] if self.anc else -1
        self.anc = sorted(self.anc + [(v, v - pos[n]) for n, v in tb.get("borrowed", {}).items() if n in pos and v > last])
        # an anchor whose offset is far off from both neighbours is an effect the engine keeps elsewhere than the
        # list (MuradinWeaponDamage: list 1620, engine 7445). Its offset only holds right next to it: used for numbers
        # within 3 of it, not for its neighbours' stretch (MedivhPortalRavenFamiliarImpactDamage 13024 among 444-446
        # named Medivh's hits after Volskaya's core laser on Braxis Holdout, 2026-12-10)
        a = self.anc
        self.lone = {x[0] for i, x in enumerate(a) if 0 < i < len(a) - 1 and abs(x[1] - a[i - 1][1]) > 30
                     and abs(x[1] - a[i + 1][1]) > 30}
        self.keys = [v for v, _ in self.anc]
        self.types = tb["types"]
        self.owner = tb["owner"]                 # effect -> hero folder that defines it (falstad, uther)
        # heroes: the game's hero units. An effect of a hero nobody plays can't happen: the numbers past the
        # listed heroes there are the battleground's (97771 Volskaya: the Triglav's hits read as Xal'atath's, who
        # was not in that build yet; 2026-12-10) -> "#num" (battleground objective)
        self.absent = set()
        if heroes:
            here = set()
            for u in heroes:
                k = u[4:] if u.startswith("Hero") else u
                here.add(k.lower())
                here.update(f for n, f in self.owner.items() if f and n.startswith(k))
            # a unit named past its folder (HeroLostVikingsController -> lostvikings: their own hits went to the
            # objective bucket, 2026-12-10)
            here.update(f for f in set(self.owner.values()) if f and len(f) >= 4 and any(x.startswith(f) for x in here))
            self.absent = {f for f in self.owner.values() if f} - here

    def __call__(self, num, hero=None, kind=None, avoid=None):
        """hero (e.g. "Greymane", the user's unit without "Hero") and kind (0 damage / 2 healing record): between two
        anchors the offset may be a few off, so the candidates near each nearby anchor's guess are weighed: the
        right effect type for the record (a damage record's effect deals damage), named after the hero, nearest.
        avoid(name) -> True: a candidate that can't be it in this game (an effect of a talent the player did not
        pick) counts as the wrong type."""
        if num == NONE:
            return None
        if num in self.exact:
            return self.exact[num]
        k = bisect.bisect_right(self.keys, num) - 1
        offs = []
        # past the last anchor only its own offset holds: an earlier one would pull a battleground's number into the list
        for i in (k, k + 1, k - 1, k + 2) if k < len(self.anc) - 1 else (k,):
            if 0 <= i < len(self.anc) and self.anc[i][1] not in offs and \
                    (self.anc[i][0] not in self.lone or abs(num - self.anc[i][0]) <= 3):
                offs.append(self.anc[i][1])
        h = hero.lower() if hero else None
        allowed = OK_TYPES.get(kind)
        best = None
        inside = False           # a listed effect was there (only absent heroes'): unknown, not the battleground's
        for rank, o in enumerate(offs):
            for d in (0, 1, -1, 2, -2, 3, -3):
                j = num - o - 1 + d
                if not 0 <= j < len(self.order):
                    continue
                n = self.order[j]
                inside = True
                if self.absent and self.owner.get(n) in self.absent:
                    continue
                ok = type_ok(n, self.types.get(n), kind) and not (avoid and avoid(n))
                if d and not ok:
                    continue
                score = (not ok, not (h and (h in n.lower() or h == self.owner.get(n))), abs(d), rank)
                if best is None or score < best[0]:
                    best = (score, n)
        if kind == 3 and best and best[0][0] and avoid and avoid(best[1]):
            # nothing near fits and the nearest is an effect of a talent he did not pick: a wrong name for sure
            # (Deckard's heal read as DeckardLorenadoCreateUnit without Lorenado), not a hint
            return f"?{num}"
        if best and best[0][0] and best[0][1] and self.types.get(best[1]):
            # the only fit can't make this record (a damage record on a "Set" effect) and isn't even the caster
            # hero's: unknown, not a made-up name. A wrong-typed effect of the hero itself is kept - its name still
            # tells the ability (XalatathVoidVolleyPrepSet -> Void Volley; 2026-12-10, 97039-98348 Diablo / Johanna)
            return f"?{num}"
        return best[1] if best else f"?{num}" if inside else f"#{num}"


def hero_units(recs, players, taken=None, not_heroes=()):
    """taken: {player: the replay's DamageTaken score}. Hero-like units of a player (Abathur's Monstrosity and his
    Ultimate Evolution clone, an ally hit under Abathur's number while his Symbiote rides it) pass the healing test too
    but are not his hero: of a player's candidates the set whose damage taken comes closest to his score is kept
    (one unit for most heroes, two for D.Va, three for the Vikings). Checked: Abathur 23,307 -> about his 123; hero
    damage of the other team then matches the score for more heroes."""
    hu = _hero_units(recs, players)
    # units seen dying as a non-hero type (every-unit death reader) can't be the hero
    lost = {p for p in players if any(u[1] == p for u in hu & set(not_heroes))}
    hu -= set(not_heroes)
    if not taken:
        return hu
    import itertools
    dv, dall = collections.Counter(), collections.Counter()
    for r in recs:
        if r["kind"] == 0 and r["tgt"][1] in players:
            dall[r["tgt"]] += r["amt"].get(96, 0)
            if r["tgt"] in hu or r["tgt"][1] in lost:
                dv[r["tgt"]] += r["amt"].get(96, 0)
    out = set()
    for p in players:
        mine = sorted((u for u in hu if u[1] == p), key=lambda u: -dv[u])
        s = taken.get(p)
        if not s:       # scored no damage taken while the others did: never hit, so whatever was hit is his clone / Locusts
            continue    # (Abathur; 2026-12-14, 2 games: the other team's hero damage +8 - 15 % -> 0 - 1 %)
        if p in lost and s:     # its candidates were summons: the unit number whose damage taken is nearest (a
            # number is reused after a unit dies, so a hero hit rarely - Abathur - can share one with later Locusts)
            rest = [u for u in dv if u[1] == p]
            if rest and not any(abs(dv[u] - s) <= 0.2 * s for u in mine):
                mine = [min(rest, key=lambda u: abs(dv[u] - s))]
        if s and not any(abs(dv[u] - s) <= 0.2 * s for u in mine) and abs(sum(dv[u] for u in mine) - s) > 0.2 * s:
            # no candidate takes about his score: a hero that can't be healed (Deathwing: 10 healing records in 874 hits)
            # fails the healing test while another form of his passes -> the unit of his whose damage taken is nearest
            # (or a mech that isn't, D.Va: her mech 13 healing records in 486 hits -> the pilot alone was kept)
            rest = sorted((u for u in dall if u[1] == p), key=lambda u: -dall[u])[:5]
            if rest:
                near = min((c for n in range(1, len(rest) + 1) for c in itertools.combinations(rest, n)),
                           key=lambda c: (abs(sum(dall[u] for u in c) - s), len(c)))
                if abs(sum(dall[u] for u in near) - s) <= 0.2 * s:
                    mine = list(near)
                    for u in near:
                        dv[u] = dall[u]          # (2026-12-09, Braxis Holdout 97771: Deathwing damage taken 0 -> 58,225 of 58,782)
        if not s or len(mine) <= 1 or len(mine) > 10:
            out.update(mine)
            continue
        best = min((c for n in range(1, len(mine) + 1) for c in itertools.combinations(mine, n)),
                   key=lambda c: (abs(sum(dv[u] for u in c) - s), -len(c)))
        out.update(best)
    return out


def _hero_units(recs, players):
    """{(unit, player)} that are heroes: a "full" copy keeps the history of summons too (same player). Only hero unit
    types keep a healing history, so a hero unit (any form: Alexstrasza's dragon too) has healing records for at least
    5% of its damage records; summons have none or a stray one. Checked: hero damage = score within 1-6% (2 games)."""
    h = collections.Counter(r["tgt"] for r in recs if r["kind"] == 2 and r["tgt"][1] in players)
    d = collections.Counter(r["tgt"] for r in recs if r["kind"] == 0 and r["tgt"][1] in players)
    hu = {u for u in set(h) | set(d) if h[u] >= 0.05 * d[u] and h[u]}
    # a hero that heals only by lifesteal (Illidan: 22 healing records for 788 hits) misses the 5%: a player left with
    # no hero unit gets his most-hit unit (no damage taken / death recap for him otherwise)
    for p in players:
        if not any(u[1] == p for u in hu):
            mine = [u for u in d if u[1] == p]
            if mine:
                hu.add(max(mine, key=lambda u: d[u]))
    return hu
