# Crowd control an effect can apply, from the game XML (hots_xml/<build>/mods):
#   behaviors: CBehavior* with their parent chain -> kind (기절 / 속박 / 침묵 / 둔화 / 기타) and Duration
#   effects:   CEffect* -> referenced effects and behaviors (CEffectApplyBehavior's Behavior, Duration override)
# cc_of(effect) walks the tree from an effect (a record's root effect: the skill's launch) and lists the enemy
# crowd control it can apply. Only an estimate: talents that change durations, conditional branches, cleanse and
# CC reduction are not followed. Cached per build in catalog_cal/<build>_cc_graph.pkl.
import re, pickle, pathlib, functools
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).parent
CAL = HERE / "catalog_cal"
KIND_PARENT = {"StormStun": "기절", "StormTimeStopParent": "기절", "StormRoot": "속박", "StormSilence": "침묵",
               "StormSlowParent": "둔화", "StormBlind": "기타", "StormBlindNonHeroes": None, "PushPullParent": None}
KIND_CAT = {"Stun": "기절", "DebuffStasis": "기절", "Sleeping": "기절", "DebuffRoot": "속박", "PreventsMovement": "속박",
            "DebuffSilence": "침묵", "Slow": "둔화"}
DEPTH = 7


def _graph(build):
    import effect_buttons as EB
    cache = CAL / f"{build}_cc_graph.pkl"
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    beh, eff, const = {}, {}, {}
    for f in (EB.build_dir(build) / "mods").rglob("*.xml"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        if "<CBehavior" not in text and "<CEffect" not in text and "<const" not in text:
            continue
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            continue
        for el in root:
            nid = el.get("id")
            if not nid:
                continue
            if el.tag == "const" and el.get("value"):
                const[nid] = el.get("value")
            elif el.tag.startswith("CBehavior"):
                b = beh.setdefault(nid, {"parent": None, "dur": None, "cats": set(), "neg": None, "refs": set()})
                b["parent"] = b["parent"] or el.get("parent")
                for sub in el.iter():
                    if sub.tag == "Duration" and sub.get("value"):
                        b["dur"] = sub.get("value")
                    elif sub.tag == "BehaviorCategories" and sub.get("value") == "1":
                        b["cats"].add(sub.get("index"))
                    elif sub.tag == "Alignment" and sub.get("value"):
                        b["neg"] = sub.get("value") == "Negative"
                    elif sub.tag != el.tag:
                        for k, v in sub.attrib.items():
                            if k not in ("index",) and v:
                                b["refs"].update(t for t in re.split(r"[,\s]+", v) if t)
            elif el.tag.startswith("CEffect"):
                e = eff.setdefault(nid, {"parent": None, "beh": None, "dur": None, "refs": set()})
                e["parent"] = e["parent"] or el.get("parent")
                for sub in el.iter():
                    if sub.tag == "Behavior" and sub.get("value"):
                        e["beh"] = sub.get("value")
                    elif sub.tag == "Duration" and sub.get("value") and el.tag == "CEffectApplyBehavior":
                        e["dur"] = sub.get("value")
                    elif sub.tag != el.tag:
                        for k, v in sub.attrib.items():
                            if k not in ("index",) and v:
                                e["refs"].update(t for t in re.split(r"[,\s]+", v) if t)
    def num(v):
        for _ in range(4):
            if v is None or not v.startswith("$"):
                break
            v = const.get(v, const.get(v[1:]))
        try:
            return float(v) if v is not None else None
        except ValueError:
            return None
    for t in (beh, eff):
        for x in t.values():
            x["dur"] = num(x["dur"])
    g = {"beh": beh, "eff": eff}
    cache.write_bytes(pickle.dumps(g))
    return g


class CC:
    def __init__(self, build):
        g = _graph(build)
        self.beh, self.eff = g["beh"], g["eff"]
        self.up = {}
        for x, e in self.eff.items():
            for r in e["refs"]:
                if r in self.eff:
                    self.up.setdefault(r, set()).add(x)

    @functools.lru_cache(maxsize=None)
    def kind(self, b):
        """(kind, duration) of an enemy crowd-control behavior, else None."""
        seen, x, kind, dur, cats, neg = set(), b, None, None, set(), None
        while x and x not in seen and x in self.beh:
            seen.add(x)
            if kind is None and x in KIND_PARENT:
                kind = KIND_PARENT[x] or ""
            v = self.beh[x]
            dur = dur if dur is not None else v["dur"]
            neg = neg if neg is not None else v["neg"]
            cats |= v["cats"]
            x = v["parent"]
        if not kind:
            kind = next((KIND_CAT[c] for c in ("Stun", "DebuffStasis", "Sleeping", "DebuffRoot", "PreventsMovement",
                                                "DebuffSilence", "Slow") if c in cats), None) if kind is None else None
        if not kind or neg is False or not dur or dur <= 0 or dur > 10:
            return None
        return kind, dur

    def kind_of(self, b):
        k = {x[0]: x[1] for x in self.kinds()}.get(b)
        return {"둔화": "감속", "속박": "이동 불가"}.get(k, k)

    def kinds(self):
        """[(behavior, kind, seconds)] of every enemy crowd control"""
        return [(b, *k) for b in sorted(self.beh) if (k := self.kind(b))]

    def _get(self, table, x, field):
        seen = set()
        while x and x not in seen and x in table:
            seen.add(x)
            if table[x][field] is not None:
                return table[x][field]
            x = table[x]["parent"]
        return None

    @functools.lru_cache(maxsize=None)
    def cc_of(self, effect):
        """{behavior: (kind, duration)} reachable from this effect (each behavior once)."""
        out, seen, todo = {}, set(), [(effect, 0)]
        while todo:
            x, d = todo.pop()
            if x in seen or d > DEPTH:
                continue
            seen.add(x)
            if x in self.eff:
                b = self._get(self.eff, x, "beh")
                refs = set(self.eff[x]["refs"])
                if b:
                    refs.add(b)
                    k = self.kind(b)
                    if k:
                        dur = self._get(self.eff, x, "dur")
                        out[b] = (k[0], dur if dur and dur > 0 else k[1])
                for r in sorted(refs, reverse=True):      # fixed order: the same result every run
                    if r in self.eff or (r in self.beh and r != b):
                        todo.append((r, d + 1))
            elif x in self.beh:
                for r in sorted(self.beh[x]["refs"], reverse=True):
                    if r in self.eff:
                        todo.append((r, d + 1))
        return out


    @staticmethod
    def stem(name, n=2):
        return "".join(re.findall(r"[A-Z0-9][a-z0-9]*", name or "")[:n])

    @functools.lru_cache(maxsize=None)
    def cc_hit(self, effect, root=None):
        """CC a damage record can stand for: from the damage effect itself, the effects above it that carry the same
        skill name (its launch set / search / missile), and the record's root when that also carries the name
        (a root number can be a few off, so a root of another skill is ignored)."""
        if not effect or effect not in self.eff:
            return {}
        key = self.stem(effect)
        starts, frontier = {effect}, {effect}
        for _ in range(4):
            frontier = {a for x in frontier for a in self.up.get(x, ()) if self.stem(a) == key} - starts
            starts |= frontier
        out = {}
        for x in sorted(starts):
            out.update(self.cc_of(x))
        if root and self.stem(root) == key and root in self.eff:
            out.update(self.cc_of(root))          # the root last (packs store the two parts apart)
        return out


if __name__ == "__main__":
    import sys
    c = CC(int(sys.argv[1]))
    for e in sys.argv[2:]:
        print(e, c.cc_of(e))
