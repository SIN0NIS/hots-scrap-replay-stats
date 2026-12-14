# Every piece of game data the stats pipeline reads, in one place, from one of two sources:
#   dev   this PC's extracted game files (hots_xml, hots_archive herodata, catalog_cal) through the original modules
#   pack  packs/<build>.pack.gz: the same tables cut down to what the pipeline uses (make_pack.py writes it here,
#         from dev), so the shipped program needs no game extraction. One pack per game build (patch).
# The pack is used when the dev files are missing (a user's PC), or always with SINONIS_PACK=1 (tests).
# Packs are looked up outside the program too, so a new patch needs no new program: the user's data folder (where
# fetch() saves the ones it downloads), a "packs" folder next to the exe, then the ones built in.
import os, re, sys, gzip, json, pathlib, functools, urllib.request

HERE = pathlib.Path(__file__).parent
PACKS = HERE / "packs"
USER_PACKS = pathlib.Path(os.environ.get("LOCALAPPDATA", HERE)) / "SinonisReplay" / "packs"
PACK_URL = os.environ.get("SINONIS_PACK_URL") or "https://hotscrap.com/donut/packs/{build}.pack.gz"


def _dirs():
    d = [USER_PACKS]
    if getattr(sys, "frozen", False):
        d.append(pathlib.Path(sys.executable).parent / "packs")
        d.append(pathlib.Path(sys._MEIPASS) / "packs")     # built in (this code may run from a downloaded code pack)
    return list(dict.fromkeys(d + [PACKS]))


NEED = ("adjust", "labels2", "labels3", "labels4")   # tables added to packs later: a pack without them is out of date (fetch() renews it)
# labels2: effect names fixed 2026-12-10 (borrowed anchors for 97039-98348, Hogger read as Xal'atath)
# labels3: 1-off borrowed anchors of 97039-98025 and a few of 98304-98858 corrected 2026-12-12
# labels4: whole number tables of 97039-98348 set by one shift rule (Johanna, Diablo, Xal'atath ...), 2026-12-12


@functools.lru_cache(maxsize=16)
def _keys(path, mtime):
    try:
        return set(json.loads(gzip.decompress(pathlib.Path(path).read_bytes()).decode("utf-8")))
    except Exception:
        return set()


NEED_FROM = {98858: ("quests", "questrules")}   # from this build on: older packs were made before these tables


def _current(f):
    b = int(f.name.split(".")[0])
    need = NEED + tuple(k for since, ks in NEED_FROM.items() if b >= since for k in ks)
    return all(k in _keys(str(f), f.stat().st_mtime) for k in need)


def _find(build):
    """the build's pack: the first up-to-date one (user data, next to the exe, built in), else any"""
    found = [f for d in _dirs() if (f := d / f"{int(build)}.pack.gz").exists()]
    return next((f for f in found if _current(f)), found[0] if found else None)
DEV_XML = HERE.resolve().parents[2] / "hots_xml" if len(HERE.resolve().parents) > 2 else None


class MissingPack(Exception):
    """No game data for this build (a new patch the pack hasn't been made for yet)."""


def mode():
    import sys
    if getattr(sys, "frozen", False) or os.environ.get("SINONIS_PACK") or not (DEV_XML and DEV_XML.exists()):
        return "pack"
    return "dev"


@functools.lru_cache(maxsize=4)
def pack(build):
    f = _find(build)
    if not f:
        raise MissingPack(build)
    return json.loads(gzip.decompress(f.read_bytes()).decode("utf-8"))


