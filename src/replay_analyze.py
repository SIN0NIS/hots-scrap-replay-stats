# Replay statistics from an UNMODIFIED replay: what the replay file records plus what the game's own replay keyframes
# hold while it plays it.
#   python replay_analyze.py <replay.StormReplay> [--no-keyframes] [--out result.json]
# Why unmodified: a converted copy whose map carries any running script (a no-op timer or a no-op damage event was
# enough) plays a different game from the recorded one (tested 2026-12-02: 4:10 kills became 16:12). Plain map swaps
# and file-only changes keep it exact, but the tally then can't run, so the stats come from here instead.
#
# From the replay file (tracker events, no game needed):
#   players / heroes / teams, team level-up loops (talent tiers), talents, deaths (+ killers), final scores (all the
#   game's score values), each player's XP by source (EndOfGameXPBreakdown), each team's XP over time
#   (PeriodicXPBreakdown), mercenary camps, structures destroyed.
# From the keyframes (%TEMP%\Heroes of the Storm\TempKeyFrame*\<loop>Sync, uncompressed game state every 160 loops,
# written while the replay plays; read after it has been played to the end):
#   hero damage, siege damage and healing of every player every 10 game seconds. The game keeps them in one record per
#   player [healing, siege, hero] (fixed point, 12 bytes apart); the record is found in the last keyframe by the final
#   scores, and in every other keyframe by how far stable bytes around it moved.
import os, re, sys, json, glob, struct, pathlib, collections

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import timeline as T  # noqa: E402

TEMP = pathlib.Path(os.environ["TEMP"]) / "Heroes of the Storm"
STATS_DIR = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "stats"
TIERS = (1, 4, 7, 10, 13, 16, 20)
SERIES = ("Healing", "SiegeDamage", "HeroDamage")      # the record's order


def _d(s):
    return T._d(s)


# map events (objectives, camps) for the timeline: everything else the game logs as a stat event
MAP_EV_SKIP = {"GameStart", "PlayerInit", "PlayerSpawned", "LevelUp", "TalentChosen", "GatesOpen", "RegenGlobePickedUp",
               "PlayerDeath", "PeriodicXPBreakdown", "TownStructureInit", "TownStructureDeath", "JungleCampInit"}


def _ev_team(ev, ints, fixed):
    """0 / 1 = the team the event is for, None = neutral (the keys differ by map)"""
    if ev == "BraxisHoldoutMapEventComplete":
        a, b = fixed.get("TeamOrderProgress", 0), fixed.get("TeamChaosProgress", 0)
        return 0 if a > b else 1 if b > a else None
    for k in ("TeamID", "Winning Team", "WinningTeam", "OwningTeam", "Owning Team", "Owning Team of Punisher",
              "Firing Team", "New Owner", "Team"):
        v = ints.get(k, fixed.get(k))
        if v is not None and round(v) in (1, 2):
            return round(v) - 1
        if v is not None and round(v) in (11, 12):         # Tower of Doom's town owner is the team's player slot
            return round(v) - 11
    return None


# map objective units: born .. died, with the last player / team slot that held them (their run on the timeline)
TOWN = ("TownTownHall", "TownCannonTower", "TownMoonwell", "KingsCore")
OBJ_UNITS = {"GardenTerror", "AllianceCavalry", "HordeCavalry", "VehicleDragon", "VolskayaVehicle", "BossDuelLanerHeaven",
             "BossDuelLanerHell", "MercPunisherLaner", "SoulEater", "Payload_Neutral"}


