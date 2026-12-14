# Quest talents -> the behavior that holds their stacks (dev PC only: reads the game XML in hots_xml).
#   <CTalent id="ThrallMaelstromWeapon"> ... <QuestData StackBehavior="ThrallMaelstromWeaponTokenCounter" TargetCount="60"/>
# 154 of 157 quests keep the count in a token-counter behavior on the hero (퀘스트 스택 조사.md, 2026-12-09); the
# playback reads it with UnitBehaviorCount (pos_script, "fullposq"). Three are counted by script variables instead
# (Azmodan / Kel'Thuzad / Samuro): no StackBehavior, left out.
#   python quest_table.py <build>     -> catalog_cal/<build>_quests.json  {talent: [behavior, target or null, max or null]}
import collections, re, sys, json, pathlib

HERE = pathlib.Path(__file__).parent
TAL = re.compile(r'<CTalent id="([^"]+)"[^>]*?(?:/>|>(.*?)</CTalent>)', re.S)
QD = re.compile(r'<QuestData\b([^>]*)/>')
ATTR = re.compile(r'(\w+)="([^"]*)"')
TOK = re.compile(r'<CBehaviorTokenCounter id="([^"]+)"[^>]*?(?:/>|>(.*?)</CBehaviorTokenCounter>)', re.S)
MAX = re.compile(r'<Max value="([^"]+)"')
CONST = re.compile(r'<const id="([^"]+)"[^>]*value="([^"]+)"')


def xml_root(build):
    import catalog_order as CO
    return CO.build_dir(build)


def table(build):
    root = pathlib.Path(xml_root(build))
    files = [f for f in root.rglob("*.xml") if "gamedata" in str(f).lower()]
    consts, quests, tokmax = {}, {}, {}
    for f in files:
        try:
            t = f.read_text("utf-8", errors="replace")
        except OSError:
            continue
        if "<const " in t:
            consts.update({k: v for k, v in CONST.findall(t)})
        if "QuestData" in t:
            for tid, body in TAL.findall(t):
                m = QD.search(body or "")
                if m:
                    a = dict(ATTR.findall(m.group(1)))
                    if a.get("StackBehavior"):
                        quests[tid] = [a["StackBehavior"], a.get("TargetCount")]
        if "CBehaviorTokenCounter" in t:
            for bid, body in TOK.findall(t):
                m = MAX.search(body or "")
                if m:
                    tokmax[bid] = m.group(1)

    def num(v):
        if v is None:
            return None
        v = consts.get(v, consts.get(v[1:], v)) if v.startswith("$") else v
        try:
            n = int(float(v))
        except ValueError:
            return None
        return n if 0 < n < 60000 else None          # 65535 / 9001 style "no real cap"
    return {t: [b, num(n), num(tokmax.get(b))] for t, (b, n) in sorted(quests.items())}


CAL = HERE / "catalog_cal"


# a goal in the talent's QuestData that the game doesn't use: the stacks' own milestones or no end at all
GOALS = {"ChenAccumulatingFlame": 80, "ArtanisProtectorOfAiur": None, "ZuljinArcaniteAxes": None,
         "StitchesHungryforMore": None, "ZagaraMasterySerratedSpines": None, "TyraelArdentRestoration": None,
         "RagnarosEmpowerSulfurasSulfurasHungers": 25}


def goals(table):
    """quests() with the goals to show: 13 talents' QuestData ask for more than the token can hold (Frostwolf Pack 7, Max
    6) and the reward comes at the Max - those never read as reached (2026-12-12)"""
    out = {}
    for t, (beh, target, cap) in table.items():
        if t in GOALS:
            target = GOALS[t]
        elif target and cap:
            target = min(target, cap)
        out[t] = [beh, target, cap]
    return out


def quests(build):
    """{talent: [behavior, target, max]} — dev: catalog_cal/<build>_quests.json (made from the XML once); shipped: the
    pack's "quests". Behavior names hardly change between patches: a build without its own table takes the nearest."""
    import gamedata
    build = int(build)
    if gamedata.mode() == "pack":
        try:
            q = gamedata.pack(build).get("quests")
            if q:
                return q
        except Exception:
            pass
        for b in sorted(gamedata.builds(), key=lambda b: abs(b - build))[:4]:   # each is a whole pack to unzip
            try:
                q = gamedata.pack(b).get("quests")
            except Exception:
                q = None
            if q:
                return q
        return {}
    p = CAL / f"{build}_quests.json"
    if not p.exists():
        try:
            p.write_text(json.dumps(table(build), ensure_ascii=True, indent=0), encoding="utf-8")
        except Exception:
            have = sorted(CAL.glob("*_quests.json"), key=lambda f: abs(int(f.name.split("_")[0]) - build))
            return json.loads(have[0].read_text("utf-8")) if have else {}
    return json.loads(p.read_text("utf-8"))


SLOTS = 4        # quests read per player (a hero picks at most a few)


