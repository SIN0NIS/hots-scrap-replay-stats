# The dying hero's effect history, read at the moment of death (tested in 세부통계_죽음기록보존, 2026-12-08).
#
# Why: the engine keeps effect history on the unit that was hit and frees a hero's entries when he dies. The stats
# collect them from the keyframes the game writes every 10 s, so hits a hero took after the last keyframe and before
# dying are lost (Silver City 2026-12-07: Kael'thas Flamestrike 109 hero hits, 102 caught; the gaps sit at enemy
# deaths). Blizzard's death recap reads that history right then (libGame_gf_DeathRecapPopulateDeathRecapDataForPlayer,
# at most 30 entries / 9.9 s): just before it, a function of ours reads the whole recent history once more and
# writes it into an int array + a string array that the next keyframes carry out.
#
# Mode "own": our own UnitEffectHistory(hero, 0) (every entry, newest first, stopped at 12 s). Blizzard's call (30
# entries; its recap arrays are sized for 30) is left exactly as it is. Read only: no point, no unit made.
# Whether this keeps the same game is what the test playback checks (pos_script.py's rule: one more point = another
# game; nothing like that here, but an effecthistory handle is new).
#
# Int array: [MAGIC, count, entries * W]  ring of N entries; entry =
#   seq, dead player, mission time * 4096, kind (0 damage / 2 healing / 9 other), origin player, caster owner,
#   caster is that player's hero (1/0), amounts * 4096: DamageAttempted, Damaged, LifeChanged, BehaviorShield,
#   Healed, LifeLeeched, LifeAttempted (record offsets +96 +32 +56 +92 +44 +68 +100)
# String array (same ring slot): "SNSTE<seq>:<effect>:<root effect>;"
import re, json, gzip, struct, pathlib, collections

MAGIC = 1397641300          # "TDNS"-ish marker, the first int of the block
N = 400                     # ring entries
W = 14                      # ints per entry
AMTS = [96, 32, 56, 92, 44, 68, 100]
PRESETS = ["c_effectAmountDamageAttempted", "c_effectAmountDamaged", "c_effectAmountLifeChanged",
           "c_effectAmountBehaviorShield", "c_effectAmountHealed", "c_effectAmountLifeLeeched",
           "c_effectAmountLifeAttempted"]
WINDOW = 12.0               # seconds back from the death (keyframes are 10 s apart)
FILE = "dth.json.gz"
HOOK_FUNC = "void libGame_gf_DeathRecapPopulateDeathRecapDataForPlayer (unit lp_playerHero, int lp_deadPlayer) {"
HOOK_AT = "    lv_currentTime = GameGetMissionTime();"


