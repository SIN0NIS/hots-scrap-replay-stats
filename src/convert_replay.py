# Makes a converted copy of a replay that loads its battleground from a local map file instead of the
# Battle.net cache, so the map can carry our camera data (tools/replay_mod: zoom steps, +-180 turning, slow yaw easing).
#   python convert_replay.py <replay.StormReplay> [--plain | --mod <dir> --tag <name>] [--keepsync] [--yaw <deg>] [--peek <deg>] [--timeline] [--out-dir <dir>] [--keep-handles] [--force] [--initdata f=v,...]
# Output sits next to the original as "<same name> (변환).StormReplay"; the original is never touched.
# --plain copies the map unchanged (checks that the redirect alone works).
# replay.sync.events is dropped unless --keepsync (the 64-loop state checksums the game compares during playback; camera data
#   is part of that state, so camera changes otherwise end the replay ~3s in as a replay desync).
# --yaw sets the camera's resting angle (core default 180; Insert/Delete only turn while held, then return here).
# --peek sets how far Insert/Delete turn (default 180 from replay_mod; tools/camera_hold.py keeps them held).
# --timeline also adds tools/timeline.py's event bar and progress-slider ticks (off by default: the tool is now just
#   about the camera). The map file name carries a short hash of the built map, so one the game has open is kept.
# --keep-handles keeps the replay's cache handles (minus the map) instead of rebuilding the mod list (brawl test).
# Brawl replays are refused (see is_brawl); --force converts anyway, for testing.
# --initdata patches fixed-width m_gameDescription fields in replay.initData (tools/initdata.py), e.g.
#   m_modFileSyncChecksum=0,m_hasExtensionMod=0 (brawl experiments).
# --out-dir writes the converted replay there instead of next to the original (replays.py's temp copies).
# --mod/--tag build a test variant from another mod folder, saved as "<name> (변환-<tag>)".
# Archives are written by mpqwrite.py (StormLib, no MPQ Editor needed).
import os, sys, re, shutil, binascii, pathlib, hashlib

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE / "vendor"))
sys.path.insert(0, str(HERE))
import mpyq        # noqa: E402
import versioned as V  # noqa: E402
import mpqwrite       # noqa: E402
# timeline / initdata (optional features) need the build-specific replay protocol; they load only when used


def game_dir():
    """The Heroes install: HOTS_DIR, else the .StormReplay association (…/Support64/HeroesSwitcher_x64.exe),
    else the uninstall entry, else the default path."""
    if os.environ.get("HOTS_DIR"):
        return pathlib.Path(os.environ["HOTS_DIR"])
    import winreg
    try:
        cmd = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"Blizzard.StormReplay\shell\open\command")
        exe = pathlib.Path(re.match(r'\s*"?([^"]+?\.exe)', cmd)[1])
        if (exe.parent.parent / "Versions").exists():
            return exe.parent.parent
    except (OSError, TypeError):
        pass
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Heroes of the Storm")
        return pathlib.Path(winreg.QueryValueEx(key, "InstallLocation")[0])
    except OSError:
        return pathlib.Path(r"C:\Program Files (x86)\Heroes of the Storm")


def optional(name):
    """Development-only modules (timeline, initdata) aren't part of the shared camera tool."""
    try:
        return __import__(name)
    except ImportError:
        raise SystemExit(f"{name}.py is not included in this copy of the tool")


GAME = game_dir()
MAP_DIR_REL = "Heroes/SinonisReplayMaps"
CACHE = pathlib.Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Blizzard Entertainment" / "Battle.net" / "Cache"
WORK = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "work"   # intermediate maps and replay parts
MOD_FILES = HERE / "replay_mod"   # files added into the map, at the same relative paths
SUFFIX = " (변환)"
BOM = b"\xef\xbb\xbf"
SUFFIX_PLAIN = " (변환-맵만)"  # --plain output, so it never overwrites the real conversion

# replay.details struct tags (protocol91756, unchanged through 2.57)
TAG_MAP_FILE, TAG_CACHE_HANDLES, TAG_MOD_PATHS = 9, 10, 14


def cache_file(handle):
    ext = handle[:4].decode("ascii")
    digest = binascii.hexlify(handle[8:]).decode()
    return CACHE / digest[:2] / digest[2:4] / f"{digest}.{ext}"


def find_map(handles):
    # the battleground map is the cache entry that carries terrain
    for h in reversed(handles):
        p = cache_file(h)
        if not p.exists() or p.stat().st_size < 100_000:
            continue
        arc = mpyq.MPQArchive(str(p), listfile=True)
        names = {n.decode() if isinstance(n, bytes) else n for n in (arc.files or [])}
        if "t3Terrain.xml" in names and "MapScript.galaxy" in names:
            return p, arc
    raise SystemExit("battleground map not found in Battle.net cache")


