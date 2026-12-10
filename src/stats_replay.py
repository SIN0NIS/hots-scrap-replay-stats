# Makes a stats copy of a replay: the battleground map gets tools/stats.py's damage / healing tally (plus the usual
# camera data), and the copy points at that map. Archives are written the way the published viewer does it
# (hots_replay_view/tools/mpqwrite.py, StormLib): only the changed files are replaced inside a copy of the original,
# so both archives keep their own MPQ format. The original replay is only read.
#   python stats_replay.py <replay.StormReplay>
# Output: "<same name> (통계).StormReplay" next to the original; map: <game>\Maps\Heroes\SinonisReplayMaps\<map>_stats_<hash>.
import os, sys, json, shutil, hashlib, pathlib

HERE = pathlib.Path(__file__).parent
VIEWER = HERE.parents[1] / "hots_replay_view" / "tools"   # the published camera tool (StormLib writer)
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(VIEWER / "vendor"))
sys.path.insert(0, str(VIEWER))
import mpyq                       # noqa: E402
import versioned as V             # noqa: E402
import mpqwrite                   # noqa: E402
import convert_replay as C        # noqa: E402  (viewer's: cache lookup, game path, tags)
import stats                      # noqa: E402

SUFFIX = " (통계)"
NL, BS = chr(13) + chr(10), chr(92)
BOM = b"\xef\xbb\xbf"
META_DIR = C.WORK.parent / "stats"      # %LOCALAPPDATA%\SinonisReplay\stats\<id>.json
HIST_LIMIT = 20000                      # effect history entries a hero keeps (the game's own default is 30)
EXTRA_LOOPS = 320                      # 20 s past the recorded end: at least one keyframe after the final tally


SKIP_PARENTS = {"MISSILE", "MISSILE_INVULNERABLE", "MISSILE_HALFLIFE", "ITEM", "BEACON", "PATHINGBLOCKER"}


def all_units(build, mods):
    """Every CUnit id the replay's game loads (core, heroes, heroesdata, hero mods, its battleground mods), missiles
    and the like left out: the "full" copy lets all of them keep their damage history (siege: minions, structures,
    mercenaries, summons). Only ids that already exist are overridden, so no new catalog entry appears."""
    import re as _re
    import catalog_order as CO
    root = CO.build_dir(build)
    dirs = [root / "core.stormmod", root / "heroes.stormmod", root / "heroesdata.stormmod", root / "heromods"]
    dirs += [CO.mod_dir(root, m) for m in mods]
    ids = {}
    for d in dirs:
        for f in d.rglob("*.xml") if d.exists() else []:
            for m in _re.finditer(r'<CUnit id="([^"]+)"(?: parent="([^"]+)")?', f.read_text(encoding="utf-8", errors="ignore")):
                ids.setdefault(m.group(1), m.group(2))
    return sorted(u for u, par in ids.items() if par not in SKIP_PARENTS and u not in SKIP_PARENTS)


def extend_replay(path, extra):
    """Lengthens the copy's header game-loop count (in place, same byte size) so playback runs past the recorded end
    and the game writes one more replay keyframe (%TEMP%\\Heroes of the Storm\\TempKeyFrameP1, every 160 loops) after
    the stats script's final tally. Nothing is recorded there, so the game itself is unchanged."""
    raw = bytearray(path.read_bytes())
    if raw[:4] != b"MPQ\x1b":
        raise SystemExit("no replay user-data header")
    size = int.from_bytes(raw[12:16], "little")
    head = V.parse(bytes(raw[16:16 + size]))
    loops = V.field(head, 3)[1]
    V.set_field(head, 3, [9, loops + extra])
    new = V.write(head)
    if len(new) != size:
        raise SystemExit("header size would change")
    raw[16:16 + size] = new
    path.write_bytes(bytes(raw))