def galaxy(nl):
    amt = "".join(f"""        libSNST_gv_dth[lv_b + {7 + k}] = libSNST_gf_DthQ(EffectHistoryGetAmountFixed(lv_h, lv_i, {p}, false));
""" for k, p in enumerate(PRESETS))
    g = f"""// ---- SinonisDeath: the dying hero's effect history at the moment of death (tools/dth_script.py). Read only ----
int[{2 + N * W}] libSNST_gv_dth;
string[{N}] libSNST_gv_dthE;

int libSNST_gf_DthQ (fixed lp_v) {{
    int lv_i;

    int lv_g;
    fixed lv_v;

    lv_g = 1;
    lv_v = lp_v;
    if (lv_v < 0.0) {{
        lv_g = -1;
        lv_v = -lv_v;
    }}
    lv_i = FixedToInt(lv_v);
    return lv_g * (lv_i * 4096 + FixedToInt((lv_v - IntToFixed(lv_i)) * 4096.0));
}}

void libSNST_gf_DthRead (unit lp_hero, int lp_dead, fixed lp_now) {{
    effecthistory lv_h;
    int lv_n;
    int lv_i;
    int lv_s;
    int lv_b;
    int lv_o;
    int lv_ty;
    fixed lv_t;
    unit lv_u;

    if (lp_hero == null) {{
        return;
    }}
    lv_h = UnitEffectHistory(lp_hero, 0);
    lv_n = EffectHistoryCount(lv_h);
    libSNST_gv_dth[0] = {MAGIC};
    lv_i = 1;
    while (lv_i <= lv_n) {{
        lv_t = EffectHistoryGetTime(lv_h, lv_i);
        if ((lp_now - lv_t) > {WINDOW}) {{
            break;
        }}
        lv_s = libSNST_gv_dth[1];
        libSNST_gv_dth[1] += 1;
        lv_b = 2 + {W} * ModI(lv_s, {N});
        lv_ty = 9;
        if (EffectHistoryGetType(lv_h, lv_i) == c_effectHistoryDamage) {{
            lv_ty = 0;
        }}
        else if (EffectHistoryGetType(lv_h, lv_i) == c_effectHistoryHealing) {{
            lv_ty = 2;
        }}
        lv_u = EffectHistoryGetUnitByLocation(lv_h, lv_i, c_effectUnitCaster);
        lv_o = 0;
        if (lv_u != null) {{
            lv_o = UnitGetOwner(lv_u);
        }}
        libSNST_gv_dth[lv_b] = lv_s + 1;
        libSNST_gv_dth[lv_b + 1] = lp_dead;
        libSNST_gv_dth[lv_b + 2] = libSNST_gf_DthQ(lv_t);
        libSNST_gv_dth[lv_b + 3] = lv_ty;
        libSNST_gv_dth[lv_b + 4] = EffectHistoryGetOriginPlayerID(lv_h, lv_i);
        libSNST_gv_dth[lv_b + 5] = lv_o;
        libSNST_gv_dth[lv_b + 6] = 0;
        if ((lv_o >= 1) && (lv_o <= 10) && (lv_u != null)) {{
            if (lv_u == libGame_gv_players[lv_o].lv_heroUnit) {{
                libSNST_gv_dth[lv_b + 6] = 1;
            }}
        }}
{amt}        libSNST_gv_dthE[ModI(lv_s, {N})] = "SNSTE" + IntToString(lv_s + 1) + ":" + (EffectHistoryGetEffect(lv_h, lv_i, c_effectHistoryEffectCurrent)) + ":" + (EffectHistoryGetEffect(lv_h, lv_i, c_effectHistoryEffectRoot)) + ";";
        lv_i += 1;
    }}
}}

"""
    bad = sorted({c for c in g if ord(c) > 127})
    if bad:
        raise SystemExit(f"non-ASCII in generated Galaxy: {bad}")
    return g.replace("\n", nl)


def patch(src, nl):
    """GameLib text -> the same with our reader before Blizzard's death recap and one call in it"""
    if src.count(HOOK_FUNC) != 1:
        raise SystemExit("GameLib: death recap function not found once")
    i = src.index(HOOK_FUNC)
    j = src.index(HOOK_AT, i)
    if src.find(nl + "}" + nl, i, j) != -1:
        raise SystemExit("GameLib: the death recap function changed shape")
    j += len(HOOK_AT) + len(nl)
    return src[:i] + galaxy(nl) + src[i:j] + "    libSNST_gf_DthRead(lp_playerHero, lp_deadPlayer, lv_currentTime);" + nl + src[j:]


# ---- reading back ----------------------------------------------------------------------------------
STR = re.compile(rb"SNSTE(\d+):([A-Za-z0-9_@#]*):([A-Za-z0-9_@#]*);")