def slots(replay, build):
    """the quest talents each player picks in this game (the replay's TalentChosen) -> {p: [[talent, behavior], ...]}"""
    import replay_analyze as RA
    q = quests(build)
    out = {}
    for t in sorted(RA.from_tracker(str(replay)).get("talents", []), key=lambda t: t["loop"]):
        p, tal = t["player"], t["talent"]
        if 1 <= p <= 10 and tal in q and re.fullmatch(r"[A-Za-z0-9_]+", q[tal][0]):
            s = out.setdefault(p, [])
            if len(s) < SLOTS and all(x[1] != q[tal][0] for x in s):
                s.append([tal, q[tal][0]])
    return out



# ---- estimate from hits (2026-12-10): reading the count in the playback makes the game drift (a string in the script),
# so a quest whose stacks come from "+n per hit of a damage effect" is counted from the hit records instead:
# CEffectModifyTokenCount(TokenId = the quest's behavior) found in the same set as a CEffectDamage, or under one.
# Others (takedowns, globes, kills, script-run) get no estimate. {talent: {"d": [damage effect ids], "v": n, "hero": bool}}
KIDS = ("EffectArray", "ImpactEffect", "AfterEffect", "LaunchEffect", "PeriodicEffectArray", "CaseArray", "CaseDefault",
        "AreaArray", "InitialEffect", "FinalEffect", "ExpireEffect", "Effect", "SearchEffect")


def build_rules(build):
    import adjust as AJ
    sys.path.insert(0, str(AJ.XML))
    from engine.catalog import Catalog
    root = next(p for p in AJ.XML.iterdir() if p.is_dir() and p.name.endswith("." + str(build)))
    cat = Catalog(str(root))
    cat.load()
    eff = {e for f, e in cat.entries if f == "Effect"}
    typ, kids, up = {}, {}, {}
    for e in eff:
        ch = AJ._chain(cat, "Effect", e)
        typ[e] = cat.entries[("Effect", e)][-1].tag
        ks = set()
        for el in cat.entries[("Effect", e)]:          # its own lines only: a parent's children are the parent's
            for x in el.iter():
                if x.tag in KIDS:
                    for a in ("value", "Effect"):
                        v = x.get(a)
                        if v in eff and v != e:
                            ks.add(v)
        kids[e] = ks
        for k in ks:
            up.setdefault(k, set()).add(e)
        if typ[e] == "CEffectModifyTokenCount":
            tok = val = op = None
            vals = []
            for el in ch:
                for x in el:
                    if x.tag == "TokenId": tok = x.get("value")
                    elif x.tag == "Value": val = x.get("value")
                    elif x.tag == "Operation": op = x.get("value")
                    elif x.tag == "ValidatorArray": vals.append(x.get("value") or "")
            typ[e] = ("tok", tok, val, op, vals)
    out = {}
    for tal, (beh, _tg, _mx) in table(build).items():
        adds = [e for e, t in typ.items() if isinstance(t, tuple) and t[1] == beh and (t[3] in (None, "Add"))
                and _num(t[2], 1) > 0]
        if not adds:
            continue
        dmg, v, hero = set(), None, False
        for e in adds:
            got = _hits(e, typ, kids, up)
            if not got:
                dmg = None
                break
            dmg |= got
            v = _num(typ[e][2], 1) if v is None else min(v, _num(typ[e][2], 1))
            hero |= any("Hero" in x for x in typ[e][4])
        if dmg and tal in VERIFIED:
            other = [t for t in typ.values() if isinstance(t, tuple) and t[1] == beh and not (t[3] in (None, "Add") and _num(t[2], 1) > 0)]
            out[tal] = {"d": sorted(dmg), "v": v, "hero": hero, "drop": int(bool(other))}   # drop: stacks also go down / reset
    return out


def _num(x, d):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _hits(e, typ, kids, up, depth=3):
    """the damage effects one application of the token effect e follows (siblings in a set, or a damage above it)"""
    lvl = {e}
    for _ in range(depth):
        nxt = set()
        for x in lvl:
            for p in up.get(x, ()):
                if typ.get(p) == "CEffectDamage":
                    return {p}
                sib = {k for k in kids.get(p, ()) if typ.get(k) == "CEffectDamage"}
                if sib and typ.get(p) == "CEffectSet":
                    return sib
                nxt.add(p)
        lvl = nxt
        if not lvl:
            break
    return set()


# checked against the true count read in the same playback (SINONIS_QTEST=quest, 2026-12-10, 5 games 98858):
# exact for these; others the rule gets wrong (Raynor 433 vs 49, Thrall Maelstrom 3 vs 71) or could not be checked.
# Only these are shown. Add one after the same check.
VERIFIED = {"GenjiShurikenShurikenMastery", "DiabloDevastatingCharge", "VarianLionsFangLionsMawQuest"}


LEARNED = HERE / "quest_rules.json"     # rules learned from playbacks that read the true count (quest_learn.py)


def learned():
    try:
        return json.loads(LEARNED.read_text("utf-8")).get("rules", {})
    except Exception:
        return {}


def rules(build):
    """the old hit rules (pack / catalog_cal) with the learned ones on top (quest_rules.json wins)"""
    out = dict(_rules(build))
    out.update(learned())
    for k in HERO_ONLY:
        if out.get(k, {}).get("t") == "HC":
            out[k] = {**out[k], "t": "H"}
    out.update(XML_RULES)
    return out