def fetch(build, timeout=20):
    """download the pack of a build not on this PC (a patch newer than the program) into USER_PACKS -> True if it
    is here now. Only a whole, readable pack is kept."""
    if mode() != "pack":
        return has(build)
    f = _find(build)
    if f and _current(f):
        return True
    try:
        req = urllib.request.Request(PACK_URL.format(build=int(build)), headers={"User-Agent": "HotSDonut"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        if raw[:2] != b"\x1f\x8b":            # a server that took the gzip off on the way: keep it as a pack anyway
            raw = gzip.compress(raw, 9, mtime=0)
        o = json.loads(gzip.decompress(raw).decode("utf-8"))
        if not all(k in o for k in ("effects", "names", "units", "cc")):
            return False
        USER_PACKS.mkdir(parents=True, exist_ok=True)
        tmp = USER_PACKS / f"{int(build)}.pack.gz.part"
        tmp.write_bytes(raw)
        tmp.replace(USER_PACKS / f"{int(build)}.pack.gz")
        return True
    except Exception:
        return f is not None             # offline: an older pack still works (without the newer tables)


def has(build):
    if mode() == "dev":
        return (HERE / "catalog_cal" / f"{int(build)}_effect_order.json").exists()
    return _find(build) is not None


def builds():
    """builds a pack exists for (newest last)"""
    return sorted({int(f.name.split(".")[0]) for d in _dirs() if d.exists() for f in d.glob("*.pack.gz")})


# --- effect number -> name (effect_history.Names)
@functools.lru_cache(maxsize=4)
def effect_tables(build):
    """{"order": [...], "anchors": {name: num}, "unsure": [...], "types": {name: type}, "owner": {name: hero}}"""
    if mode() == "dev":
        cal = HERE / "catalog_cal"
        rd = lambda n: json.loads((cal / f"{build}_{n}.json").read_text(encoding="utf-8"))
        a = rd("effect_anchors")
        t = cal / f"{build}_effect_types.json"
        o = cal / f"{build}_effect_owner.json"
        return {"order": rd("effect_order")["order"], "anchors": a["anchors"], "unsure": a.get("unsure", []),
                "borrowed": a.get("borrowed", {}),
                "types": json.loads(t.read_text(encoding="utf-8")) if t.exists() else {},
                "owner": json.loads(o.read_text(encoding="utf-8")) if o.exists() else {}}
    e = pack(build)["effects"]
    order = e["order"]
    types = {n: e["type_names"][int(c, 36)] for n, c in zip(order, e["types"]) if c != "."}
    owner = {}
    for hero, idx in e["owner"].items():
        for i in idx:
            owner[order[i]] = hero
    return {"order": order, "anchors": e["anchors"], "unsure": e["unsure"], "types": types, "owner": owner,
            "borrowed": e.get("borrowed", {})}


# --- effect -> button face per hero unit (effect_buttons.table)
def effect_faces(hero_units, build):
    if mode() == "dev":
        import effect_buttons as EB
        return EB.table(hero_units, build)
    f = pack(build)["faces"]
    out, faces = {}, set()
    for u in hero_units:
        out.update((f.get(u) or {}).get("effects", {}))
        faces.update((f.get(u) or {}).get("faces", []))
    return out, sorted(faces)


# --- game names (make_view.names): "ko" Korean, "en" English (the pack keeps only the English strings, the
# talent faces are the same)
def strings(build, lang="ko"):
    if mode() == "dev":
        import make_view as MV
        return MV.names("enus" if lang == "en" else "kokr")
    p = pack(build)
    return {"strings": p.get("names_en") or {}, "talent_faces": p["names"]["talent_faces"]} if lang == "en" else p["names"]


# --- herodata (icons._herodata), cut to the fields the pipeline reads
def herodata(build):
    if mode() == "dev":
        import icons as IC
        return IC._herodata(build)
    return pack(build)["herodata"]


def button_icon(build, face):
    if mode() == "dev":
        import icons as IC
        return IC.button(build, face)
    if face == "@AA":
        return "abilitytalents/storm_ui_icon_talent_autoattack_base.png"
    return pack(build)["buttons"].get(face) if face else None


def hero_icon(build, unit):
    if mode() == "dev":
        import icons as IC
        return IC.hero(build, unit)
    return pack(build)["portraits"].get(unit)


# --- crowd control an effect stands for (cc_table.CC.cc_hit)
class PackCC:
    def __init__(self, c):
        self.beh = c["beh"]                      # [[name, kind, duration]]
        self.hit = c["hit"]                      # effect -> [behavior index] (from the effect and its same-skill parents)
        self.of = c["of"]                        # effect -> [behavior index] (everything below it: a record's root)

    def kind_of(self, b):
        k = {x[0]: x[1] for x in self.kinds()}.get(b)
        return {"둔화": "감속", "속박": "이동 불가"}.get(k, k)

    def kinds(self):
        return sorted({tuple(b) for b in self.beh})

    def _d(self, idx):
        return {self.beh[i][0]: (self.beh[i][1], self.beh[i][2]) for i in idx}

    @functools.lru_cache(maxsize=None)
    def cc_hit(self, effect, root=None):
        import cc_table
        if not effect or effect not in self.hit:
            return {}
        out = self._d(self.hit[effect])
        if root and root in self.of and cc_table.CC.stem(root) == cc_table.CC.stem(effect):
            out.update(self._d(self.of[root]))
        return out


@functools.lru_cache(maxsize=4)
def cc(build):
    if mode() == "dev":
        import cc_table
        return cc_table.CC(build)
    return PackCC(pack(build)["cc"])


# --- unit ids for the "full" stats copy (stats_replay.all_units)
SKIP_PARENTS = {"MISSILE", "MISSILE_INVULNERABLE", "MISSILE_HALFLIFE", "ITEM", "BEACON", "PATHINGBLOCKER"}


def mod_key(path):
    """'Mods/HeroesMapMods/BattlegroundMapMods/Volskaya.StormMod' -> 'heroesmapmods/battlegroundmapmods/volskaya.stormmod'"""
    p = path.replace("\\", "/")
    return (p[5:] if p.lower().startswith("mods/") else p).lower()


def unit_ids(build, mods):
    if mode() == "dev":
        import stats_replay
        return stats_replay.all_units(build, mods)
    u = pack(build)["units"]
    ids = dict(u["base"])
    for m in mods:
        for k, v in (u["mods"].get(mod_key(m)) or {}).items():
            ids.setdefault(k, v)
    return sorted(k for k, par in ids.items() if par not in SKIP_PARENTS and k not in SKIP_PARENTS)