def is_brawl(replay):
    """Brawl maps (heroesbrawlmods, e.g. the one-lane maps) can't be swapped at all: even the untouched cache map,
    with the full mod list or the replay's own cache handles, fails with a mod-data mismatch (tested 2026-10-31)."""
    details = V.parse(mpyq.MPQArchive(str(replay)).read_file("replay.details"))
    node = V.field(details, TAG_CACHE_HANDLES)
    handles = [n[1] for n in node[1][1]] if node and node[1] else []
    _, arc = find_map(handles)
    return any("heroesbrawlmods" in m.lower() for m in map_name(arc)[1])


def map_name(arc):
    """Map name and every mod the map depends on, in its own order."""
    info = arc.read_file("DocumentInfo").decode("utf-8", "replace")
    # case-insensitive: most maps write "mods\heroesmapmods\...\x.stormmod", Hanamura "Mods\HeroesMapMods\...\X.StormMod"
    mods = [m.replace("\\", "/") for m in re.findall(r"file:(Mods[\\/][^<,]+\.stormmod)", info, re.I)]
    # Blackheart's Bay also names HeroesData here (always loaded anyway), which then gave the map its name
    mods = [m for m in mods if m.lower() != "mods/heroesdata.stormmod"]
    if not mods:
        raise SystemExit("map DocumentInfo has no battleground mod dependency")
    return pathlib.PurePosixPath(mods[0]).stem, mods  # e.g. hauntedmines, [Mods/heroesmapmods/.../hauntedmines.stormmod]


def mod_chain(handles):
    """Every battleground mod the replay loaded, in load order. The cache handles are the load order, and each
    entry's DocumentInfo names the file path of the one it depends on, so the paths come from the next entry up:
    Hanamura = overwatchdata.stormmod <- Hanamura.StormMod <- map (the map alone names only Hanamura.StormMod,
    and a mod list without overwatchdata fails with a mod-data mismatch)."""
    out = []
    for h in handles:
        p = cache_file(h)
        if not p.exists() or p.stat().st_size < 1000:   # Core / Teams10 / Heroes / HeroesData stubs
            continue
        try:
            info = mpyq.MPQArchive(str(p)).read_file("DocumentInfo").decode("utf-8", "replace")
        except Exception:
            continue
        deps = re.search(r"<Dependencies>(.*?)</Dependencies>", info, re.S)
        for m in re.findall(r"file:(Mods[\\/][^<,]+\.stormmod)", deps.group(1) if deps else "", re.I):
            m = m.replace("\\", "/")
            if m.lower() != "mods/heroesdata.stormmod" and m.lower() not in (x.lower() for x in out):
                out.append(m)
    return out


def build_map(src_map, name, plain, mod_dir=MOD_FILES, label="sinonis", replay=None):
    WORK.mkdir(parents=True, exist_ok=True)
    built = WORK / f"{name}_{'base' if plain else label}.StormMap"
    if plain:
        shutil.copyfile(src_map, built)
        return built
    put = {str(f.relative_to(mod_dir)).replace("/", "\\"): f.read_bytes()
           for f in sorted(p for p in mod_dir.rglob("*") if p.is_file())}
    if replay:
        put.update(timeline_files(src_map, replay))
    mpqwrite.rewrite(src_map, built, put=put)
    names = {n.decode() for n in (mpyq.MPQArchive(str(built), listfile=True).files or [])}
    missing = [n for n in put if n not in names]
    if missing:
        raise SystemExit(f"not in the built map: {missing}")
    # named by content: each distinct build gets its own file, so a map the game still has open is never
    # overwritten
    named = built.with_name(f"{built.stem}_{hashlib.md5(built.read_bytes()).hexdigest()[:8]}.StormMap")
    built.replace(named)
    return named


def timeline_files(src_map, replay):
    """MapScript.galaxy patched to run the timeline, and the timeline script itself."""
    timeline = optional("timeline")
    raw = mpyq.MPQArchive(str(src_map)).read_file("MapScript.galaxy")
    bom = raw.startswith(BOM)
    script = timeline.patch_mapscript(raw.decode("utf-8-sig"))
    return {"MapScript.galaxy": (BOM if bom else b"") + script.encode("utf-8"),
            "Base.StormData\\" + timeline.SCRIPT_NAME + ".galaxy": timeline.galaxy(replay).encode("utf-8")}