# --- random-hero (ARAM) games, 2026-12-06 (tested on all four maps of the mode).
# Their maps are brawl maps: pointing the replay at a local map fails with a mod-data mismatch, and the game checks
# a cache map's bytes against its name (the sha256) at load and fetches the original again. So the edited map goes
# into the Battle.net cache as a NEW file named by its own sha256, the copy's 32-byte map hash (details, initData,
# battlelobby) is pointed at it, and the file is removed once the result is made (or at the next start).
# With every unit limited (as on normal maps) Industrial District played a different game (09: 5/10); heroes only
# played right (11 / 13), and so did every unit but walls, gates and Tassadar's force-wall art (14: 10/10, hero
# damage 97-102%, siege split by skill again). Those are left out on random-hero maps (ARAM_SKIP).
ADDED = pathlib.Path(os.environ.get("LOCALAPPDATA", HERE)) / "SinonisReplay" / "cache_added"   # what we put in the cache
ARAM_AMM = 50101
# units whose history limit may make a playback leave the real game: born in both drifting Industrial District ARAM
# games with every unit limited, and in none of eight that played right with the same limit. Not narrowed down yet;
# a normal-map result that shows them gets a warning (donut_app), to learn more.
SUSPECTS = ()     # were walls / gates / force-wall art: no longer limited anywhere (ARAM_SKIP), 2026-12-08
DTH_OFF = ("warheadjunction",)          # maps where the death-history reader (dth_script) changes the game
OTHERS_LIMIT = ("full", "fullpos", "fullposq")      # copies that limit non-hero units too (normal maps)
ARAM_SKIP = ("TownWall", "TownGate", "TassadarForceWall")     # unit ids (prefixes) random-hero copies don't limit


def is_aram(replay):
    """the game mode in replay.initData is ARAM (random heroes)"""
    try:
        import timeline as T
        ini = T.protocol.decode_replay_initdata(T.mpyq.MPQArchive(str(replay)).read_file("replay.initData"))
        return ini["m_syncLobbyState"]["m_gameDescription"]["m_gameOptions"].get("m_ammId") == ARAM_AMM
    except Exception:
        return False


def suspects(replay):
    """SUSPECTS unit types born in this replay (tracker events)"""
    import replay_events
    _, _, tracker = replay_events.read(replay)
    born = {replay_events.decode(e["m_unitTypeName"]) for e in tracker if e["_event"] == "NNet.Replay.Tracker.SUnitBornEvent"}
    return sorted(born & set(SUSPECTS))


def merge_unitdata(orig, ours):
    """the map's own UnitData.xml with our <CUnit> history entries added (inside its entry for the same id)"""
    import re
    text = orig.decode("utf-8-sig")
    add = ours.decode("utf-8")
    for m in re.finditer(r'  <CUnit id="([^"]+)">' + NL + '(.*?)  </CUnit>' + NL, add, re.S):
        uid, body = m.group(1), m.group(2)
        own = re.search(r'(<CUnit id="' + re.escape(uid) + r'"[^/>]*>)', text)
        if own:
            text = text[:own.end()] + NL + body.rstrip() + text[own.end():]
        else:
            text = text.replace("</Catalog>", m.group(0) + "</Catalog>", 1)
    return text.replace('encoding="us-ascii"', 'encoding="utf-8"').encode("utf-8")


def cleanup_cache():
    """remove the cache maps we added; the game may still hold one open -> [(path, ok, note)], try again later"""
    out = []
    for rec in sorted(ADDED.glob("*.json")) if ADDED.exists() else []:
        try:
            path = pathlib.Path(json.loads(rec.read_text(encoding="utf-8"))["path"])
        except (OSError, ValueError, KeyError):
            rec.unlink(missing_ok=True)
            continue
        try:
            path.unlink(missing_ok=True)
            rec.unlink()
            out.append((path, True, "removed"))
        except OSError as e:
            out.append((path, False, str(e)))
    return out