def from_tracker(replay):
    arc = T.mpyq.MPQArchive(str(replay))
    header = T.protocol.decode_replay_header(arc.header["user_data_header"]["content"])
    details = T.protocol.decode_replay_details(arc.read_file("replay.details"))
    tracker = list(T.protocol.decode_replay_tracker_events(arc.read_file("replay.tracker.events")))
    total = header["m_elapsedGameLoops"]
    plist = details["m_playerList"]
    players = {}
    for i, p in enumerate(plist[:10]):
        players[i + 1] = {"name": _d(p["m_name"]), "hero_name": _d(p["m_hero"]), "team": p["m_teamId"],
                          "result": p["m_result"], "hero": ""}
    units, objs, spos, out = {}, {}, {}, collections.defaultdict(list)
    team_level = {0: {1: 0}, 1: {1: 0}}
    scores, xp_player, xp_team = {}, {}, []
    for e in tracker:
        n, loop = e["_event"].rsplit(".", 1)[-1], e["_gameloop"]
        if n == "SUnitBornEvent":
            name, pid = _d(e["m_unitTypeName"]), e["m_controlPlayerId"]
            units[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = (name, pid)
            if name.startswith(TOWN):            # every town building with its place (lanes come from the halls)
                out["structs"].append({"unit": name, "owner": pid, "x": e["m_x"], "y": e["m_y"]})
                spos[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = (e["m_x"], e["m_y"])
            if name in OBJ_UNITS:
                objs[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = {"unit": name, "born": loop, "died": None,
                                                                       "owner": pid if 1 <= pid <= 12 else None}
            if name.startswith("Hero") and pid in players and not players[pid]["hero"]:
                players[pid]["hero"] = name
        elif n == "SUnitOwnerChangeEvent":
            o = objs.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]))
            if o and 1 <= e["m_controlPlayerId"] <= 12:
                o["owner"] = e["m_controlPlayerId"]
        elif n == "SUnitDiedEvent":
            if (e["m_unitTagIndex"], e["m_unitTagRecycle"]) in objs:
                objs[(e["m_unitTagIndex"], e["m_unitTagRecycle"])]["died"] = loop
            name, owner = units.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]), ("", 0))
            if name.startswith(TOWN):
                x, y = spos.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]), (None, None))
                out["struct_died"].append({"loop": loop, "unit": name, "owner": owner, "x": x, "y": y})
            if name.startswith("Hero") and owner in players:
                out["deaths"].append({"loop": loop, "player": owner, "killer_player": e.get("m_killerPlayerId")})
        elif n == "SUnitRevivedEvent":
            name, owner = units.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]), ("", 0))
            if name.startswith("Hero") and owner in players:
                out["revives"].append({"loop": loop, "player": owner})
        elif n == "SStatGameEvent":
            ev = _d(e["m_eventName"])
            ints = T._kv(e["m_intData"])
            fixed = {k: v / 4096 for k, v in T._kv(e["m_fixedData"]).items()}
            strs = {k: _d(v) for k, v in T._kv(e.get("m_stringData")).items()}
            if ev == "LevelUp" and ints.get("PlayerID") in players:
                t = players[ints["PlayerID"]]["team"]
                team_level[t].setdefault(ints["Level"], loop)
            elif ev == "GatesOpen":
                out["gates"].append(loop)
            elif ev == "TalentChosen" and ints.get("PlayerID") in players:
                out["talents"].append({"loop": loop, "player": ints["PlayerID"], "talent": strs.get("PurchaseName")})
            elif ev == "PlayerDeath":
                # every takedown participant comes as its own "KillingPlayer" entry (a dict keeps only one)
                kills = [i["m_value"] for i in e["m_intData"] or [] if _d(i["m_key"]).startswith("KillingPlayer")]
                out["player_deaths"].append({"loop": loop, "player": ints.get("PlayerID"), "killers": kills})
            elif ev == "EndOfGameXPBreakdown":
                xp_player[ints.get("PlayerID")] = {k: v for k, v in fixed.items()}
            elif ev == "PeriodicXPBreakdown":
                xp_team.append({"loop": loop, "team": ints.get("Team", 0) - 1, **fixed})
            elif ev == "JungleCampCapture":
                out["camps"].append({"loop": loop, "team": round(fixed.get("TeamID", 0)) - 1, "camp": strs.get("CampType")})
            elif ev not in MAP_EV_SKIP and not ev.startswith(("EndOfGame", "Loot")):
                out["map_events"].append({"loop": loop, "ev": ev, "team": _ev_team(ev, ints, fixed)})
            if ev == "TownStructureDeath":
                out["structures"].append({"loop": loop, "killers": [i["m_value"] for i in e["m_intData"] or []
                                                                     if _d(i["m_key"]).startswith("KillingPlayer")]})
        elif n == "SScoreResultEvent":
            for inst in e["m_instanceList"]:
                vals = [v[0]["m_value"] if v else None for v in inst["m_values"]][:10]
                scores[_d(inst["m_name"])] = vals
    out["obj_units"] = [dict(o, team=(o["owner"] - 11 if o["owner"] in (11, 12) else
                                      players[o["owner"]]["team"] if o["owner"] in players else None)) for o in objs.values()]
    return {"total_loops": total, "build": header["m_version"]["m_baseBuild"], "players": players,
            "team_level": team_level, "scores": scores, "xp_player": xp_player, "xp_team": xp_team,
            **{k: v for k, v in out.items()}}


