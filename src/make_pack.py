# Writes packs/<build>.pack.gz: the game data the stats pipeline reads (gamedata.py), cut from this PC's
# extraction (hots_xml, hots_archive herodata, catalog_cal). The shipped program reads only the pack.
#   python make_pack.py <build>          e.g. 98785
# Needs the build's effect number table (catalog_cal/<build>_effect_*.json, made by an allfx playback) first.
import os, sys, gzip, json, time, pathlib

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
os.environ.pop("SINONIS_PACK", None)
import gamedata as GD          # noqa: E402

KEEP_HERO = ("unitId", "portraits")
KEEP_ITEM = ("buttonId", "abilityId", "abilityType", "icon", "talentId")


def herodata(build):
    """herodata cut to what the pipeline reads: unit, portrait, first weapon, abilities and talents (ids, icons)"""
    out = {}
    for k, h in GD.herodata(build).items():
        x = {"unitId": h.get("unitId"), "portraits": {"heroSelect": (h.get("portraits") or {}).get("heroSelect")}}
        if h.get("life"):       # heal_cands: max life for the regeneration globe estimate
            x["life"] = h["life"]
        w = (h.get("weapons") or [{}])[0]
        x["weapons"] = [{"damage": w.get("damage"), "damageScale": w.get("damageScale")}] if w else []
        cut = lambda lst: [{f: e.get(f) for f in KEEP_ITEM if e.get(f) is not None} for e in lst if isinstance(e, dict)]
        x["talents"] = {lv: cut(lst) for lv, lst in (h.get("talents") or {}).items() if isinstance(lst, list)}
        x["abilities"] = {g: cut(lst) for g, lst in (h.get("abilities") or {}).items() if isinstance(lst, list)}
        x["subAbilities"] = {s: {g: cut(lst) for g, lst in sub.items() if isinstance(lst, list)}
                             for s, sub in (h.get("subAbilities") or {}).items() if isinstance(sub, dict)}
        out[k] = x
    return out


def effects(build):
    t = GD.effect_tables(build)
    order = t["order"]
    names = sorted({v for v in t["types"].values()})
    code = {n: "0123456789abcdefghijklmnopqrstuvwxyz"[i] for i, n in enumerate(names)}
    assert len(names) <= 36
    owner = {}
    pos = {n: i for i, n in enumerate(order)}
    for n, hero in t["owner"].items():
        if n in pos:
            owner.setdefault(hero, []).append(pos[n])
    return {"order": order, "anchors": t["anchors"], "unsure": t["unsure"], "borrowed": t.get("borrowed", {}),
            "type_names": names,
            "types": "".join(code.get(t["types"].get(n), ".") for n in order), "owner": owner}


def faces(build, units):
    import effect_buttons as EB
    out = {}
    EB.table(units, build)                       # fills the per-unit cache
    cache = json.loads(EB.CACHE.read_text(encoding="utf-8"))
    for u in units:
        out[u] = cache["heroes"].get(u) or {"effects": {}, "faces": []}
    return out


def cc(build):
    import cc_table
    c = cc_table.CC(build)
    beh, bidx = [], {}

    def ref(d):
        out = []
        for b, (k, dur) in d.items():
            key = (b, k, dur)
            if key not in bidx:
                bidx[key] = len(beh)
                beh.append([b, k, dur])
            out.append(bidx[key])
        return out

    of = {e: ref(v) for e in sorted(c.eff) if (v := c.cc_of(e))}
    stems = {cc_table.CC.stem(r) for r in of}
    hit = {}
    for e in sorted(c.eff):
        v = c.cc_hit(e, None)
        if v or cc_table.CC.stem(e) in stems:
            hit[e] = ref(v)
    return {"beh": beh, "hit": hit, "of": of}


def units(build):
    import re
    import catalog_order as CO
    root = CO.build_dir(build)
    rx = re.compile(r'<CUnit id="([^"]+)"(?: parent="([^"]+)")?')

    def scan(dirs):
        ids = {}
        for d in dirs:
            for f in d.rglob("*.xml") if d.exists() else []:
                for m in rx.finditer(f.read_text(encoding="utf-8", errors="ignore")):
                    ids.setdefault(m.group(1), m.group(2))
        return ids

    base = scan([root / "core.stormmod", root / "heroes.stormmod", root / "heroesdata.stormmod", root / "heromods"])
    mods = {}
    for d in sorted(root.rglob("*.stormmod")):
        rel = d.relative_to(root).as_posix().lower()
        if rel in ("core.stormmod", "heroes.stormmod", "heroesdata.stormmod") or rel.startswith(("heromods/", "heroesbrawlmods/")):
            continue
        got = {k: v for k, v in scan([d]).items() if k not in base}
        if got:
            mods[rel] = got
    return {"base": base, "mods": mods}


def main(build):
    build = int(build)
    t0 = time.time()
    hd = herodata(build)
    unit_list = sorted({h["unitId"] for h in hd.values() if h.get("unitId")})
    import icons as IC
    portraits, btn = IC.tables(build)
    buttons = dict(IC.xml_buttons(build))
    buttons.update(btn)
    data = {"build": build, "made": time.strftime("%Y-%m-%d %H:%M"),
            "effects": effects(build), "faces": faces(build, unit_list), "names": GD.strings(build),
            "names_en": GD.strings(build, "en")["strings"],
            "herodata": hd, "buttons": buttons, "portraits": portraits, "cc": cc(build), "units": units(build),
            "adjust": __import__("adjust").table(build),      # estimated damage / healing breakdown (added later)
            "labels4": 1, "labels3": 1,   # anchors corrected 2026-12-12 (gamedata.NEED)
            "labels2": 1}   # effect naming of 2026-12-10 (borrowed anchors): in NEED, so older packs are fetched again
    try:    # quest talent -> token behavior (2026-12-10; not in NEED: a pack without it borrows the nearest pack's,
        # quest_table.quests). A patch with no extracted XML (97039-98285) has none of its own.
        data["quests"] = __import__("quest_table").table(build)
        data["questrules"] = __import__("quest_table").rules(build)   # quest stacks counted from hits
    except (StopIteration, SystemExit):
        data.pop("quests", None)
    try:
        __import__("save_labels").save(build)        # this patch's labelling, kept apart (hots_archive/donut_labels)
    except Exception as e:
        print("labels not saved:", e)
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    GD.PACKS.mkdir(exist_ok=True)
    out = GD.PACKS / f"{build}.pack.gz"
    out.write_bytes(gzip.compress(raw, 9))
    for k, v in data.items():
        print(f"  {k:10s} {len(json.dumps(v, ensure_ascii=False)) // 1024:6d} KB")
    print(out, f"{out.stat().st_size // 1024} KB (raw {len(raw) // 1024} KB), {time.time() - t0:.0f} s")
    return out


if __name__ == "__main__":
    main(sys.argv[1])
