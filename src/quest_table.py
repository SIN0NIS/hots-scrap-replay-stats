# Quest talents -> the behavior that holds their stacks (dev PC only: reads the game XML in hots_xml).
#   <CTalent id="ThrallMaelstromWeapon"> ... <QuestData StackBehavior="ThrallMaelstromWeaponTokenCounter" TargetCount="60"/>
# 154 of 157 quests keep the count in a token-counter behavior on the hero (퀘스트 스택 조사.md, 2026-12-09); the
# playback reads it with UnitBehaviorCount (pos_script, "fullposq"). Three are counted by script variables instead
# (Azmodan / Kel'Thuzad / Samuro): no StackBehavior, left out.
#   python quest_table.py <build>     -> catalog_cal/<build>_quests.json  {talent: [behavior, target or null, max or null]}
import re, sys, json, pathlib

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


def rules(build):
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