# read from the XML and checked against the game's own end screen (2026-12-12, Industrial District 2026-12-10 00.09.39:
# Veteran Marksman 100, Behemoth Armor 90 - both exact; the learned "+0.25 a hit" said 116 / 103). The stack comes with
# the 4th shot (Give 'Em Some Pepper, +125%) that hits a hero: the hits of at least 2.2 times the plain shot around then
_PEPPER = {"k": 0, "d": ["RaynorHeroWeaponDamage"], "t": "H", "m": "x", "x": 1.7, "v": 1, "drop": 0, "xml": 1}
XML_RULES = {"RaynorVeteranMarksman": _PEPPER, "RaynorBehemothArmor": _PEPPER}


def _H(d, **k):
    """a rule counting hits on enemy heroes"""
    return {"k": 0, "d": d if isinstance(d, list) else [d], "t": "H", "m": "n", "v": 1, "drop": 0, "xml": 1, **k}


# read from the XML and scored against the true counts of the ~100 test playbacks (2026-12-12): the mean error of each
# is 0 - 6 % (most under 2 %). "max seen" = the worst game where it is over 10 %.
_FS = ["HammerangDamage", "HammerangReturnDamage", "FalstadHammerangBOOMerangDamage"]
_LR = ["FalstadLightningRodInitialDamage", "FalstadLightningRodDamage"]
_CF = ["ChenBreathOfFireDamage", "ChenBreathOfFireDoTDamage"]
_FC = ["MalGanisFelClawsDamage", "MalGanisFelClawsThirdDamage"]
XML_RULES.update({
    "AnaShrikeVampiricRounds": _H("AnaRangedAttackDamage", m="ramp", need=5, dur=81, full=4),       # max seen .22
    "AnduinPiercingLight": _H("AnduinChastiseDamage", m="pair", by="s", dur=20),
    "AurielRepeatedOffenseDetainmentStrikeTalent": _H("AurielDetainmentStrikeStunHeroDamage", cap=6),
    "ChenAccumulatingFlame": _H(_CF, v=.25, **{"and": _H(_CF, m="fatal", dur=18, v=2)}),
    "ChromieSandBlastOnceAgainTheFirstTime": _H(["ChromieSandBlastDamage", "ChromieSandBlastPastAndFutureMeDamage"],
                                                dd=["reset"], lk=20, drop=1),
    "FalstadHammerangGatheringStorm": _H(_FS, dd=["sub", 8, [30, 80]], drop=1),
    "FalstadLightningRodDishonorableDischarge": _H(_LR, m="ramp", by="s", need=3, dur=128, rst=[_LR[0]],
                                                   **{"and": _H(_LR, m="fatal", dur=16, v=2)}),
    "GreymaneGilneanCocktailIncendiaryElixir": _H("GreymaneGilneanCocktailSpreadDamage"),
    "HanzoRedemption": _H("HanzoHeroWeaponDamage", m="pair", dur=160, dd=["sub", 3], drop=1),
    "HoggerBruteForce": _H("HoggerStaggeringBlowDamage", v=2, **{"and": _H("HoggerStaggeringBlowProcDamage", v=6)}),
    "HoggerJourneymanCooking": _H(["HoggerEzThroDynamiteDamage", "HoggerEzThroDynamiteDirectHitDamage"]),
    "LucioSoundwaveSubwoofer": _H("LucioSoundwaveDamage", m="burst", need=3, dur=16, v=3),
    "MalGanisFelClawsWillOfTichondrius": _H(_FC, v=.25, m="combo", fin=[_FC[1]], need=4, dur=32, bonus=1),
    "MalthaelBlackHarvest": _H("HeroGenericDummyInterruptDamage", m="mark", dur=64, per=16),
    "OrpheaGrowingNightmare": _H("OrpheaDreadFinalDamage", m="burst", need=3, dur=1),
    "OrpheaMindDevourer": _H(["OrpheaDreadLineDamage", "OrpheaDreadFinalDamage"]),
    "RehgarLightningShieldStormcaller": _H(["RehgarLightningShieldDamage", "RehgarLightningShieldElectricChargeTalentDamage",
                                            "RehgarLightningShieldTotemicMasteryTalentDamage"]),
    "StitchesGiftFromTheEmbalmer": _H("StitchesPutridBileDamage", dd=["reset"], drop=1),
    "StitchesUnderPressure": _H("StitchesVileGasDamage", v=1 / 6),
    "TassadarStaticCharge": _H("TassadarShockRayDamage", v=5, **{"and": _H("TassadarShockRayFocusedEnergiesTalentDamage", v=2)}),
    "ThrallFrostwolfPack": _H("ThrallFeralSpiritDamage", dd=["reset"], lk=6, drop=1),
    "XalatathVoidAdept": _H("XalatathDarkHeartRitualDetonationDamage", m="u"),                      # max seen .12
    "ZuljinArcaniteAxes": _H(["ZuljinTwinCleaveLeftDamage", "ZuljinTwinCleaveRightDamage"], m="gap", dur=4),
    # weapon hits + 10 a takedown (the replay's own)
    "ArtanisProtectorOfAiur": _H(["ArtanisWeaponDamage", "ArtanisTwinBladesAmateurOpponentDamage"],
                                 **{"and": {"k": "T", "d": ["H"], "v": 10}}),
    # the XML is plain, but no test playback had it
    "GallBombsAway": _H("GallRunicBlastImpactDamage"),
    "TyrandeMasteryLunarBlaze": _H("LunarFlareDamage", **{"and": _H("LunarFlareDamage", m="fatal", dur=48, v=1)}),
    "JunkratConcussionMineBonzerHits": _H("JunkratConcussionMineDamage",
                                          **{"and": _H("JunkratConcussionMineDamage", m="fatal", dur=48, v=3)}),
})
# quests the game's scripts raise on a hero takedown: counted from the replay's own takedowns = exact (the moments matched
# the true rises of the test playbacks, 2026-12-12). "dd": a death empties it
TAKEDOWN_QUESTS = {
    "TychusMasterAssassin": {"k": "T", "d": ["H"], "m": "n", "v": 1},
    "TracerUntouchable": {"k": "T", "d": ["H"], "m": "alive", "v": 1, "dd": ["reset"]},
    "ZuljinHeadhunter": {"k": "T", "d": ["H"], "m": "first", "v": 1},
}


