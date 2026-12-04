# Icons for the stats pages, as small data URIs (the page stays one portable file):
#   hero portrait  <- herodata (hots_archive/builds/hdp5/<build>/data/herodata_<n>.json) portraits.heroSelect
#   skill / talent <- the same herodata's abilities / subAbilities / talents: buttonId -> icon
# The pictures themselves are hots_scrap's game-extracted PNGs (cloudflare/public/cdn/images).
import io, re, json, base64, pathlib, functools

_P = pathlib.Path(__file__).resolve().parents
ROOT = _P[min(3, len(_P) - 1)]                     # dev PC only
HDP = ROOT / "hots_archive" / "builds" / "hdp5"
IMG = ROOT / "hots_scrap" / "cloudflare" / "public" / "cdn" / "images"
ATTACK = "storm_ui_icon_talent_autoattack_base.png"
SIZE = 48


def _herodata(build):
    dirs = sorted((d for d in HDP.iterdir() if re.fullmatch(r"\d+(\.\d+){3}", d.name)),
                  key=lambda d: int(d.name.rsplit(".", 1)[1]))
    older = [d for d in dirs if int(d.name.rsplit(".", 1)[1]) <= int(build)]
    d = (older or dirs)[-1]
    f = next((d / "data").glob("herodata_*.json"))
    return json.loads(f.read_text(encoding="utf-8"))["items"]


@functools.lru_cache(maxsize=4)
def tables(build):
    """(unitId -> portrait file, buttonId -> icon file)"""
    units, buttons = {}, {}
    for h in _herodata(build).values():
        pic = (h.get("portraits") or {}).get("heroSelect")
        if h.get("unitId") and pic:
            units[h["unitId"]] = "heroportraits/" + pic
        for part in ("abilities", "subAbilities", "talents"):
            groups = h.get(part) or {}
            for lst in (groups.values() if isinstance(groups, dict) else [groups]):
                for e in (lst if isinstance(lst, list) else []):
                    if isinstance(e, dict) and e.get("buttonId") and e.get("icon"):
                        buttons.setdefault(e["buttonId"], "abilitytalents/" + e["icon"])
    return units, buttons


@functools.lru_cache(maxsize=2048)
def data_uri(rel):
    f = IMG / rel
    if not f.exists():
        return None
    from PIL import Image
    im = Image.open(f).convert("RGBA")
    im.thumbnail((SIZE, SIZE))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@functools.lru_cache(maxsize=4)
def xml_buttons(build):
    """buttonId -> icon file from the game's own CButton entries (hots_xml), for faces herodata doesn't list."""
    cache = pathlib.Path(__file__).parent / "catalog_cal" / f"{build}_button_icons.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    import catalog_order as CO
    own, parent = {}, {}
    import xml.etree.ElementTree as ET
    for f in CO.build_dir(build).rglob("*.xml"):
        if "<CButton" not in f.read_text(encoding="utf-8", errors="ignore"):
            continue
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for el in root.iter("CButton"):
            bid = el.get("id")
            if not bid:
                continue
            if el.get("parent"):
                parent.setdefault(bid, el.get("parent"))
            i = el.find("Icon")
            if i is not None and i.get("value"):
                own[bid] = i.get("value")
    out = {}
    for bid in set(own) | set(parent):
        b, seen = bid, set()
        while b and b not in own and b not in seen:
            seen.add(b)
            b = parent.get(b)
        if b in own:
            name = re.split(r"[\\/]", own[b])[-1].lower().rsplit(".", 1)[0] + ".png"
            out[bid] = "abilitytalents/" + name
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def hero(build, unit):
    return tables(build)[0].get(unit)


def button(build, face):
    if face == "@AA":
        return "abilitytalents/" + ATTACK
    if not face:
        return None
    return tables(build)[1].get(face) or xml_buttons(build).get(face)