# ---- keyframes ---------------------------------------------------------------------------------------------------
def keyframes():
    files = glob.glob(str(TEMP / "TempKeyFrame*" / "*Sync"))
    return sorted(((int(re.match(r"(\d+)", pathlib.Path(f).name)[1]), f) for f in files))


def _rec(b, pos, p):
    return [struct.unpack_from("<i", b, pos - 8 + 12 * (p - 1) + 4 * k)[0] / 4096 for k in range(3)]


def find_record(b, scores):
    """Position of player 1's hero damage in the last keyframe: 10 values 12 bytes apart that sit just under the final
    hero damage, with siege damage 4 and healing 8 bytes before (the last keyframe is up to 159 loops short of the end)."""
    final = {k: scores.get(k) for k in SERIES}
    if any(v is None for v in final.values()):
        return None
    target = final["HeroDamage"][0]
    for off in range(4):
        start = off
        while True:
            i = None
            # scan fixed-point values close to player 1's final hero damage
            for j in range(start, len(b) - 120, 4):
                v = struct.unpack_from("<i", b, j)[0] / 4096
                if 0.85 * target - 5 <= v <= target + 1:
                    i = j
                    break
            if i is None:
                break
            ok = True
            for p in range(1, 11):
                rec = _rec(b, i, p)
                for k, name in enumerate(SERIES):
                    f = final[name][p - 1]
                    if not (0.85 * f - 5 <= rec[k] <= f + 1):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                return i
            start = i + 4
    return None


