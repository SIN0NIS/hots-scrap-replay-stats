# Estimated breakdown ("보정") of hero damage / healing records: what part of each hit is the skill's XML base value
# grown with the hero's level, what the picked talents add (effect modifiers whose validator is a talent), and what
# is left (attacker buffs vs the target's armor / damage reduction, guessed from discrete steps), plus the parts the
# record itself states exactly (shield eaten, overkill).
#
# The record keeps only the final (after-armor) amount, so everything past "base x level x talent" is an estimate.
# Model (damage, fits the record's DamageAttempted +96):
#   (Amount x (1+s)^lvl + flat mods) x PROD(1+talent mult mods) x (1+attacker %) x (1 - armor/100) x PROD(target %)
# with armor = Garrosh's own armor + the highest armor buff + debuffs (only the highest buff counts in HotS).
#
# table(build): {effect id: {"a": amount, "k": "B"/"A"/"S" (basic attack / ability / splash), "s": level growth,
#   "m": [[cond, modifier, crit]], "fm": [[cond, add]], "h": factor vs heroes, "vf": max-life fraction,
#   "f": flags (nf NoFractionDealtBonus, ns NoScaledDealtBonus, nb NoBehaviorResponse)}}
#   cond: ["T", talent id] / ["!T", talent id] (caster has / has not the talent), ["T?", talent id] (the talent and
#   something else), ["?"] (a condition not known from the replay).
import json, math, pathlib, collections

HERE = pathlib.Path(__file__).parent
CAL = HERE / "catalog_cal"
XML = pathlib.Path(r"D:\03-Fun\01_Game\03_claude\hots_xml")
VALUE_FIELDS = {"CEffectDamage": "Amount", "CEffectModifyUnit": "VitalArray[Life].Change",
                "CEffectCreateHealer": "RechargeVitalRate"}
GROW_FIELDS = {"Amount", "RechargeVitalRate", "VitalArray[Life].Change", "VitalArray[0].Change"}


# ---- XML table (maintainer side: needs the extracted XML) ---------------------------------------------------------
def _chain(cat, family, eid):
    """the effect's elements from the farthest parent down to itself (later wins)."""
    out, seen = [], set()
    while eid and (family, eid) in cat.entries and eid not in seen:
        seen.add(eid)
        els = cat.entries[(family, eid)]
        out[:0] = els
        eid = next((e.get("parent") for e in reversed(els) if e.get("parent")), None)
    return out


def _ancestors(cat, family, eid):
    """the effect id and its parents' ids, nearest first (also a parent missing from the extracted XML, such as
    StormWeapon / StormSpell from the core mod)."""
    out = []
    while eid and eid not in out:
        out.append(eid)
        els = cat.entries.get((family, eid)) or []
        eid = next((e.get("parent") for e in reversed(els) if e.get("parent")), None)
    return out


def _arr(chain, tag):
    """indexed array merged down the parent chain: {index: attrs}; removed="1" drops an index."""
    d = {}
    for el in chain:
        for i, k in enumerate(x for x in el if x.tag == tag):
            idx = k.get("index", str(i))
            if k.get("removed") == "1":
                d.pop(idx, None)
                continue
            d.setdefault(idx, {}).update({a: v for a, v in k.attrib.items() if a != "index"})
    return d