# the hero's own quest (no talent: the "!" column of the game's talent panel). Rules read from the XML and checked against
# the numbers on that panel, filmed in normal playbacks (2026-12-12).
# hero -> [id, name ko, name en (the game's own), icon, goal, cap, rule]
_AT = "abilitytalents/storm_ui_icon_"
BASE_QUESTS = {
    "KelThuzad": ["!KelThuzad", "차디찬 어둠의 지배자", "Master of the Cold Dark", _AT + "kel'thuzad_powerofthecolddark.png", 30, 30,
                  _H(["KelThuzadFrostNovaRootDamage", "KelThuzadChainsDamage", "KelThuzadChainsLinkDamage"])],
    "Jaina": ["!Jaina", "동상", "Frostbite", _AT + "jaina_frostbite.png", 12000, 30000,
              _H(["JainaBlizzardDamageChilled", "JainaFrostboltDamageChilled", "JainaConeOfColdDamageChilled",
                  "JainaWaterElementalWeaponFrostbiteDamage", "JainaWaterElementalWeaponFrostbiteSplashDamage",
                  "JainaRingOfFrostImpactDamageChilled"], m="w")],
    "NexusHunter": ["!NexusHunter", "피의 분노", "Blood Rage", _AT + "nexushunter_w.png", 150, None,
                    _H("NexusHunterBloodRageDoTDamage")],
    "Medivh": ["!Medivh", "비전 균열", "Arcane Rift", _AT + "medivh_arcanemissile.png", 40, 40,
               _H("MedivhArcaneRiftDamage", dd=["reset"], lk=40, drop=1)],
    "Zuljin": ["!Zuljin", "도끼 맛 좀 보여줄까?", "You Want Axe?", _AT + "talent_seasonedmarksman.png", 30, None,
               _H("ZuljinWeaponDamage", v=.2, dd=["sub", 3], drop=1)],
    # +1 a hero hit. A death below 20: back to 0; above: -6, never below a milestone (20, 60) once reached (filmed: 40 -> 34, 72 -> 66)
    "Xalatath": ["!Xalatath", "공허의 속삭임", "Void Whispers", _AT + "xalatath_trait.png", 100, 100,
                 _H("XalatathVoidVolleyDamage", dd=["bands", [[60, 6, 60], [20, 6, 20], [0, 999, 0]]], lk=100, drop=1)],
    # first lash +1, second lash +2, every third basic attack on a hero +1; no goal
    "Whitemane": ["!Whitemane", "이글거리는 채찍", "Searing Lash", _AT + "whitemane_lash.png", None, None,
                  _H("WhitemaneSearingLashDamage", **{"and": [_H("WhitemaneSearingLashSecondStrikeDamage", v=2),
                                                              _H("WhitemaneWeaponDamage", v=1 / 3)]})],
}


def takedowns(trk):
    """{player: [(loop, victim, the player was alive)]} from the replay's PlayerDeath events"""
    out = collections.defaultdict(list)
    for x in trk.get("player_deaths", []):
        for p in x.get("killers", []):
            dl = max((d["loop"] for d in trk.get("deaths", []) if d["player"] == p and d["loop"] < x["loop"]), default=None)
            alive = dl is None or any(r["player"] == p and dl < r["loop"] <= x["loop"] for r in trk.get("revives", []))
            out[p].append((x["loop"], x["player"], alive))
    return out
# learned as "heroes and minions", but the XML's token effect has the TargetIsHero validator
HERO_ONLY = ("AlarakNegativelyCharged", "AnaShrikeVampiricRounds", "DiabloDevastatingCharge", "StukovFetidTouch")


def target(r, players, team):
    """the target class of a record: H enemy hero side, A ally side, C computer (minions, structures, lane mercs),
    N neutral (camps)"""
    tp = r["tgt"][1]
    if 1 <= tp <= 10:
        return "H" if tp in players and players[tp]["team"] != team else "A"
    return "C" if tp in (11, 12) else "N"


