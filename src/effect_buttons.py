# Effect -> skill button table for stats.py, built from the game's own XML (hots_xml).
# Most damage / heal effects carry no SourceButtonFace, so in game a hit only names its effect id
# (WizardArcaneOrbDamage). Here every effect a hero's data defines is traced back to the thing that starts it:
#   an ability (its CmdButtonArray DefaultButtonFace), the hero's own weapon ("@AA", basic attack), or a talent (Face),
# walking every catalog reference (effect -> effect / behavior / unit / weapon / ability) inside that hero's files.
# The closest start wins; on a tie an ability beats the weapon beats a talent.
#   python effect_buttons.py HeroWizard HeroLiLi ...      (prints the table)
import re, sys, json, pathlib, collections
import xml.etree.ElementTree as ET

_P = pathlib.Path(__file__).resolve().parents
XML_ROOT = _P[min(3, len(_P) - 1)] / "hots_xml"     # dev PC only (a shipped copy reads the pack)
CACHE = pathlib.Path(__file__).parent / "effect_buttons_cache.json"
NODE = re.compile(r"^C(Effect|Behavior|Abil|Weapon|Unit|Talent|Mover)")   # missiles reach effects via movers
SKIP_DIR = re.compile(r"skindata|sounddata|vodata|announcer", re.I)
ATTACK_FACES = {"Attack"}


def build_dir(build=None):
    """The replay's own build when it was extracted, else the newest older one, else the oldest."""
    builds = sorted((p for p in XML_ROOT.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+){3}", p.name)),
                    key=lambda p: int(p.name.rsplit(".", 1)[1]))
    if build:
        older = [p for p in builds if int(p.name.rsplit(".", 1)[1]) <= build]
        return older[-1] if older else builds[0]
    return builds[-1]


def hero_groups(mods):
    """One file group per hero: heromods/<x>.stormmod, or heroesdata's gamedata/heroes/<x>data."""
    groups = {}
    for d in (mods / "heromods").iterdir():
        groups[d.name] = [f for f in d.rglob("*.xml") if not SKIP_DIR.search(str(f.relative_to(d)))]
    heroes = mods / "heroesdata.stormmod" / "base.stormdata" / "gamedata" / "heroes"
    for d in heroes.iterdir():
        if d.is_dir():
            groups["heroesdata/" + d.name] = [f for f in d.rglob("*.xml") if not SKIP_DIR.search(str(f.relative_to(d)))]
    return groups


def parse(files):
    """Catalog nodes of these files: id -> (tag, [referenced tokens], {face/weapon info})."""
    nodes = {}
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for el in root:
            nid = el.get("id")
            if not nid or not NODE.match(el.tag):
                continue
            tag, refs, info = el.tag, [], {}
            for sub in el.iter():
                for k, v in sub.attrib.items():
                    if k in ("id", "parent") or not v:
                        continue
                    refs.extend(t for t in re.split(r"[,\s]+", v) if t)
                if sub.tag == "CmdButtonArray" and sub.get("DefaultButtonFace") and "face" not in info:
                    info["face"] = sub.get("DefaultButtonFace")
                if sub.tag == "Face" and sub.get("value") and "face" not in info:
                    info["face"] = sub.get("value")
                if sub.tag == "WeaponArray" and sub.get("Link"):
                    info.setdefault("weapons", []).append(sub.get("Link"))
                if sub.tag == "SourceButtonFace" and sub.get("value"):
                    info.setdefault("sbf", []).append(sub.get("value"))
            old = nodes.get(nid)
            if old:   # the same id again (a later file adds fields): merge
                old[1].extend(refs)
                for k, v in info.items():
                    if k in ("weapons", "sbf"):
                        old[2].setdefault(k, []).extend(v)
                    else:
                        old[2].setdefault(k, v)
            else:
                nodes[nid] = (tag, refs, info)
    return nodes


def trace(nodes, hero_units):
    """effect id -> button face ("@AA" for the basic attack) for every effect in this group."""
    starts = []
    for nid, (tag, _, info) in nodes.items():
        if tag.startswith("CAbil") and info.get("face"):
            starts.append((0, nid, info["face"]))
    for u in hero_units:
        for w in nodes.get(u, ("", [], {}))[2].get("weapons", []):
            if w in nodes:
                starts.append((1, w, "@AA"))
    for nid, (tag, _, info) in nodes.items():
        if tag == "CTalent" and info.get("face"):
            starts.append((2, nid, info["face"]))
    # layer by layer: everything an ability reaches is that ability's, even when a talent's path is shorter
    # (LiLi's Healing Brew heal is one step from the Two For One talent); the weapon next, talents last
    owner = {}
    for layer in (0, 1, 2):
        queue = collections.deque()
        for prio, nid, face in starts:
            if prio == layer and nid not in owner:
                owner[nid] = face
                queue.append(nid)
        while queue:
            nid = queue.popleft()
            for ref in nodes[nid][1]:
                if ref in nodes and ref not in owner and not nodes[ref][0].startswith(("CAbil", "CTalent")):
                    owner[ref] = owner[nid]
                    queue.append(ref)
    out = {}
    for nid, face in owner.items():
        if nodes[nid][0].startswith("CEffect"):
            out[nid] = "@AA" if face in ATTACK_FACES else face
    # every face a hit can be filed under: the traced ones and the effects' own SourceButtonFace
    faces = set(out.values())
    for _, _, info in nodes.values():
        faces.update(f for f in info.get("sbf", []) if f not in ATTACK_FACES)
    return out, sorted(faces)


def table(hero_units, build=None):
    """effect -> face for the given hero units (HeroWizard ...), from the XML of the replay's build (base build
    number). Cached per build in effect_buttons_cache.json."""
    build = build_dir(build)
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    if cache.get("build") != build.name or cache.get("v") != 4:
        cache = {"build": build.name, "v": 4, "heroes": {}}
    missing = [u for u in hero_units if u not in cache["heroes"]]
    if missing:
        for name, files in hero_groups(build / "mods").items():
            nodes = parse(files)
            units = [u for u in missing if u in nodes and nodes[u][0] == "CUnit"]
            if units:
                t, faces = trace(nodes, units)
                for u in units:
                    cache["heroes"][u] = {"effects": t, "faces": faces}
                missing = [u for u in missing if u not in units]
            if not missing:
                break
        for u in missing:
            cache["heroes"][u] = {"effects": {}, "faces": []}
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    out, faces = {}, set()
    for u in hero_units:
        out.update(cache["heroes"][u]["effects"])
        faces.update(cache["heroes"][u]["faces"])
    return out, sorted(faces)


if __name__ == "__main__":
    t, faces = table(sys.argv[1:])
    print(len(t), "effects", len(faces), "faces")
    for k, v in sorted(t.items(), key=lambda kv: kv[1]):
        print(f"{v:40s} {k}")