def _cond(cat, vid, depth=0):
    """a validator as a talent condition (see the header), or ["?"]."""
    if not vid or depth > 4:
        return ["?"] if vid else None
    els = cat.entries.get(("Validator", vid))
    if not els:
        return ["?"]
    tag = els[-1].tag
    if tag == "CValidatorPlayerTalent":
        tal = cat.raw("Validator", vid, "Value")
        who = cat.raw("Validator", vid, "WhichPlayer.Value") or "Caster"
        find = cat.raw("Validator", vid, "Find")
        if not tal or who not in ("Caster", "Source", "Origin"):
            return ["?"]
        return ["!T" if find == "0" else "T", tal]
    if tag == "CValidatorCombine":
        if (cat.raw("Validator", vid, "Type") or "And") != "And":
            return ["?"]
        parts = [_cond(cat, (k.get("value") or ""), depth + 1)
                 for el in _chain(cat, "Validator", vid) for k in el if k.tag == "CombineArray"]
        tal = [p for p in parts if p and p[0] in ("T", "!T", "T?")]
        if len(tal) == 1 and len(parts) == 1:
            return tal[0]
        if len(tal) == 1 and tal[0][0] == "T":
            return ["T?", tal[0][1]]
        return ["?"]
    return ["?"]


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def build_table(build):
    import sys
    sys.path.insert(0, str(XML))
    from engine.catalog import Catalog
    from engine import sim
    root = next(p for p in XML.iterdir() if p.is_dir() and p.name.endswith("." + str(build)))
    cat = Catalog(str(root))
    cat.load()
    grow, units = {}, {}
    for fam, hid in list(cat.entries):
        if fam == "Hero":
            g = sim.레벨성장(cat, hid)
            for (c, e, fld), (v, _) in g.items():
                if c == "Effect" and fld in GROW_FIELDS:
                    grow[e] = v
            u = cat.raw("Hero", hid, "Unit") or "Hero" + hid
            life = cat.field("Unit", u, "LifeMax")
            if life:
                units[u] = [life, g.get(("Unit", u, "LifeMax"), (0,))[0]]
    out = {"_units": units, "_cap": [3651, 0.04]}
    for (fam, eid), els in cat.entries.items():
        if fam != "Effect" or els[-1].tag not in VALUE_FIELDS or els[-1].get("default"):
            continue
        tag = els[-1].tag
        a = cat.field("Effect", eid, VALUE_FIELDS[tag]) or 0
        ch = _chain(cat, "Effect", eid)
        vf = _arr(ch, "VitalFractionMax").get("Life") if tag == "CEffectDamage" else None
        if not a and not (vf and _f(vf.get("value"))):
            continue
        d = {"a": round(a, 4)}
        if tag != "CEffectDamage":
            d["y"] = "h"                         # a heal of its own (a damage effect's heal is a leech)
        if tag == "CEffectDamage":
            anc = _ancestors(cat, "Effect", eid)
            kind = cat.raw("Effect", eid, "Kind") or ("Basic" if "StormWeapon" in anc else "Ability")
            d["k"] = {"Basic": "B", "Splash": "S"}.get(kind, "A")
            fl = {k: v.get("value") for k, v in _arr(ch, "Flags").items()}
            f = "".join(c for c, n in (("nf", "NoFractionDealtBonus"), ("ns", "NoScaledDealtBonus"),
                                       ("nb", "NoBehaviorResponse")) if fl.get(n) == "1")
            if f:
                d["f"] = f
            m = [[_cond(cat, x.get("Validator")), _f(x.get("Modifier")), int(x.get("Crit") == "1")]
                 for x in _arr(ch, "MultiplicativeModifierArray").values() if _f(x.get("Modifier"))]
            if m:
                d["m"] = m
            fm = [[_cond(cat, x.get("Validator")), _f(x.get("Modifier"))]
                  for x in _arr(ch, "FlatModifierArray").values() if _f(x.get("Modifier"))]
            if fm:
                d["fm"] = fm
            h = _arr(ch, "AttributeFactor").get("Heroic")
            if h and _f(h.get("value")):
                d["h"] = _f(h.get("value"))
            if vf and _f(vf.get("value")):
                d["vf"] = _f(vf.get("value"))
        if eid in grow:
            d["s"] = grow[eid]
        out[eid] = d
    return out


def table(build):
    """dev: catalog_cal/<build>_adjust.json (made from the XML once); shipped: the pack's "adjust"."""
    import gamedata
    if gamedata.mode() == "pack":
        return gamedata.pack(build).get("adjust") or {}
    p = CAL / f"{build}_adjust.json"
    if not p.exists():
        p.write_text(json.dumps(build_table(build), ensure_ascii=False, separators=(",", ":")), "utf-8")
    return json.loads(p.read_text("utf-8"))