def _dmg(a):
    return a.get(96, 0) - a.get(92, 0) if a.get(96, 0) else 0


def kills(store, p, players):
    """{("K"|"T", class): [loops]} from a playback's death history (dth_script store): the units player p got the
    last hit on (K) or hit at all among the last hits (T: takedown-like). class: H hero (an enemy player's hero),
    M minion, R mercenary, S structure, O other (summons ...)"""
    groups = collections.defaultdict(list)
    for k, e in (store or {}).items():
        if k.startswith("u") and e.get("died"):
            groups[(e.get("tag"), e["died"])].append(e)
    out = collections.defaultdict(list)
    team = players.get(p, {}).get("team")
    for (tag, died), es in groups.items():
        ut = es[0].get("utype") or ""
        dead = es[0].get("dead")
        if ut.startswith("Hero") and dead in players:
            if players[dead]["team"] == team:
                continue
            c = "H"
        elif "Minion" in ut:
            c = "M"
        elif ut.startswith("Merc"):
            c = "R"
        elif ut.startswith("Town") or "Tower" in ut or "Fort" in ut or "Keep" in ut:
            c = "S"
        else:
            c = "O"
        lp = round(died / 4096 * 16)
        last = max(es, key=lambda e: e["t"])
        if last.get("owner") == p:
            out[("K", c)].append(lp)
        if any(e.get("owner") == p for e in es):
            out[("T", c)].append(lp)
    return out


def count(rule, recs, name_of, players, p, since, cap=None, dmgkey=None, deaths=(), dth=None, hu=None):
    """as _count2, plus rule["jb"] = [target, bonus]: the count jumps by bonus once it reaches the target"""
    cap = min(x for x in (cap, rule.get("cap")) if x) if cap or rule.get("cap") else cap
    ch = _count2(rule, recs, name_of, players, p, since, cap, dmgkey, deaths, dth, hu)
    jb = rule.get("jb")
    if not jb:
        return ch
    out, add = [], 0
    for lp, n in ch:
        if not add and n >= jb[0]:
            add = jb[1]
        out.append([lp, n + add])
    return out


