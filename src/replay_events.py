# Pull timeline events (hero kills, structure deaths, objective/map events) out of a .StormReplay.
#   python replay_events.py <replay.StormReplay> [--json out.json]
import sys, json, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent / "vendor"))
import mpyq            # noqa: E402
import protocol91756 as protocol  # noqa: E402  (tracker/details layout unchanged in recent builds; checked on 2.57)

LOOPS_PER_SEC = 16
GAME_START_LOOP = 610  # loop where the in-game clock reads 0:00 (minion/gate timer)

STRUCTURES = ("Town", "Fort", "Keep", "TownCannonTower", "Core", "Moonwell", "Gate", "Wall")


def loop_to_clock(loop):
    s = max(0, (loop - GAME_START_LOOP)) // LOOPS_PER_SEC
    return f"{s // 60}:{s % 60:02d}"


def read(path):
    archive = mpyq.MPQArchive(str(path))
    header = protocol.decode_replay_header(archive.header["user_data_header"]["content"])
    build = header["m_version"]["m_baseBuild"]
    details = protocol.decode_replay_details(archive.read_file("replay.details"))
    tracker = list(protocol.decode_replay_tracker_events(archive.read_file("replay.tracker.events")))
    return build, details, tracker


def decode(s):
    return s.decode("utf-8", "replace") if isinstance(s, bytes) else s


def events(path):
    build, details, tracker = read(path)
    players = [{"name": decode(p["m_name"]), "hero": decode(p["m_hero"]), "team": p["m_teamId"]}
               for p in details["m_playerList"]]
    units = {}      # unit tag -> (name, owner player id)
    hero_units = {}  # unit tag -> player index
    out = []
    for e in tracker:
        name = e["_event"]
        loop = e["_gameloop"]
        if name == "NNet.Replay.Tracker.SUnitBornEvent":
            tag = (e["m_unitTagIndex"], e["m_unitTagRecycle"])
            uname = decode(e["m_unitTypeName"])
            units[tag] = (uname, e["m_controlPlayerId"])
            if uname.startswith("Hero") and 1 <= e["m_controlPlayerId"] <= 10:
                hero_units[tag] = e["m_controlPlayerId"] - 1
        elif name == "NNet.Replay.Tracker.SUnitDiedEvent":
            tag = (e["m_unitTagIndex"], e["m_unitTagRecycle"])
            uname, owner = units.get(tag, ("?", 0))
            if tag in hero_units:
                p = players[hero_units[tag]] if hero_units[tag] < len(players) else {}
                killer = e.get("m_killerPlayerId")
                out.append({"loop": loop, "type": "hero_death", "team": p.get("team"),
                            "victim": p.get("hero"), "victim_player": p.get("name"),
                            "killer_player_id": killer})
            elif any(s in uname for s in STRUCTURES):
                team = 0 if owner == 11 else 1 if owner == 12 else None
                out.append({"loop": loop, "type": "structure", "unit": uname, "team": team})
        elif name == "NNet.Replay.Tracker.SStatGameEvent":
            ev = decode(e["m_eventName"])
            if ev in ("PlayerDeath", "EndOfGameTalentChoices", "PlayerInit", "GatesOpen", "PeriodicXPBreakdown",
                      "LootSprayUsed", "LootVoiceLineUsed", "LootWheelUsed", "PlayerSpawned", "TalentChosen",
                      "EndOfGameXPBreakdown", "EndOfGameTimeSpentDead", "EndOfGameUpVotesCollected", "JungleCampCapture",
                      "JungleCampInit", "LevelUp"):
                if ev == "LevelUp":
                    ints = {d["m_key"].decode(): d["m_value"] for d in e["m_intData"] or []}
                    if ints.get("NewLevel") in (10, 20):
                        out.append({"loop": loop, "type": "level", "level": ints["NewLevel"], "player": ints.get("PlayerID")})
                elif ev == "JungleCampCapture":
                    fx = {d["m_key"].decode(): d["m_value"] for d in e["m_fixedData"] or []}
                    st = {d["m_key"].decode(): decode(d["m_value"]) for d in e["m_stringData"] or []}
                    out.append({"loop": loop, "type": "camp", "team": int(fx.get("TeamID", 0) / 4096) - 1,
                                "camp": st.get("CampType")})
                continue
            out.append({"loop": loop, "type": "map_event", "name": ev})
    for o in out:
        o["clock"] = loop_to_clock(o["loop"])
    return {"build": build, "map": decode(details["m_title"]), "players": players, "events": out}


if __name__ == "__main__":
    res = events(sys.argv[1])
    if "--json" in sys.argv:
        pathlib.Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("build", res["build"], "map", res["map"], "events", len(res["events"]))
    from collections import Counter
    print(Counter(e["type"] if e["type"] != "map_event" else "map:" + e["name"] for e in res["events"]).most_common())
    for e in res["events"][:25]:
        print(e)