if __name__ == "__main__":
    import sys
    t = build_table(int(sys.argv[1]))
    (CAL / f"{sys.argv[1]}_adjust.json").write_text(json.dumps(t, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(len(t), "effects;", sum("s" in d for d in t.values()), "grow;", sum("m" in d for d in t.values()), "mods")


# ---- breakdown of one game's records -------------------------------------------------------------------------------
SNAP = 0.015          # a ratio counts as a grid step (armor 5, +5%) when it is this close
WIN = 1.5 * 16        # game loops (16 / s) around a hit used to tell the attacker's state from the target's


def _snap(x, step=0.05):
    g = round(x / step) * step
    return g if abs(x - g) <= SNAP * max(1, x) and g > 0 else None


def _subsets(mods):
    """every product of a subset of candidate modifiers: [(product, [indexes])]."""
    out = [(1.0, [])]
    for i, m in enumerate(mods[:6]):
        out += [(p * (1 + m), ix + [i]) for p, ix in out]
    return out


def damage(recs, eff_of, tb, level, picked, maxhp=None):
    """recs: hero-vs-hero damage records (an attempted amount at +96); eff_of(r) -> effect id; level(r) -> the
    attacker's level; picked(r, talent) -> the attacker had the talent then; maxhp(r) -> the
    target's max life (for damage by a fraction of it, which counts at most the game's cap). Returns one dict per record:
      b base x level, t talents (sure), a attacker side (buffs, quests, conditional talents), d target side (armor,
      damage reduction; negative = less damage), o the rest, x how it was estimated ("" exact, "w" window, "g" grid
      alone, "?" not found); the parts add up to the attempted amount."""
    base = []
    for r in recs:
        A = r["amt"].get(96, 0)
        d = tb.get(eff_of(r) or "")
        hp = maxhp(r) if maxhp and d and "vf" in d else None
        if not d or not A or not (d.get("a") or hp):
            base.append(None)
            continue
        lv = level(r)
        E0 = d["a"] * (1 + d.get("s", 0)) ** lv      # level 1 is already grown once
        if hp:
            cap = tb["_cap"][0] * (1 + tb["_cap"][1]) ** lv
            E0 += d["vf"] * min(hp, cap)
        tm, cand, flat = 1.0, [], 0.0
        for c, m, crit in d.get("m", []):
            if c is None and not crit:
                tm *= 1 + m
            elif c and c[0] in ("T", "!T") and not crit:
                if picked(r, c[1]) == (c[0] == "T"):
                    tm *= 1 + m
            elif c and c[0] == "T?" and not picked(r, c[1]):
                continue
            else:
                cand.append(m)
        for c, m in d.get("fm", []):
            if c and c[0] in ("T", "!T") and picked(r, c[1]) == (c[0] == "T"):
                flat += m
        h = 1 + d.get("h", 0)
        E1 = (E0 + flat) * tm * h
        base.append((A, E0 * h, E1, A / E1, cand))
    # attacker / target state from nearby hits: the median ratio of the same attacker on other targets, of other
    # attackers on the same target
    by_src, by_tgt = collections.defaultdict(list), collections.defaultdict(list)
    for i, (r, b) in enumerate(zip(recs, base)):
        if b:
            by_src[r["src"][1]].append((r["loop"], b[3], r["tgt"], i))
            by_tgt[r["tgt"]].append((r["loop"], b[3], r["src"][1], i))

    def near(lst, loop, skip, i):
        v = sorted(x[1] for x in lst if abs(x[0] - loop) <= WIN and x[2] != skip and x[3] != i)
        return v[len(v) // 2] if v else None

    out = []
    for r, b in zip(recs, base):
        A = r["amt"].get(96, 0)
        if not b:
            out.append({"b": A, "t": 0, "a": 0, "d": 0, "o": 0, "x": "-"})
            continue
        A, E0, E1, q, cand = b
        res = {"b": E0, "t": E1 - E0, "a": 0.0, "d": 0.0, "o": 0.0, "x": ""}
        if abs(q - 1) <= SNAP:
            res["o"] = A - E1
            out.append(res)
            continue
        ta = near(by_tgt[r["tgt"]], r["loop"], r["src"][1], None)     # what others' hits on this target show
        at = near(by_src[r["src"][1]], r["loop"], r["tgt"], None)     # what this attacker's other hits show
        best = None
        for p, ix in _subsets(cand):
            for tf, how in (((_snap(ta) if ta else None), "w"), (1.0, "g"), (_snap(q / p), "g")):
                if not tf:
                    continue
                af = q / (p * tf)
                ag = _snap(af)
                if ag is None or not 0.3 <= tf <= 2.5:
                    continue
                score = abs(af - ag) + 0.02 * len(ix) + (0.01 if how == "g" else 0) + \
                    (0.03 if at and abs(at - ag * p) > 0.05 and ag != 1 else 0) + abs(ag - 1) * 0.02
                if best is None or score < best[0]:
                    best = (score, p, ag, tf, how)
        if best is None:
            res["o"], res["x"] = A - E1, "?"
        else:
            _, p, ag, tf, how = best
            res["a"] = E1 * (p * ag - 1)
            res["d"] = E1 * p * ag * (tf - 1)
            res["o"] = A - E1 * p * ag * tf
            res["x"] = how
        out.append(res)
    return out


def healing(recs, eff_of, tb, level):
    """recs: hero healing records (+44, before overheal is cut). One dict per record: b base x level, c healing
    increased / reduced (talents, buffs, the target's healing reduction: one step of 5%), o the rest, x as in
    damage()."""
    out = []
    for r in recs:
        A = r["amt"].get(44, 0)
        d = tb.get(eff_of(r) or "")
        if not d or d.get("y") != "h" or not A:
            out.append({"b": A, "c": 0, "o": 0, "x": "-"})
            continue
        E0 = d["a"] * (1 + d.get("s", 0)) ** level(r)
        q = A / E0
        g = 1.0 if abs(q - 1) <= SNAP else _snap(q)
        if g is None:
            out.append({"b": E0, "c": 0, "o": A - E0, "x": "?"})
        else:
            out.append({"b": E0, "c": E0 * (g - 1), "o": A - E0 * g, "x": "" if g == 1 else "g"})
    return out