def block(b):
    """one keyframe -> {seq: entry dict}"""
    out = {}
    v, i = None, -1
    while True:     # the marker also sits elsewhere (the code's constant): take the block that reads as one
        i = b.find(struct.pack("<i", MAGIC), i + 1)
        if i < 0 or len(b) < i + 4 * (2 + N * W):
            return out
        c = struct.unpack_from(f"<{2 + N * W}i", b, i)
        if 0 < c[1] < 10 ** 7 and all(c[2 + W * k] in (0, k + 1 + N * ((c[1] - 1 - k) // N)) for k in range(min(c[1], N))):
            v = c
            break
    names = {int(m.group(1)): (m.group(2).decode(), m.group(3).decode()) for m in STR.finditer(b)}
    for k in range(min(v[1], N)):
        e = v[2 + W * k: 2 + W * (k + 1)]
        seq = e[0]
        if seq <= 0:
            continue
        nm = names.get(seq)
        out[seq] = {"dead": e[1], "t": e[2], "kind": e[3], "origin": e[4], "owner": e[5], "hero": e[6],
                    "amt": {a: e[7 + j] / 4096 for j, a in enumerate(AMTS) if e[7 + j]},
                    "effect": nm[0] if nm else None, "root": nm[1] if nm else None}
    return out


def add(store, b):
    """store: {"<seq>": entry} — every keyframe's ring, merged (an entry with its name wins)"""
    for pre, fn in (("", block), ("u", ublock)):      # "u<seq>": the every-unit reader
        try:
            for s, e in fn(b).items():
                k = pre + str(s)
                if k not in store or (e["effect"] and not store[k].get("effect")):
                    store[k] = e
        except Exception:
            pass
    return store


def save(store, folder):
    tmp = pathlib.Path(folder) / (FILE + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(store, separators=(",", ":")).encode("ascii"), 9, mtime=0))
    tmp.replace(pathlib.Path(folder) / FILE)


def load(folder):
    f = pathlib.Path(folder) / FILE
    try:
        st = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
        for e in st.values():           # JSON keeps the amount slots as text
            e["amt"] = {int(k): v for k, v in e["amt"].items()}
        return st
    except (OSError, ValueError):
        return {}


# ---- merging into the keyframe records --------------------------------------------------------------
def _num_of(names):
    """effect id -> internal effect number (the inverse of effect_history.Names, checked both ways)"""
    cache = {}
    pos = {n: i + 1 for i, n in enumerate(names.order)}
    inv_exact = {n: v for v, n in names.exact.items()}

    def f(eff):
        if eff in cache:
            return cache[eff]
        got = inv_exact.get(eff)
        if got is None and eff in pos:
            # the offsets of the anchors nearest this effect's place in the list, nearest first
            offs = []
            for v, o in sorted(names.anc, key=lambda a: abs(a[0] - a[1] - pos[eff])):
                if o not in offs:
                    offs.append(o)
                if len(offs) == 4:
                    break
            for g in (pos[eff] + o for o in offs):
                for d in (0, 1, -1, 2, -2):
                    if names(g + d) == eff:
                        got = g + d
                        break
                if got is not None:
                    break
        cache[eff] = got
        return got
    return f


def merge(recs, store, build):
    """recs: the keyframe records (effect_history format). Adds each death entry no keyframe caught.
    Returns (records, report)."""
    import effect_history as EH
    if not store:
        return recs, {"entries": 0}
    names = EH.Names(build)
    guess = _num_of(names)
    # numbers this playback's records really use, named the way the stats name them (type-checked by kind)
    used = collections.defaultdict(collections.Counter)
    for r in recs:
        used[names(r["effect"], None, r["kind"])][r["effect"]] += 1
    num = lambda eff: used[eff].most_common(1)[0][0] if used.get(eff) else guess(eff)
    # the dead hero's record unit, and each player's hero unit: the unit most hit / most hitting as that player
    tg = collections.Counter(r["tgt"] for r in recs if 1 <= r["tgt"][1] <= 10)
    sr = collections.Counter(r["src"] for r in recs if 1 <= r["src"][1] <= 10)
    hero_u = {}
    for (u, p), n in (tg + sr).most_common():
        hero_u.setdefault(p, u)
    # mission time -> record loop: the offset that lines up most death entries with keyframe records
    idx = collections.defaultdict(list)
    for r in recs:
        idx[(r["effect"], r["tgt"][1], round(r["amt"].get(96, r["amt"].get(44, 0)), 2))].append(r["loop"])
    hstore = {k: e for k, e in store.items() if not k.startswith("u")}
    ents = [e for e in hstore.values() if e.get("effect")]
    offs = collections.Counter()
    for e in ents:
        n = num(e["effect"])
        a = round(e["amt"].get(96, e["amt"].get(44, 0)), 2)
        for lp in idx.get((n, e["dead"], a), []):
            offs[round(lp - e["t"] / 4096 * 16)] += 1
    off = offs.most_common(1)[0][0] if offs else 0
    have = collections.Counter((r["effect"], r["tgt"][1], r["loop"], round(r["amt"].get(96, 0), 2), round(r["amt"].get(44, 0), 2))
                               for r in recs)
    out, added, unnamed, unknown = list(recs), 0, 0, 0
    seen = collections.Counter()
    for e in sorted(ents + [e for e in hstore.values() if not e.get("effect")], key=lambda e: e["t"]):
        if not e.get("effect"):
            unnamed += 1
            continue
        n = num(e["effect"])
        if n is None:
            unknown += 1
            continue
        loop = round(e["t"] / 4096 * 16) + off
        k = (n, e["dead"], loop, round(e["amt"].get(96, 0), 2), round(e["amt"].get(44, 0), 2))
        hit = None
        for d in (0, -1, 1):
            kk = (k[0], k[1], k[2] + d, k[3], k[4])
            if have[kk] > seen[kk]:
                hit = kk
                break
        if hit:
            seen[hit] += 1
            continue
        p = e["owner"] or e["origin"]
        src = (hero_u.get(p, 65534) if e["hero"] else 65534, p)
        out.append(dict(kind=e["kind"], abil=65535, root=num(e["root"]) or n, effect=n, behavior=65535, loop=loop,
                        amt={a: v for a, v in e["amt"].items()}, src=src, tgt=(hero_u.get(e["dead"], 65534), e["dead"])))
        added += 1
    urep = _umerge(out, recs, store, num, off, hero_u)
    out.sort(key=lambda r: r["loop"])
    return out, {"entries": len(store), "matched": sum(seen.values()), "added": added, "offset": off,
                 "offset_votes": offs.most_common(3), "unnamed": unnamed, "unknown_effect": unknown, "units": urep}


def _umerge(out, recs, store, num, off, hero_u):
    """the every-unit reader's entries ("u<seq>"), added to out in place. A dead unit's entries (same tag + death
    time) are matched to the keyframe unit of the same owner they overlap most (effect, loop +-1, amount); only what
    that unit's keyframe records lack is added, under that unit. No overlap: the unit was never in a keyframe ->
    all of it, under (tag, owner). A group the hero reader already has (a player's death) is skipped."""
    ents = [e for k, e in store.items() if k.startswith("u") and e.get("effect")]
    if not ents:
        return {"entries": 0}
    A = lambda e: round(e["amt"].get(96, e["amt"].get(44, 0)), 2)
    heroes = collections.Counter((e["dead"], e["t"], e["effect"], A(e)) for k, e in store.items() if not k.startswith("u") and e.get("effect"))
    idx = collections.defaultdict(collections.Counter)      # (owner, effect, loop, amount) -> {unit: n}
    for r in recs:
        idx[(r["tgt"][1], r["effect"], r["loop"], round(r["amt"].get(96, r["amt"].get(44, 0)), 2))][r["tgt"]] += 1
    groups = collections.defaultdict(list)
    for e in ents:
        groups[(e["tag"], e["died"])].append(e)
    rep = collections.Counter()
    heroic, utype, life = set(), {}, collections.defaultdict(list)
    todo, share = [], collections.defaultdict(collections.Counter)
    for (tag, died), g in sorted(groups.items(), key=lambda kv: kv[0][1]):
        owner = g[0]["dead"]
        if sum(1 for e in g if heroes[(e["dead"], e["t"], e["effect"], A(e))]) * 2 >= len(g):
            rep["groups_hero_reader"] += 1
            continue
        keyed = []
        for e in g:
            n = num(e["effect"])
            if n is None:
                rep["unknown_effect"] += 1
                continue
            keyed.append((e, n, round(e["t"] / 4096 * 16) + off, A(e)))
        votes = collections.Counter()
        for e, n, lp, a in keyed:
            for d in (0, -1, 1):
                us = idx.get((owner, n, lp + d, a))
                if us:
                    for u in us:
                        votes[u] += 1
                    break
        todo.append((tag, died, g, owner, keyed, votes))
        if votes and g[0].get("utype"):
            share[owner, g[0]["utype"]].update(votes)
    # a record's unit number is the unit's type: one number a type. A summon that died in the same splash as its hero
    # (same loop, same amount) also overlaps the hero's number: the type goes to the number all its deaths overlap most
    # (2026-12-12: Probius's own number read as ProbiusPhotonCannon -> the cannon taken for the hero, Genji's hero
    # damage 8% short)
    for tag, died, g, owner, keyed, votes in todo:
        own = share.get((owner, g[0].get("utype")))
        if own:
            top = own.most_common(1)[0][0]
            votes = collections.Counter({u: n for u, n in votes.items() if u == top})
        unit = votes.most_common(1)[0][0] if votes else None
        used = collections.Counter()
        tgt = unit or (tag, owner)
        if g[0].get("heroic"):
            heroic.add(tgt)
        if g[0].get("utype"):
            utype[tgt] = g[0]["utype"]
            life[tgt].append((round(died / 4096 * 16) + off, g[0]["utype"]))
        rep["groups_matched" if unit else "groups_new"] += 1
        for e, n, lp, a in keyed:
            if unit:
                hit = None
                for d in (0, -1, 1):
                    k = (owner, n, lp + d, a)
                    if idx.get(k, {}).get(unit, 0) > used[k]:
                        hit = k
                        break
                if hit:
                    used[hit] += 1
                    rep["matched"] += 1
                    continue
            p = e["owner"] or e["origin"]
            src = (hero_u.get(p, 65534) if e["hero"] else 65534, p)
            out.append(dict(kind=e["kind"], abil=65535, root=num(e["root"]) or n, effect=n, behavior=65535, loop=lp,
                            amt=dict(e["amt"]), src=src, tgt=tgt))
            rep["added"] += 1
    rep["entries"] = len(ents)
    rep["heroic_units"] = len(heroic)
    HEROIC.clear()
    HEROIC.update(heroic)
    UTYPE.clear()
    UTYPE.update(utype)
    LIFE.clear()
    LIFE.update({u: sorted(v) for u, v in life.items()})
    return dict(rep)


HEROIC = set()      # units the every-unit reader saw with the Heroic attribute (last merge): Molten Core, clones, images
UTYPE = {}          # record unit -> its unit type, for the units the every-unit reader saw die (last merge)
LIFE = {}           # record unit -> [(death loop, unit type)]: a unit number is reused after a death, so a record on
                    # it at loop L belongs to the first death at or after L (none: a unit still alive at the end)


def type_at(unit, loop):
    """the unit type a record unit number had at that loop (None: not seen dying after it)"""
    v = LIFE.get(unit)
    if not v:
        return None
    import bisect
    i = bisect.bisect_left(v, (loop - 2, ""))
    return v[i][1] if i < len(v) else None


def not_heroes():
    """record units known (from their death) not to be a hero: Abathur's Monstrosity, Locusts, summons"""
    return {u for u, t in UTYPE.items() if not t.startswith("Hero")}


def patch_bytes(raw):
    bom = raw.startswith(b"\xef\xbb\xbf")
    src = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in src else "\n"
    return (b"\xef\xbb\xbf" if bom else b"") + upatch(patch(src, nl), nl).encode("utf-8")


# ---- 2nd reader: EVERY unit that dies (2026-12-08) ---------------------------------------------------
# Why: the hero reader above runs only when a player dies. Anything else that dies frees its history the same way:
# Ragnaros's Molten Core (a hero for quests and the score: Kael'thas 107 of 109), D.Va's mech, a single Viking,
# Abathur's clone, Samuro's images, Misha, Nova's decoy, minions (only 39% of the siege damage was caught: they die
# between two keyframes), mercenaries. Blizzard's libGame_gt_ExperienceGlobeSpawn runs on every unit death (event
# null): one call of ours goes in after its variables are set, before its conditions. No new trigger, no point.
# Kept: the unit's last 12 s; for units no player owns only the entries a player caused (no minion-vs-minion).
# Int ring [UMAGIC, count, entries * UW]; entry = seq, owner, hit time * 4096, kind, origin, caster owner,
# caster is that player's hero, 7 amounts * 4096 (as above), unit tag, Heroic attribute (1/0), death time * 4096.
# String (same slot): "SNSTU<seq>:<effect>:<root effect>:<unit type>;"
UMAGIC = 1397642580
UN = 3000
UW = 17
UHOOK_FUNC = "bool libGame_gt_ExperienceGlobeSpawn_Func (bool testConds, bool runActions) {"
UHOOK_AT = "    lv_killingPlayer = libNtve_gf_KillingPlayer();"


def ugalaxy(nl):
    amt = "".join(f"""        libSNST_gv_uth[lv_b + {7 + k}] = libSNST_gf_UthQ(EffectHistoryGetAmountFixed(lv_h, lv_i, {p}, false));
""" for k, p in enumerate(PRESETS))
    g = f"""// ---- SinonisDeath 2: every dying unit's effect history at the moment of death (tools/dth_script.py). Read only ----
int[{2 + UN * UW}] libSNST_gv_uth;
string[{UN}] libSNST_gv_uthE;

int libSNST_gf_UthQ (fixed lp_v) {{
    int lv_i;
    int lv_g;
    fixed lv_v;

    lv_g = 1;
    lv_v = lp_v;
    if (lv_v < 0.0) {{
        lv_g = -1;
        lv_v = -lv_v;
    }}
    lv_i = FixedToInt(lv_v);
    return lv_g * (lv_i * 4096 + FixedToInt((lv_v - IntToFixed(lv_i)) * 4096.0));
}}

void libSNST_gf_UthRead (unit lp_u, int lp_owner) {{
    effecthistory lv_h;
    int lv_n;
    int lv_i;
    int lv_s;
    int lv_b;
    int lv_o;
    int lv_r;
    int lv_ty;
    int lv_tag;
    int lv_hr;
    int lv_dt;
    fixed lv_now;
    fixed lv_t;
    unit lv_c;
    string lv_ut;

    if (lp_u == null) {{
        return;
    }}
    lv_h = UnitEffectHistory(lp_u, 0);
    lv_n = EffectHistoryCount(lv_h);
    if (lv_n <= 0) {{
        return;
    }}
    lv_now = GameGetMissionTime();
    lv_dt = libSNST_gf_UthQ(lv_now);
    lv_tag = UnitGetTag(lp_u);
    lv_ut = UnitGetType(lp_u);
    lv_hr = 0;
    if (UnitTypeTestAttribute(lv_ut, c_unitAttributeHeroic)) {{
        lv_hr = 1;
    }}
    libSNST_gv_uth[0] = {UMAGIC};
    lv_i = 1;
    while (lv_i <= lv_n) {{
        lv_t = EffectHistoryGetTime(lv_h, lv_i);
        if ((lv_now - lv_t) > {WINDOW}) {{
            break;
        }}
        lv_c = EffectHistoryGetUnitByLocation(lv_h, lv_i, c_effectUnitCaster);
        lv_o = 0;
        if (lv_c != null) {{
            lv_o = UnitGetOwner(lv_c);
        }}
        lv_r = EffectHistoryGetOriginPlayerID(lv_h, lv_i);
        if (((lp_owner >= 1) && (lp_owner <= 10)) || ((lv_o >= 1) && (lv_o <= 10)) || ((lv_r >= 1) && (lv_r <= 10))) {{
            lv_s = libSNST_gv_uth[1];
            libSNST_gv_uth[1] += 1;
            lv_b = 2 + {UW} * ModI(lv_s, {UN});
            lv_ty = 9;
            if (EffectHistoryGetType(lv_h, lv_i) == c_effectHistoryDamage) {{
                lv_ty = 0;
            }}
            else if (EffectHistoryGetType(lv_h, lv_i) == c_effectHistoryHealing) {{
                lv_ty = 2;
            }}
            libSNST_gv_uth[lv_b] = lv_s + 1;
            libSNST_gv_uth[lv_b + 1] = lp_owner;
            libSNST_gv_uth[lv_b + 2] = libSNST_gf_UthQ(lv_t);
            libSNST_gv_uth[lv_b + 3] = lv_ty;
            libSNST_gv_uth[lv_b + 4] = lv_r;
            libSNST_gv_uth[lv_b + 5] = lv_o;
            libSNST_gv_uth[lv_b + 6] = 0;
            if ((lv_o >= 1) && (lv_o <= 10) && (lv_c != null)) {{
                if (lv_c == libGame_gv_players[lv_o].lv_heroUnit) {{
                    libSNST_gv_uth[lv_b + 6] = 1;
                }}
            }}
{amt}            libSNST_gv_uth[lv_b + 14] = lv_tag;
            libSNST_gv_uth[lv_b + 15] = lv_hr;
            libSNST_gv_uth[lv_b + 16] = lv_dt;
            libSNST_gv_uthE[ModI(lv_s, {UN})] = "SNSTU" + IntToString(lv_s + 1) + ":" + (EffectHistoryGetEffect(lv_h, lv_i, c_effectHistoryEffectCurrent)) + ":" + (EffectHistoryGetEffect(lv_h, lv_i, c_effectHistoryEffectRoot)) + ":" + lv_ut + ";";
        }}
        lv_i += 1;
    }}
}}

"""
    bad = sorted({c for c in g if ord(c) > 127})
    if bad:
        raise SystemExit(f"non-ASCII in generated Galaxy: {bad}")
    return g.replace("\n", nl)


def upatch(src, nl):
    """+ the every-unit reader before Blizzard's ExperienceGlobeSpawn and one call in it (after its variables)"""
    if src.count(UHOOK_FUNC) != 1:
        raise SystemExit("GameLib: ExperienceGlobeSpawn not found once")
    i = src.index(UHOOK_FUNC)
    j = src.index(UHOOK_AT, i)
    if src.find(nl + "}" + nl, i, j) != -1:
        raise SystemExit("GameLib: ExperienceGlobeSpawn changed shape")
    j += len(UHOOK_AT) + len(nl)
    return src[:i] + ugalaxy(nl) + src[i:j] + "    libSNST_gf_UthRead(lv_unit, lv_unitOwner);" + nl + src[j:]


USTR = re.compile(rb"SNSTU(\d+):([A-Za-z0-9_@#]*):([A-Za-z0-9_@#]*):([A-Za-z0-9_@#]*);")


def ublock(b):
    """one keyframe -> {seq: entry dict} of the every-unit reader"""
    out = {}
    v, i = None, -1
    while True:
        i = b.find(struct.pack("<i", UMAGIC), i + 1)
        if i < 0 or len(b) < i + 4 * (2 + UN * UW):
            return out
        c = struct.unpack_from(f"<{2 + UN * UW}i", b, i)
        if 0 < c[1] < 10 ** 8 and all(c[2 + UW * k] in (0, k + 1 + UN * ((c[1] - 1 - k) // UN)) for k in range(min(c[1], UN))):
            v = c
            break
    names = {int(m.group(1)): (m.group(2).decode(), m.group(3).decode(), m.group(4).decode()) for m in USTR.finditer(b)}
    for k in range(min(v[1], UN)):
        e = v[2 + UW * k: 2 + UW * (k + 1)]
        seq = e[0]
        if seq <= 0:
            continue
        nm = names.get(seq)
        out[seq] = {"dead": e[1], "t": e[2], "kind": e[3], "origin": e[4], "owner": e[5], "hero": e[6],
                    "amt": {a: e[7 + j] / 4096 for j, a in enumerate(AMTS) if e[7 + j]},
                    "tag": e[14], "heroic": e[15], "died": e[16],
                    "effect": nm[0] if nm else None, "root": nm[1] if nm else None, "utype": nm[2] if nm else None}
    return out