def cache_copy(replay, suffix, cache_map, built, meta_file):
    """ARAM: the edited map as a new cache file + the replay copy pointing at it (no sync checks, 20 s longer)"""
    cache_map = pathlib.Path(cache_map)
    old = bytes.fromhex(cache_map.stem)
    data = pathlib.Path(built).read_bytes()
    new_hex = hashlib.sha256(data).hexdigest()
    new = bytes.fromhex(new_hex)
    dest = cache_map.parents[2] / new_hex[:2] / new_hex[2:4] / (new_hex + cache_map.suffix)
    ADDED.mkdir(parents=True, exist_ok=True)
    (ADDED / (new_hex + ".json")).write_text(json.dumps({"path": str(dest)}), encoding="utf-8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:     # the same replay again: the same bytes, maybe still held open by the game -> keep that file
        same = dest.exists() and dest.stat().st_size == len(data) and hashlib.sha256(dest.read_bytes()).hexdigest() == new_hex
    except OSError:
        same = False
    if not same:
        dest.write_bytes(data)
    arc = mpyq.MPQArchive(str(replay))
    put = {}
    for n in ("replay.details", "replay.initData", "replay.server.battlelobby"):
        b = arc.read_file(n)
        c = b.replace(old, new).replace(cache_map.stem.encode(), new_hex.encode())
        if c == b:
            raise SystemExit(f"map hash not found in {n}")
        put[n] = c
    for k in range(1, 50):
        out = replay.with_name(replay.stem + (suffix if k == 1 else f"{suffix[:-1]}-{k})") + replay.suffix)
        try:
            mpqwrite.rewrite(replay, out, put=put, delete=["replay.sync.events"])
            break
        except PermissionError:
            continue
    extend_replay(out, EXTRA_LOOPS)
    print("cache  ", dest, "(new file; the original", cache_map.name[:12], "untouched)")
    print("replay ", out)
    print("meta   ", meta_file)
    return out, meta_file


def main(replay, minimal=False, variant=None):
    """minimal (--minimal): the script only exports the game's own scores at the end (a drift test); the copy is
    then named "(통계-최소)". variant (--variant dummy|empty): other drift tests, "(통계-<variant>)"."""
    replay = pathlib.Path(replay)
    suffix = f" (통계-{variant})" if variant else " (통계-최소)" if minimal else SUFFIX
    details = V.parse(mpyq.MPQArchive(str(replay)).read_file("replay.details"))
    node = V.field(details, C.TAG_CACHE_HANDLES)
    handles = [n[1] for n in node[1][1]] if node and node[1] else []
    src_map, map_arc = C.find_map(handles)
    name, mods = C.map_name(map_arc)
    aram = False
    if any("heroesbrawlmods" in m.lower() for m in mods):
        aram = is_aram(replay) and variant in ("full", "fullpos", "fullposq")
        if not aram:
            raise SystemExit("brawl replay: the map can't be swapped (mod-data mismatch)")
    else:
        mods = C.mod_chain(handles) or mods

    # map: only MapScript.galaxy that starts the tally + the tally script. No camera data: the viewer's camera files
    # (player zoom table, yaw) are part of the synchronized state, and a playback that drifts from the recorded game
    # tallies a different game (2026-12-02: our tally = the playback's own score, both far below the recorded one).
    put = {}
    raw = map_arc.read_file("MapScript.galaxy")
    script = stats.patch_mapscript(raw.decode("utf-8-sig"))
    # the dump names this id; the reader finds the meta (heroes, skill index -> face) by it
    info = stats.meta(replay)
    replay_id = int(hashlib.md5(replay.name.encode("utf-8")).hexdigest()[:8], 16) % 1000000
    META_DIR.mkdir(parents=True, exist_ok=True)
    meta_file = META_DIR / f"{replay_id:06d}.json"
    meta_file.write_text(json.dumps({**{k: v for k, v in info.items() if k != "table"}, "replay": str(replay)},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
    if variant == "dummy":        # drift test A: only a harmless file added to the map
        put["Base.StormData\\SinonisDummy.txt"] = b"sinonis drift test\r\n"
    elif variant == "empty":      # drift test B: the script hook with an empty init
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = (
            'include "TriggerLibs/NativeLib"\r\n\r\nvoid ' + stats.SCRIPT_NAME + "_Init () {\r\n}\r\n").encode("ascii")
    elif variant == "timer":      # drift test C: only a 0.25 s periodic trigger that does nothing
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = (
            'include "TriggerLibs/NativeLib"\r\n\r\ntrigger libSNST_gv_tick;\r\n\r\n'
            "bool libSNST_gt_Tick_Func (bool testConds, bool runActions) {\r\n    return true;\r\n}\r\n\r\n"
            "void " + stats.SCRIPT_NAME + "_Init () {\r\n"
            '    libSNST_gv_tick = TriggerCreate("libSNST_gt_Tick_Func");\r\n'
            "    TriggerAddEventTimePeriodic(libSNST_gv_tick, 0.25, c_timeGame);\r\n}\r\n").encode("ascii")
    elif variant == "events":     # drift test E: damage / heal event triggers that do nothing, no global variables
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = (
            'include "TriggerLibs/NativeLib"\r\n\r\n'
            "bool libSNST_gt_Damage_Func (bool testConds, bool runActions) {\r\n    return true;\r\n}\r\n\r\n"
            "bool libSNST_gt_Heal_Func (bool testConds, bool runActions) {\r\n    return true;\r\n}\r\n\r\n"
            "void " + stats.SCRIPT_NAME + "_Init () {\r\n    trigger lv_t;\r\n\r\n"
            '    lv_t = TriggerCreate("libSNST_gt_Damage_Func");\r\n'
            "    TriggerAddEventUnitDamaged(lv_t, null, c_unitDamageTypeAny, c_unitDamageEither, null);\r\n"
            '    lv_t = TriggerCreate("libSNST_gt_Heal_Func");\r\n'
            "    TriggerAddEventUnitHealed(lv_t, null, c_unitVitalLife, null);\r\n}\r\n").encode("ascii")
    elif variant == "globals":    # drift test G: the empty hook plus one global int, nothing executed
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = (
            'include "TriggerLibs/NativeLib"\r\n\r\nint libSNST_gv_probe;\r\n\r\n'
            "void " + stats.SCRIPT_NAME + "_Init () {\r\n}\r\n").encode("ascii")
    elif variant == "histlimit":  # data only, no script: every hero keeps its whole effect history (not just 30)
        units = ["StormHero", "StormHeroMounted"] + sorted({v["hero"] for v in info["players"].values() if v["hero"]})
        body = "".join(f'  <CUnit id="{u}">\r\n    <EffectHistoryLimit index="Damage" value="{HIST_LIMIT}"/>\r\n'
                       f'    <EffectHistoryLimit index="Healing" value="{HIST_LIMIT}"/>\r\n  </CUnit>\r\n' for u in units)
        put["Base.StormData\\GameData\\UnitData.xml"] = (
            '<?xml version="1.0" encoding="utf-8"?>\r\n<Catalog>\r\n' + body + "</Catalog>\r\n").encode("utf-8")
    elif variant in ("full", "fullpos", "fullposq") or str(variant)[:2].isdigit():   # histlimit + every other unit keeps its damage history too (siege targets)
        heroes = ["StormHero", "StormHeroMounted"] + sorted({v["hero"] for v in info["players"].values() if v["hero"]})
        import gamedata
        others = [u for u in gamedata.unit_ids(int(str(info["build"]).rsplit(".", 1)[-1]), mods) if u not in heroes]
        # walls, gates and Tassadar's force-wall art keep the game's own limit on every map: limiting them made
        # random-hero Industrial District (2026-12-06) and normal Hanamura (2026-12-08, bisected to TownWallRadial*)
        # play a different game
        others = [u for u in others if not u.startswith(ARAM_SKIP)]
        hist = lambda u, both: (f'  <CUnit id="{u}">' + NL + f'    <EffectHistoryLimit index="Damage" value="{HIST_LIMIT}"/>' + NL
                                + (f'    <EffectHistoryLimit index="Healing" value="{HIST_LIMIT}"/>' + NL if both else "")
                                + "  </CUnit>" + NL)
        body = "".join(hist(u, True) for u in heroes) + "".join(hist(u, False) for u in others)
        put["Base.StormData" + BS + "GameData" + BS + "UnitData.xml"] = (
            '<?xml version="1.0" encoding="utf-8"?>' + NL + "<Catalog>" + NL + body + "</Catalog>" + NL).encode("utf-8")
        print("units  ", len(heroes), "heroes +", len(others), "others")
        import pos_script
        # fullpos: 09 (1/8 s) + once a second life / shields / energy / speed and the CC tick sums ("passq": 8 maps
        # played the same as the untouched replay, 2026-12-10). No quest reads: strings drift the game (리플 변환 규칙.md)
        mode = {"fullpos": "passq", "fullposq": "passq"}.get(variant) or pos_script.TESTS.get(variant)
        if mode:  # + hero positions every 2 loops (or a drift test of it): no new trigger, see pos_script.py
            try:
                slots = None
                if mode == "passq" and (pos_script.QUEST_READ or os.environ.get("SINONIS_QTEST") == "quest"):   # tests only
                    import quest_table
                    slots = quest_table.slots(replay, info["build"])
                    print("quest  ", {p: [b for _, b in v] for p, v in slots.items()})
                put[pos_script.LIB_PATH] = pos_script.patch_gamelib(pos_script.gamelib_source(info["build"]), replay_id, mode, slots)
                print("pos    ", pos_script.LIB_PATH, "(recorder id", replay_id, ")")
                try:    # + the effect history of every dying unit (heroes, minions, summons) read at its death
                    # (turned off for a few hours on 2026-12-08 over Haunted Mines drifting; the cause was the
                    # UnitData.xml replace below, not this reader. SINONIS_DTH=0 still turns it off.)
                    if os.environ.get("SINONIS_DTH") == "0":
                        raise SystemExit("off (SINONIS_DTH=0)")
                    # maps where reading the dying hero's history plays another game (drift tests 2026-12-09,
                    # Warhead Junction 98858: dummy / histlimit / full / fullpos without it = the real game, with it
                    # the copy left at 7:40; Warhead Junction 98348 the same way). Positions stay on there.
                    if any(x in m.lower() for m in mods for x in DTH_OFF):
                        raise SystemExit("off on this map (it changes the game here)")
                    import dth_script
                    put[pos_script.LIB_PATH] = dth_script.patch_bytes(put[pos_script.LIB_PATH])
                    print("dth    ", pos_script.LIB_PATH, "(death history reader)")
                except (Exception, SystemExit) as e:    # its hooks not found in this build: positions only
                    print("dth     skipped:", e)
            except SystemExit as e:
                if variant not in ("fullpos", "fullposq"):
                    raise
                # a build without our GameLib copy, or one whose per-loop trigger changed shape: the stats as before
                print("pos     skipped:", e)
    elif variant == "calib":      # catalog calibration (calib.py): the playback may drift, only the catalogs are read
        import calib
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = calib.galaxy(
            info["build"], [m for m in mods if "heroesmapmods" in m.lower()], stats.SCRIPT_NAME).encode("ascii")
    elif variant == "names":      # histlimit + calib.galaxy_names: effect names printed on first damage
        import calib
        units = ["StormHero", "StormHeroMounted"] + sorted({v["hero"] for v in info["players"].values() if v["hero"]})
        body = "".join(f'  <CUnit id="{u}">\r\n    <EffectHistoryLimit index="Damage" value="{HIST_LIMIT}"/>\r\n'
                       f'    <EffectHistoryLimit index="Healing" value="{HIST_LIMIT}"/>\r\n  </CUnit>\r\n' for u in units)
        put["Base.StormData\\GameData\\UnitData.xml"] = (
            '<?xml version="1.0" encoding="utf-8"?>\r\n<Catalog>\r\n' + body + "</Catalog>\r\n").encode("utf-8")
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = calib.galaxy_names(
            info["build"], stats.SCRIPT_NAME).encode("ascii")
    elif variant == "allfx":      # calib.galaxy_allfx: every damage / healer effect fired once on known victims
        import calib
        units = ["StormHero", "StormHeroMounted"] + list(calib.ALLFX_VICTIMS)
        body = "".join(f'  <CUnit id="{u}">\r\n    <EffectHistoryLimit index="Damage" value="{HIST_LIMIT}"/>\r\n'
                       f'    <EffectHistoryLimit index="Healing" value="{HIST_LIMIT}"/>\r\n  </CUnit>\r\n' for u in units)
        put["Base.StormData\\GameData\\UnitData.xml"] = (
            '<?xml version="1.0" encoding="utf-8"?>\r\n<Catalog>\r\n' + body + "</Catalog>\r\n").encode("utf-8")
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = calib.galaxy_allfx(
            info["build"], stats.SCRIPT_NAME).encode("ascii")
    elif variant == "anchors":    # catalog anchors (calib.galaxy_anchors): the game prints real names by index
        import calib
        idx = json.loads(pathlib.Path(sys.argv[sys.argv.index("--idx") + 1]).read_text()) if "--idx" in sys.argv else {}
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = calib.galaxy_anchors(
            info["build"], idx, stats.SCRIPT_NAME).encode("ascii")
    elif variant == "notick":     # drift test D: the minimal script without its periodic trigger
        g = stats.galaxy(replay, replay_id, info, True)
        g = g.replace('    libSNST_gv_tick = TriggerCreate("libSNST_gt_Tick_Func");\n', "")
        g = g.replace("    TriggerAddEventTimePeriodic(libSNST_gv_tick, 0.25, c_timeGame);\n", "")
        if "TriggerAddEventTimePeriodic" in g:
            raise SystemExit("notick: periodic trigger still there")
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = g.encode("utf-8")
    else:
        put["MapScript.galaxy"] = (BOM if raw.startswith(BOM) else b"") + script.encode("utf-8")
        put["Base.StormData\\" + stats.SCRIPT_NAME + ".galaxy"] = stats.galaxy(replay, replay_id, info, minimal).encode("utf-8")
    ud = "Base.StormData" + BS + "GameData" + BS + "UnitData.xml"
    if ud in put:     # keep the map's own unit edits (2026-12-08: replacing the file broke Haunted Mines, whose
        #               own UnitData.xml sets the mine holes and ladders: the playback left the real game at ~3:15)
        empty = ('<?xml version="1.0" encoding="utf-8"?>' + NL + "<Catalog>" + NL + "</Catalog>" + NL).encode()
        put[ud] = merge_unitdata(map_arc.read_file(ud) or empty, put[ud])
    C.WORK.mkdir(parents=True, exist_ok=True)
    built = C.WORK / f"{name}_stats.StormMap"
    mpqwrite.rewrite(src_map, built, put=put)
    names = {n.decode() for n in (mpyq.MPQArchive(str(built), listfile=True).files or [])}
    missing = [n for n in put if n not in names]
    if missing:
        raise SystemExit(f"not in the built map: {missing}")
    if aram:
        return cache_copy(replay, suffix, src_map, built, meta_file)
    map_rel = f"{C.MAP_DIR_REL}/{name}_stats_{hashlib.md5(built.read_bytes()).hexdigest()[:8]}.StormMap"
    dest_map = C.GAME / "Maps" / pathlib.PurePosixPath(map_rel)
    dest_map.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built, dest_map)

    # replay copy: same details edit as the viewer (local map, no cache handles, mod list), sync checks dropped.
    # (Keeping the replay's own cache handles for the mods fails with a mod-data mismatch, tested 2026-12-02.)
    V.set_field(details, C.TAG_MAP_FILE, V.blob(map_rel.encode()))
    V.set_field(details, C.TAG_CACHE_HANDLES, V.optional(V.array([])))
    V.set_field(details, C.TAG_MOD_PATHS, V.optional(V.array(
        [V.blob(b"Mods/Heroes.StormMod"), V.blob(b"Mods/HeroesData.StormMod")] + [V.blob(m.encode()) for m in mods])))
    for n in range(1, 50):   # a copy the game still has open can't be replaced: take the next name
        out = replay.with_name(replay.stem + (suffix if n == 1 else f"{suffix[:-1]}-{n})") + replay.suffix)
        try:
            mpqwrite.rewrite(replay, out, put={"replay.details": V.write(details)}, delete=["replay.sync.events"])
            break
        except PermissionError:
            continue

    extend_replay(out, EXTRA_LOOPS)
    check = mpyq.MPQArchive(str(out))
    assert b"replay.sync.events" not in check.files
    assert V.field(V.parse(check.read_file("replay.details")), C.TAG_MAP_FILE)[1] == map_rel.encode()
    print("map    ", src_map.name, "->", dest_map)
    print("mod    ", ", ".join(mods))
    print("replay ", out)
    print("meta   ", meta_file)
    return out, meta_file


if __name__ == "__main__":
    main(sys.argv[1], "--minimal" in sys.argv,
         sys.argv[sys.argv.index("--variant") + 1] if "--variant" in sys.argv else None)
