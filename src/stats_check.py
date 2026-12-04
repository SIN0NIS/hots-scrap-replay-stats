# Compares a stats result (stats_keyframe.py) with the game's own score values: the ones the playback computed
# (exported by the script at the end) and the ones recorded in the original replay (tracker SScoreResultEvent).
#   python stats_check.py <result id>      e.g. 771307
# ours: hero damage = kind 0, siege = kind 1 on structures + minions + mercs/creeps (classes S, M, C), healing =
# kind 2, self-healing = kind 3.
import sys, json, os, pathlib, collections
import timeline as T

STATS_DIR = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "stats"


def recorded(replay):
    for e in T.read(replay)[2]:
        if e["_event"].endswith("SScoreResultEvent"):
            return {T._d(i["m_name"]): [v[0]["m_value"] if v else None for v in i["m_values"]] for i in e["m_instanceList"]}
    return {}


def main():
    res = json.loads((STATS_DIR / f"{int(sys.argv[1]):06d}_result.json").read_text(encoding="utf-8"))
    meta = res["meta"]
    rec = recorded(meta["replay"])
    ours = collections.defaultdict(collections.Counter)
    for c in res["cells"]:
        p, k = c["player"], c["kind"]
        if k == 0:
            ours[p]["HeroDamage"] += c["amount"]
        elif k == 1:
            cls = c["target"][:1]
            ours[p]["SiegeDamage" if cls in "SMC" else "OtherDamage"] += c["amount"]
            ours[p]["StructureDamage" if cls == "S" else "MinionDamage" if cls == "M" else "CreepDamage" if cls == "C" else "X"] += c["amount"]
        elif k == 2:
            ours[p]["Healing"] += c["amount"]
        elif k == 3:
            ours[p]["SelfHealing"] += c["amount"]
    game = res.get("game_scores", {})
    for name in ("HeroDamage", "SiegeDamage", "StructureDamage", "MinionDamage", "CreepDamage", "Healing", "SelfHealing"):
        print(f"== {name}   ours / playback / recorded")
        for p in range(1, 11):
            hero = meta["players"][str(p)]["hero"]
            g = game.get(str(p), game.get(p, {})).get(name)
            r = rec.get(name, [None] * 10)[p - 1]
            print(f"  {p:2d} {hero:16s} {ours[p][name]:10.0f} {g!s:>10} {r!s:>10}")


if __name__ == "__main__":
    main()