def find_record_fast(b, scores):
    import numpy as np
    final = [scores[k] for k in SERIES]
    for off in range(4):
        a = np.frombuffer(b[off:off + ((len(b) - off) // 4) * 4], dtype="<i4").astype(np.float64) / 4096
        n = len(a) - 40
        ok = np.ones(n, bool)
        for p in range(10):
            for k in range(3):
                f = final[k][p]
                seg = a[3 * p + k: 3 * p + k + n]
                ok &= (seg >= 0.85 * f - 5) & (seg <= f + 1)
                if not ok.any():
                    break
            if not ok.any():
                break
        idx = np.nonzero(ok)[0]
        if len(idx):
            return int(idx[0] * 4 + off + 8)     # hero damage is the record's third value
    return None


def shift(ref, b, pos, span=300000, step=1024):
    """How far the bytes around pos in ref moved in b (most common offset of unique 48-byte chunks)."""
    deltas = collections.Counter()
    for off in range(max(0, pos - span), min(len(ref) - 48, pos + span), step):
        chunk = ref[off:off + 48]
        if len(set(chunk)) < 12:
            continue
        i = b.find(chunk)
        if i >= 0 and b.find(chunk, i + 1) < 0:
            deltas[i - off] += 1
    return deltas.most_common(1)[0][0] if deltas else None


def same_place(ref, b, pos, d):
    """Do the bytes around pos in ref sit at pos + d in b? (a few distinctive 48-byte chunks within 64 KB)"""
    hits = tries = 0
    for off in range(pos - 32768, pos + 32768, 4096):
        chunk = ref[off:off + 48]
        if off < 0 or len(set(chunk)) < 12:
            continue
        tries += 1
        hits += b[off + d:off + d + 48] == chunk
    return tries and hits >= tries * 0.7


# GameLib's per-player score struct (libGame_gv_scoreValues, 100 bytes a player): live during the game, unlike the
# end-of-game summary. Field offsets from damage taken; (offset, type) with type "i" int or "f" fixed (/4096).
SV_STRIDE = 100
SV_FIELDS = {"DamageTaken": (0, "i"), "DamageSoaked": (4, "i"), "ExperienceContribution": (-8, "f"),
             "TimeCCdEnemyHeroes": (-4, "f"), "Takedowns": (-28, "f"), "Deaths": (-24, "f"), "Assists": (-40, "f"),
             "MinionKills": (-12, "i"), "PhysicalDamage": (12, "i"), "SpellDamage": (16, "i")}


def find_score_values(b, scores):
    """Position of player 1's damage taken: 10 ints 100 bytes apart just under the final damage taken."""
    import numpy as np
    final = scores.get("DamageTaken")
    if not final or None in final[:10]:
        return None
    for off in range(4):
        a = np.frombuffer(b[off:off + ((len(b) - off) // 4) * 4], dtype="<i4").astype(np.float64)
        n = len(a) - 25 * 9
        ok = np.ones(n, bool)
        for p in range(10):
            seg = a[25 * p: 25 * p + n]
            f = final[p]
            ok &= (seg >= 0.85 * f - 5) & (seg <= f + 1)
            if not ok.any():
                break
        idx = np.nonzero(ok)[0]
        if len(idx):
            return int(idx[0] * 4 + off)
    return None


def _sv(b, pos, p):
    out = {}
    for name, (k, t) in SV_FIELDS.items():
        v = struct.unpack_from("<i", b, pos + k + SV_STRIDE * (p - 1))[0]
        out[name] = round(v / 4096, 1) if t == "f" else v
    return out


def from_keyframes(scores):
    frames = keyframes()
    if not frames:
        return None
    last = open(frames[-1][1], "rb").read()
    pos = find_record_fast(last, scores)
    if pos is None:
        return {"error": "score record not found in the last keyframe (was the replay played to the end?)"}
    sv_pos = find_score_values(last, scores)
    series, d_prev, s_prev = [], 0, 0
    for loop, f in reversed(frames):            # neighbours move little: try the last offset first
        b = last if f == frames[-1][1] else open(f, "rb").read()
        d = 0 if b is last else (d_prev if same_place(last, b, pos, d_prev) else shift(last, b, pos, span=80000, step=2048))
        if d is None:
            continue
        if d is None:
            continue
        d_prev = d
        s = None
        if sv_pos is not None:
            s = 0 if b is last else (s_prev if same_place(last, b, sv_pos, s_prev) else shift(last, b, sv_pos, span=80000, step=2048))
            if s is not None:
                s_prev = s
        row = {"loop": loop}
        for p in range(1, 11):
            rec = _rec(b, pos + d, p)
            row[p] = dict(zip(SERIES, (round(x, 1) for x in rec)))
            if s is not None:
                row[p].update(_sv(b, sv_pos + s, p))
        series.append(row)
    series.reverse()
    # sanity: values never go down; frames that break it were misplaced. The score-struct values are checked apart
    # and only they are dropped from a frame when only they are off.
    keys2 = ("DamageTaken", "ExperienceContribution")
    clean, prev, prev2 = [], None, None
    for row in series:
        if prev and any(row[p][k] < prev[p][k] - 1 for p in range(1, 11) for k in SERIES):
            continue
        if "DamageTaken" in row[1]:
            if any(row[p][k] < 0 or (prev2 and row[p][k] < prev2[p][k] - 1) for p in range(1, 11) for k in keys2):
                for p in range(1, 11):
                    for k in SV_FIELDS:
                        row[p].pop(k, None)
            else:
                prev2 = row
        clean.append(row)
        prev = row
    return {"record_pos": pos, "score_values_pos": sv_pos, "frames": len(frames), "series": clean,
            "dropped": len(series) - len(clean)}


def main():
    replay = pathlib.Path(sys.argv[1])
    res = {"replay": str(replay), **from_tracker(replay)}
    if "--no-keyframes" not in sys.argv:
        res["keyframes"] = from_keyframes(res["scores"])
    out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else \
        STATS_DIR / (replay.stem + ".analysis.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    kf = res.get("keyframes") or {}
    print("players", [p["hero"] for p in res["players"].values()])
    print("keyframes", kf.get("frames"), "series", len(kf.get("series", [])), "dropped", kf.get("dropped"), kf.get("error", ""))
    print("->", out)


if __name__ == "__main__":
    main()