def after_death(dd, n):
    """the count left after a death: see rule["dd"] in _count"""
    if dd[0] == "reset":
        return 0
    if dd[0] == "sub":          # ["sub", n, [checkpoints]]: never below a checkpoint once reached
        return max([0, n - dd[1]] + [c for c in (dd[2] if len(dd) > 2 else ()) if n >= c])
    if dd[0] == "bands":        # ["bands", [[from, minus, floor], ...]] highest first: what a death costs depends on the count
        return next((max(lo, n - sub) for at, sub, lo in dd[1] if n >= at), n)
    if dd[0] == "floor":
        return min(n // dd[1] * dd[1], dd[2] if len(dd) > 2 else n)
    if dd[0] == "cap":
        return min(n, dd[1])
    return int(n * dd[1])


def _count2(rule, recs, name_of, players, p, since, cap=None, dmgkey=None, deaths=(), dth=None, hu=None):
    """rule["and"]: a second stream adding to the same count (minion kills + takedowns ...);
    hu: the hero units {(unit, player)} (effect_history.hero_units) - a "H" target must be one of them, not a summon
    of an enemy player (Azmodan's demons, Probius's cannons: Convection read 82 for 67, 2026-12-12);
    rule["sp"]: a cast that spends the whole count (stream {"k", "d", "t"}, once per cast)"""
    if "and" not in rule and "sp" not in rule:
        return _count(rule, recs, name_of, players, p, since, cap, dmgkey, deaths, dth, hu)
    more = rule.get("and") or []           # one more stream, or a list of them
    chs = [_count({**r_, "dd": None, "and": None, "sp": None}, recs, name_of, players, p, since, None, dmgkey, (), dth, hu, True)
           for r_ in [rule] + (more if isinstance(more, list) else [more])]
    sp = []
    if rule.get("sp"):
        s_ = _count({**rule["sp"], "m": "u", "v": 1}, recs, name_of, players, p, since, None, dmgkey, (), dth, hu)
        sp = [lp for lp, _ in s_]
    # both as rises, merged in time; deaths and the cap applied on the sum
    ev = []
    for ch in chs:
        prev = 0
        for lp, n in ch:
            ev.append((lp, n - prev))
            prev = n
    dd = rule.get("dd")
    ev += [(x, None) for x in deaths if x >= since] if dd else []
    ev += [(x, "sp") for x in sp]
    n, out = 0, []
    for lp, dv in sorted(ev, key=lambda x: (x[0], isinstance(x[1], (str, type(None))))):
        if dv == "sp":
            n = 0
        elif dv is None and rule.get("lk") and n >= rule["lk"]:
            pass
        elif dv is None:
            n = after_death(dd, n)
        else:
            n = min(n + dv, cap) if cap else n + dv
        if not out or out[-1][1] != int(n + 1e-6):
            out.append([lp, int(n + 1e-6)])
    return out


def hero_deaths(store, players, team):
    """[(loop, player)]: the enemy heroes' deaths in a playback's death history"""
    got = {(e["died"], e.get("dead")) for k, e in (store or {}).items()
           if k.startswith("u") and e.get("died") and (e.get("utype") or "").startswith("Hero")
           and e.get("dead") in players and players[e["dead"]]["team"] != team}
    return sorted((round(d / 4096 * 16), p) for d, p in got)


def _count(rule, recs, name_of, players, p, since, cap=None, dmgkey=None, deaths=(), dth=None, hu=None, raw=False):
    """[[loop, count], ...changes] of a learned rule for player p from loop since:
    rule = {"k": record kind (0 damage, 2 life steal heal, 3 heal), "d": [effect names, "@root" for a cast's root],
    "t": target (H / A / O allies but oneself / C / N / HC / *), "m": n per record | u once per cast (root + loop) | t once per cast and target | m2 / m3 once per cast hitting 2 / 3 targets | x a hit of at least rule["x"] times the plain one | w the amount
    | ramp only once rule["need"] hits have stacked up (per target, or "by": "s" for all; a stack lasts rule["dur"]
    loops, "rst": effects that clear it, "full": what filling it gives) | pair every second hit on the same target within "dur" | burst "need" hits
    within "dur" at once | combo "bonus" more when a "fin" effect hits after "need" hits less than "dur" loops apart | fatal an enemy hero dying at most "dur" loops after a hit
    | first (k "T") each enemy hero's first takedown | alive (k "T") not while dead | gap a target counted at most once in "dur" loops | mark one when put on and one every "per" loops for "dur",
    "v": stacks per event, "dd": what a death costs - ["sub", n, [checkpoints]] / ["keep", fraction] / ["floor", step, top] (back to the last step reached, at most top) / ["cap", c] (keeps at most c) / ["reset"], "lk": n - no loss at death once the count is n (the quest done)}.
    Names as quest_learn read them: name_of(number, hero, kind), no other hints. deaths: the player's death loops."""
    hero = players[p]["hero"][4:]
    team = players[p]["team"]
    want, k, t, m, v = set(rule["d"]), rule.get("k", 0), rule.get("t", "*"), rule.get("m", "n"), rule["v"]
    if k in ("K", "T"):         # kills / takedown-like from the death history: d = [class]
        td = (dth or {}).get("_td")         # the replay's own takedowns {player: [(loop, victim, alive)]}: exact
        if k == "T" and want == {"H"} and not rule.get("aft") and td is not None:
            evs, seen_v = [], set()
            for x, who, alive in sorted(td.get(p, ())):
                # first: each enemy hero counts once; alive: not while the player is dead
                if x >= since and not (m == "first" and who in seen_v) and (alive or m != "alive"):
                    evs.append(x)
                    seen_v.add(who)
        else:
            evs = sorted(x for c in want for x in kills(dth, p, players).get((k, c), ()) if x >= since)
        if rule.get("aft"):     # only deaths at most "dur" loops after a hit of these effects
            own = sorted(r["loop"] for r in recs if r["src"][1] == p and r["kind"] == 0
                         and name_of(r["effect"], hero, 0) in rule["aft"])
            evs = [x for x in evs if any(0 <= x - y <= rule["dur"] for y in own)]
        recs = [{"kind": "K", "loop": x} for x in evs]
    if dmgkey is None and k in (2, 3):
        dmgkey = {(r["effect"], r["loop"], r["src"]) for r in recs if r["kind"] == 0}
    n, ch, seen, hit = 0.0, [], set(), {}
    st = {}                                # ramp / pair / burst / combo: the state per target
    fhit = {}                              # fatal / mark: target player -> loops hit
    num = (lambda x: x) if raw else (lambda x: int(x + 1e-6))       # raw: thirds and quarters kept (summed by _count2)
    hup = {u[1] for u in hu or ()}         # players whose hero unit is known (the others: every unit counts, as before)
    plain = []                             # m "x": this player's hits of the effect, for the plain hit around a loop
    if m == "x":
        plain = [(r["loop"], r["amt"].get(100, 0)) for r in recs if r["kind"] == 0 and r["src"][1] == p
                 and r["amt"].get(100, 0) > 1 and name_of(r["effect"], hero, 0) in want
                 and (r["tgt"] in hu if r["tgt"][1] in hup else target(r, players, team) == "H")]
    dd = rule.get("dd")
    dq = sorted(x for x in deaths if x >= since) if dd else []

    def die(n, lp):
        if rule.get("lk") and n >= rule["lk"]:      # a quest done keeps its count at death
            return n
        n = float(after_death(dd, n))
        if not ch or ch[-1][1] != num(n):
            ch.append([int(lp), num(n)])
        return n
    for r in sorted((r for r in recs if r["kind"] == "K" or (r["src"][1] == p and r["loop"] >= since)),
                    key=lambda r: r["loop"]):
        while dq and dq[0] <= r["loop"]:
            n = die(n, dq.pop(0))
        if r["kind"] == "K":
            n += v
            if cap:
                n = min(n, cap)
            if not ch or ch[-1][1] != num(n):
                ch.append([int(r["loop"]), num(n)])
            continue
        if k == 0:
            if r["kind"] != 0:
                continue
        else:
            if r["kind"] != 2 or (2 if (r["effect"], r["loop"], r["src"]) in dmgkey else 3) != k:
                continue
        if t != "*":
            tg = target(r, players, team)
            if t == "H" and r["tgt"][1] in hup and r["tgt"] not in hu:
                continue
            if not (tg == t or (t == "HC" and tg in "HC") or (t == "O" and tg == "A" and r["tgt"][1] != p)):
                continue
        e = name_of(r["effect"], hero, k)
        if e not in want:
            rt = r.get("root")
            if rt in (None, 65535) or "@" + str(name_of(rt, hero, None)) not in want:
                continue
        if m == "u":
            u = (r["root"], r["loop"])
            if u in seen:
                continue
            seen.add(u)
        elif m == "t":                  # once per cast and target
            u = (r["root"], r["loop"], r["tgt"])       # (two heroes can share a unit number)
            if u in seen:
                continue
            seen.add(u)
        elif m in ("m2", "m3"):         # once per cast that has hit 2 (3) different targets
            u = (r["root"], r["loop"])
            hit.setdefault(u, set()).add(r["tgt"])
            if len(hit[u]) != int(m[1]):
                continue
        elif m == "x":                  # an empowered attack: at least x times the plain hit on heroes around then
            # (the 30th percentile within 19 s: the least one can be a hit cut by something - 124 for 54 in one game)
            near = sorted(a for lp, a in plain if abs(lp - r["loop"]) <= 300)
            if not near or r["amt"].get(100, 0) < rule["x"] * near[int(len(near) * 0.3)]:
                continue
        elif m == "ramp":
            u = 0 if rule.get("by") == "s" else r["tgt"]
            c, lp = st.get(u, (0, -1e9))
            if r["loop"] - lp > rule["dur"] or e in rule.get("rst", ()):
                c = 0
            st[u] = (min(c + 1, rule["need"]), r["loop"])
            if c + 1 == rule["need"]:
                n += rule.get("full", 0)        # the stack just filled up
            elif c < rule["need"]:
                continue
            if c < rule["need"]:
                n -= v                          # (the hit that fills it gives only that)
        elif m == "pair":
            u = 0 if rule.get("by") == "s" else r["tgt"]
            lp = st.pop(u, None)
            if lp is None or r["loop"] - lp > rule["dur"]:
                st[u] = r["loop"]
                continue
        elif m == "gap":                # one a target at most once in "dur" loops
            lp = st.get(r["tgt"], -1e9)
            if r["loop"] - lp <= rule["dur"]:
                continue
            st[r["tgt"]] = r["loop"]
        elif m in ("mark", "fatal"):    # worked out at the end, with the targets' deaths
            fhit.setdefault(r["tgt"][1], []).append(r["loop"])
            continue
        elif m == "burst":
            st[0] = [x for x in st.get(0, []) if r["loop"] - x <= rule["dur"]] + [r["loop"]]
            if len(st[0]) < rule["need"]:
                continue
            st[0] = []
        elif m == "combo":              # "fin" effects: +v more when "need" hits came in the same cast before
            if e in rule["fin"]:
                if st.pop(0, (0, 0))[0] >= rule["need"]:
                    n += rule["bonus"]
            else:
                c, lp = st.get(0, (0, -1e9))
                st[0] = ((c if r["loop"] - lp <= rule["dur"] else 0) + 1, r["loop"])
        w = (_dmg(r["amt"]) if k == 0 else r["amt"].get(44, 0)) if m == "w" else 1
        if m == "w" and w <= 0.01:
            continue
        n += w * v
        if cap:
            n = min(n, cap)
        if not ch or ch[-1][1] != num(n):
            ch.append([int(r["loop"]), num(n)])
    if m == "fatal":
        for lp, d in hero_deaths(dth, players, team):
            if any(0 <= lp - x <= rule["dur"] for x in fhit.get(d, ())):
                n += v
                ch.append([int(lp), num(n)])
    if m == "mark":         # one when the mark is put on a hero, one every "per" loops while it lasts ("dur" from the
        #                     last time it was put on, or his death)
        ev = []
        for d, ls in fhit.items():
            dls = [lp for lp, x in hero_deaths(dth, players, team) if x == d]
            i = 0
            while i < len(ls):
                t0, end = ls[i], ls[i] + rule["dur"]
                gone = next((x for x in dls if x >= t0), 1e9)
                while i < len(ls) and ls[i] <= min(end, gone):
                    end = ls[i] + rule["dur"]
                    i += 1
                end = min(end, gone)
                x = t0
                while x < end:
                    ev.append(x)
                    x += rule["per"]
        for lp in sorted(ev):
            n += v
            ch.append([int(lp), num(min(n, cap) if cap else n)])
    while dq:
        n = die(n, dq.pop(0))
    return ch


def _rules(build):
    """dev: catalog_cal/<build>_questrules.json (made once); shipped: the pack's "questrules" (nearest pack if absent)"""
    import gamedata
    build = int(build)
    if gamedata.mode() == "pack":
        for b in [build] + sorted(gamedata.builds(), key=lambda b: abs(b - build))[:3]:
            try:
                q = gamedata.pack(b).get("questrules")
            except Exception:
                q = None
            if q:
                return q
        return {}
    p = CAL / f"{build}_questrules.json"
    if not p.exists():
        p.write_text(json.dumps(build_rules(build), ensure_ascii=True, indent=0), encoding="utf-8")
    return json.loads(p.read_text("utf-8"))


if __name__ == "__main__":
    b = int(sys.argv[1])
    out = HERE / "catalog_cal" / f"{b}_quests.json"
    d = table(b)
    out.write_text(json.dumps(d, ensure_ascii=True, indent=0), encoding="utf-8")
    print(out, len(d))


# quest completions the replay itself records (2026-12-11 research, 칸 "조사_퀘스트완료"): of the 154 quests only
# Nazeebo's Pandemic leaves an upgrade at the moment it completes. Every other completion only changes the game's
# data, so it is known only from the stack estimate (shown as "≈", never as an exact completion)
EXACT_UPGRADE = {"WitchDoctorPlagueofToadsPandemicTalentCompletion": "WitchDoctorPandemic"}


def exact_done(replay):
    """{(player, talent): game loop} — the quest completions the replay's tracker events record"""
    import mpyq, importlib
    out = {}
    try:
        P = importlib.import_module("protocol91756")
        a = mpyq.MPQArchive(str(replay))
        for e in P.decode_replay_tracker_events(a.read_file("replay.tracker.events")):
            if e["_event"].endswith("SUpgradeEvent"):
                tal = EXACT_UPGRADE.get(e["m_upgradeTypeName"].decode("utf-8", "replace"))
                if tal and e.get("m_count", 1) > 0:
                    out.setdefault((e["m_playerId"], tal), e["_gameloop"])
    except Exception:
        pass
    return out


# quests whose stacks come only from the regeneration globes the hero picks up (2026-12-11, 조사_퀘스트완료/gx.py):
# the XML's RegenGlobeImpactSet runs <talent>…ModifyTokenCount (+1 a globe, up to the token's Max; nothing else touches
# the token, nothing takes it off at death). The replay records every pickup (SStatGameEvent RegenGlobePickedUp,
# PlayerID) - 46 games, 460 players: the count equals the end score's RegenGlobes every time (globe.py) - so these
# stacks and the moment they reach the target are exact. Left out: Varian High King's Quest (globes are one
# sub-quest) and Zarya Maximum Charge (energy): quest_extra.py
GLOBE_QUESTS = {"GenericTalentRegenerationMaster", "AlexstraszaCircleOfLifeAbundance", "CrusaderMasteryLawsOfHope",
                "FirebatNewHabits", "GazloweSelfStealingStemBolts", "GuldanChaoticEnergy", "JainaFingersOfFrost",
                "KaelthasManaAddict", "KelThuzadPhylactery", "RagnarosCatchingFire", "ValeeraVigor",
                "ChenFreshestIngredients", "StitchesHungryforMore",
                "ZaryaShieldAllyGiveMeTwentyQuest", "ZeratulShadowHunter",
                # 2026-12-14, against the true counts of the playbacks that ran true (정답대조/ex.py): ETC 5 games, Tyrael 10
                "ETCMasteryProgRock", "TyraelArdentRestoration", "RexxarHunterGatherer"}


def globe_pickups(replay):
    """{player: [game loop of each regeneration globe it picked up]} from the replay's tracker events"""
    import mpyq, importlib
    out = {}
    try:
        P = importlib.import_module("protocol91756")
        a = mpyq.MPQArchive(str(replay))
        for e in P.decode_replay_tracker_events(a.read_file("replay.tracker.events")):
            if e["_event"].endswith("SStatGameEvent") and e["m_eventName"] == b"RegenGlobePickedUp":
                pid = {x["m_key"]: x["m_value"] for x in e["m_intData"] or []}.get(b"PlayerID")
                if pid:
                    out.setdefault(pid, []).append(e["_gameloop"])
    except Exception:
        return {}
    return out


def phylactery_uses(deaths, revives):
    """Kel'Thuzad's Phylactery used = back within seconds of the death (an ordinary respawn takes 13 s and more by the
    time the quest can be complete): [loop of the revive]. The quest then starts over from 0 (2026-12-12)"""
    out = []
    for d in deaths:
        r = min((x for x in revives if x >= d), default=None)
        if r is not None and r - d < 120:
            out.append(r)
    return out


def globe_quest(loops, since, target, cap, resets=()):
    """[[loop, count], ...] from the pick on (+1 a pickup, at most cap) and the loop the count reached the target.
    resets: loops a full quest starts over at"""
    ch, n, done = [], 0, None
    for lp, z in sorted([(x, 1) for x in loops] + [(x, 0) for x in resets]):
        if not z:
            if cap and n >= cap:
                n = 0
                ch.append([int(lp), 0])
            continue
        if lp < since or (cap and n >= cap):     # full: the token stays at its Max
            continue
        n += 1
        ch.append([int(lp), n])
        if done is None and target and n >= min(target, cap or target):
            done = int(lp)
    return ch, done