def with_camera(mod_dir, yaw, peek):
    # copy of the mod folder with the resting angle (--yaw) and/or the Insert/Delete turn size (--peek) set
    out = WORK / "mod_camera"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(mod_dir, out)
    cam = out / "Base.StormData" / "GameData" / "CameraData.xml"
    xml = cam.read_text(encoding="ascii")
    lines = []
    if yaw is not None:
        xml = re.sub(r'\s*<ParamInitial index="Yaw"[^>]*/>', "", xml)
        lines.append(f'<ParamInitial index="Yaw" value="{yaw:.6f}"/>')
    if peek is not None:
        xml = re.sub(r'\s*<Yaw(Left|Right) value="[^"]*"/>', "", xml)
        lines += [f'<YawLeft value="{-peek:.6f}"/>', f'<YawRight value="{peek:.6f}"/>']
    xml = xml.replace('<CCamera id="BlizzardAllStars">',
                      '<CCamera id="BlizzardAllStars">' + "".join("\n\t\t" + l for l in lines), 1)
    cam.write_text(xml, encoding="ascii")
    return out


def main(argv=None):
    """Converts one replay; argv like the command line (replay first). Returns (converted replay, map)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    replay = pathlib.Path(argv[0])
    plain = "--plain" in argv
    opt = lambda k: argv[argv.index(k) + 1] if k in argv else None
    tag = opt("--tag")
    mod_dir = pathlib.Path(opt("--mod")) if opt("--mod") else MOD_FILES
    nosync = "--keepsync" not in argv
    yaw, peek = opt("--yaw"), opt("--peek")
    if yaw or peek:
        mod_dir = with_camera(mod_dir, float(yaw) if yaw else None, float(peek) if peek else None)
    if yaw:
        tag = f"{tag}-{yaw}도" if tag else f"{yaw}도"
    suffix = SUFFIX_PLAIN if plain else (f" (변환-{tag})" if tag else SUFFIX)
    archive = mpyq.MPQArchive(str(replay))
    details = V.parse(archive.read_file("replay.details"))
    handles_node = V.field(details, TAG_CACHE_HANDLES)
    handles = [n[1] for n in handles_node[1][1]] if handles_node and handles_node[1] else []

    src_map, map_arc = find_map(handles)
    name, mod_paths = map_name(map_arc)
    if any("heroesbrawlmods" in m.lower() for m in mod_paths) and "--force" not in argv:
        raise SystemExit("brawl replay: brawl maps can't be swapped (mod-data mismatch); open the original instead")
    mod_paths = mod_chain(handles) or mod_paths
    ascii_tag = re.sub(r"[^0-9A-Za-z.-]", "", tag or "")  # the map path goes into replay.details; keep it ASCII
    built = build_map(src_map, name, plain, mod_dir, f"sinonis_{ascii_tag}" if ascii_tag else "sinonis",
                      replay if "--timeline" in argv else None)
    map_rel = f"{MAP_DIR_REL}/{built.name}"
    dest_map = GAME / "Maps" / pathlib.PurePosixPath(map_rel)
    try:
        dest_map.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built, dest_map)
    except PermissionError:
        raise SystemExit(f"no write access to {dest_map.parent} (run once as administrator, or set HOTS_DIR)")

    V.set_field(details, TAG_MAP_FILE, V.blob(map_rel.encode()))
    if "--keep-handles" in argv:
        # keep the replay's own cache handles (its exact mod files) and drop only the battleground map's one
        kept = [n for n in handles_node[1][1] if cache_file(n[1]) != src_map]
        V.set_field(details, TAG_CACHE_HANDLES, V.optional(V.array(kept)))
    else:
        V.set_field(details, TAG_CACHE_HANDLES, V.optional(V.array([])))
        V.set_field(details, TAG_MOD_PATHS, V.optional(V.array([
            V.blob(b"Mods/Heroes.StormMod"), V.blob(b"Mods/HeroesData.StormMod")] + [V.blob(m.encode()) for m in mod_paths])))

    put = {"replay.details": V.write(details)}
    if opt("--initdata"):
        changes = {k: int(v) for k, v in (kv.split("=") for kv in opt("--initdata").split(","))}
        put["replay.initData"] = optional("initdata").patched(archive.read_file("replay.initData"), **changes)
    out_dir = pathlib.Path(opt("--out-dir")) if opt("--out-dir") else replay.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (replay.stem + suffix + replay.suffix)
    mpqwrite.rewrite(replay, out, put=put, delete=["replay.sync.events"] if nosync else [])

    out_arc = mpyq.MPQArchive(str(out))
    check = V.parse(out_arc.read_file("replay.details"))
    assert (b"replay.sync.events" in out_arc.files) != nosync
    assert V.field(check, TAG_MAP_FILE)[1] == map_rel.encode()
    print("map    ", src_map.name, "->", dest_map)
    print("mod    ", ", ".join(mod_paths))
    print("replay ", out)
    return out, dest_map


if __name__ == "__main__":
    main()
