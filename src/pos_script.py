# Hero positions every 2 game loops (1/8 s), carried out of the playback by the replay keyframes.
#
# What keeps the real game (drift tests 2026-12-05, 시험\정리.md; Garden of Terror 98785, keyframe hero positions
# compared value for value with a playback without any script):
#   same    : an empty call from Blizzard's per-loop trigger, arithmetic, UnitIsAlive, int arrays, strings
#   another : ONE MORE point (UnitGetPosition, even read and dropped at once) or a point kept longer (in a variable)
#   (2026-12-02: a new periodic trigger or new event triggers also played another game)
# So nothing here makes a point. The map carries its own TriggerLibs/GameLib.galaxy (the replay build's, byte for
# byte, plus a few lines; same file in 98304 / 98348 / 98785). Blizzard's libGame_gt_HeroKillCreditProximityTracking
# runs every loop and makes the position of every LIVING hero of half the players (odd / even player numbers in
# turn): that point now passes through libSNST_gf_PosPass, which reads it and hands back the very same point.
# -> each living hero every 2 loops, exact (world * 4096, the game's own fixed value). Dead heroes: nothing.
#
# Int array, one block per player (found in a keyframe by MAGIC + p):
#   [MAGIC + p, count, (mission loop, x, y) * HOOK_BUF]  ring, a keyframe every 160 loops = ~80 entries a player
#   python pos_script.py <folder with *Sync or loops.json.gz> [--base <a playback without it:
#          통계 결과\_기준(스크립트 없는 재생)\<game>>]
# (The older "str" recorder below, a string per player every loop, made its own points: it plays another game.)
import os, re, sys, json, gzip, struct, pathlib, collections

HERE = pathlib.Path(__file__).parent
Q = 4096
CHUNK = 80                       # ticks per chunk (5 s); keeps each string short (<~1.3 KB)
RING = 10                        # finished chunks kept per player (a keyframe every 160 loops = 2 chunks)
FILE = "loops.json.gz"
HOOK_FUNC = "bool libGame_gt_HeroKillCreditProximityTracking_Func (bool testConds, bool runActions) {"
HOOK_AT = "    lv_missionTime = GameGetMissionTime();"
LIB_PATH = "Base.StormData\\TriggerLibs\\GameLib.galaxy"
CHUNK_RE = re.compile(rb"SNSTP(\d+)\|(\d+)\|(\d+)\|(-?\d+)\|((?:(?:a-?\d+,-?\d+|-?\d+,-?\d+|=|d|n);)*)(E;)?")


class NoPos(SystemExit):
    """hero positions can't be recorded for this replay: the stats are made as before ("full"), with a note"""
    def __init__(self, ko, en):
        super().__init__(en)
        self.ko, self.en = ko, en


def cache_dir():
    import os
    return pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home()) / "SinonisReplay" / "gamelib"


def installed_build(game):
    """the build of the Heroes install (its .build.info, the active row's Version a.b.c.BUILD), or None"""
    try:
        rows = [r.split("|") for r in (pathlib.Path(game) / ".build.info").read_text("utf-8").splitlines() if r.strip()]
        head = [h.split("!")[0] for h in rows[0]]
        for r in rows[1:]:
            d = dict(zip(head, r))
            if d.get("Active", "1") == "1" and d.get("Version"):
                return int(d["Version"].rsplit(".", 1)[-1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def extract_installed(build):
    """GameLib.galaxy out of the user's own Heroes install (CASC, vendor/CascExtractor.exe with CascLib) -> bytes.
    Only the replay's own build: the install must be on it (a replay plays only on its build anyway)."""
    import subprocess, tempfile, shutil
    try:
        import convert_replay
        game = convert_replay.game_dir()
    except Exception:
        game = None
    if not game or not pathlib.Path(game).exists():
        raise NoPos("게임 설치 폴더를 못 찾음", "the game install was not found")
    have = installed_build(game)
    if have != build:
        raise NoPos(f"설치된 게임 빌드({have})와 리플 빌드({build})가 다름", f"installed game build {have} is not the replay's {build}")
    exe = HERE / "vendor" / "CascExtractor.exe"
    if not exe.exists():
        raise NoPos("게임 파일 읽는 도구가 없음", "the game-file reader is missing")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="sinonis_gamelib_"))
    try:
        r = subprocess.run([str(exe), str(game), "*heroesdata.stormmod*gamelib.galaxy", str(tmp)], capture_output=True,
                           timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        got = [f for f in tmp.rglob("*") if f.is_file() and f.name.lower() == "gamelib.galaxy"]
        if len(got) != 1 or got[0].stat().st_size < 100000:
            raise NoPos("게임 파일에서 스크립트를 못 꺼냄", f"could not read the script from the game files (exit {r.returncode})")
        return got[0].read_bytes()
    except (OSError, subprocess.SubprocessError) as e:
        raise NoPos("게임 파일에서 스크립트를 못 꺼냄", f"could not read the script from the game files ({e})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def gamelib_source(build):
    """the replay build's own TriggerLibs/GameLib.galaxy (bytes). Same file in 98304, 98348, 98785.
    Looked up in hots_xml/<version>/, tools/_gamelib/<build>/ (dev PC), the cache %LOCALAPPDATA%/SinonisReplay/gamelib,
    then read out of the user's own install (extract_installed) and cached. Never shipped: Blizzard's file."""
    build = int(str(build).rsplit(".", 1)[-1])
    rel = pathlib.Path("mods/heroesdata.stormmod/base.stormdata/triggerlibs/gamelib.galaxy")
    cands = [d / rel for d in (HERE.parents[2] / "hots_xml").glob(f"*.{build}")]
    cands += [HERE / "_gamelib" / str(build) / "gamelib.galaxy", cache_dir() / str(build) / "gamelib.galaxy"]
    for f in cands:
        if f.exists():
            return f.read_bytes()
    raw = extract_installed(build)
    try:
        out = cache_dir() / str(build) / "gamelib.galaxy"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
    except OSError:
        pass
    return raw


def ready(build):
    """None when this replay's copy can record positions ("fullpos"), else a NoPos saying why"""
    try:
        patch_gamelib(gamelib_source(build), 0, "pass")
        return None
    except NoPos as e:
        return e
    except SystemExit as e:       # patch_gamelib: Blizzard changed the per-loop trigger in this patch
        return NoPos("이 패치에서 블리자드 스크립트 모양이 바뀜", f"Blizzard's script changed in this patch ({e})")
    except Exception as e:
        return NoPos("알 수 없는 오류", f"unexpected error ({type(e).__name__}: {e})")


# drift tests (run_test.py): what part of the recorder makes the playback leave the real game
TESTS = {
    "01-대조": None,          # no script at all ("full"): two playbacks must give the same keyframes
    "02-빈호출": "empty",     # the hook calls an empty function
    "03-읽기만": "read",      # reads the ten positions into locals, keeps nothing
    "04-정수배열": "int",     # keeps them in a global int array (no strings)
    # round 2 (01 same, 02 same, 03 = 04 left the game at 1:00): which part of reading does it
    "05-계산만": "calc",      # the same loop and arithmetic, no unit function at all
    "06-생존확인": "alive",   # + the hero unit and UnitIsAlive, no position
    "07-위치만": "pos",       # + UnitGetPosition (a new point), never read (no PointGetX/Y)
    "08-훅재사용": "hook",    # no position of our own: Blizzard's trigger already gets each living hero's position
                              # (half the players a loop, so every 2 loops); its point is kept and read
    # round 3 (05 calc same, 06 alive same, 07 a new point never read: left, 08 Blizzard's point kept in a local: left)
    # -> a point living longer, or one more point, changes the game. These keep every point's life as it was:
    "09-통과함수": "pass",    # Blizzard's own point goes through our function and on to UnitGroupSearch as before
    "10-즉시읽기": "inline",  # every loop, all ten: PointGetX(UnitGetPosition(u)) in one expression, no variable
}
HOOK_LINE = "            auto6101B342_g = UnitGroupSearch(null, lv_player, UnitGetPosition(libGame_gv_players[lv_player].lv_heroUnit), "
HOOK_BUF = 160              # "hook": (loop, x, y) entries per player
MAGIC = 1397640016          # "PSNS": first int of each player's block in the int array (to find it in a keyframe)
BUF = 320                   # ticks kept per player in the int array (2 keyframes)


def hook_keep(nl):
    g = f"""// ---- SinonisPos drift test "hook" (tools/pos_script.py): keeps the point Blizzard's trigger made ----
int[11][{2 + 3 * HOOK_BUF}] libSNST_gv_posBuf;

int libSNST_gf_PosQ (fixed lp_v) {{
    int lv_i;

    lv_i = FixedToInt(lp_v);
    return lv_i * 4096 + FixedToInt((lp_v - IntToFixed(lv_i)) * 4096.0);
}}

void libSNST_gf_PosKeep (int lp_p, point lp_pt, fixed lp_time) {{
    int lv_i;

    if ((lp_p < 1) || (lp_p > 10)) {{
        return;
    }}
    lv_i = 2 + 3 * ModI(libSNST_gv_posBuf[lp_p][1], {HOOK_BUF});
    libSNST_gv_posBuf[lp_p][0] = {MAGIC} + lp_p;
    libSNST_gv_posBuf[lp_p][1] += 1;
    libSNST_gv_posBuf[lp_p][lv_i] = FixedToInt(lp_time * 16.0);
    libSNST_gv_posBuf[lp_p][lv_i + 1] = libSNST_gf_PosQ(PointGetX(lp_pt));
    libSNST_gv_posBuf[lp_p][lv_i + 2] = libSNST_gf_PosQ(PointGetY(lp_pt));
}}

"""
    return g.replace(chr(10), nl)


def hook_pass(nl):
    g = hook_keep(nl).replace('"hook"', '"pass"')
    g = g.replace("void libSNST_gf_PosKeep (int lp_p, point lp_pt, fixed lp_time) {",
                  "point libSNST_gf_PosPass (int lp_p, point lp_pt, fixed lp_time) {")
    g = g.replace("        return;" + nl, "        return lp_pt;" + nl)
    k = g.rindex("}")
    return g[:k] + "    return lp_pt;" + nl + g[k:]


QMAGIC = 1397641297          # first int of each player's quest block ("QSNS"-ish; not MAGIC + 1..10)
QBUF = 24                    # (loop, count x SLOTS) entries kept per player: one a second, a keyframe every 10 s
QSLOTS = 4
QVIT = ("c_unitPropLife", "c_unitPropLifeMax", "c_unitPropShields", "c_unitPropEnergy")   # + vitals, read the same way
QUEST_READ = False      # quest token counts need the behavior name — any string in our script makes the game drift
                        # (2026-12-10 리플 변환 규칙.md): off; SINONIS_QTEST=quest turns it on for experiments only
QCC = ("Stun", "DebuffRoot", "DebuffSilence", "Slow", "DebuffBlind",   # c_behaviorCategory*: 1/8 s ticks, summed
       "Taunt", "Fear", "Sleeping", "DebuffStasis", "TimeStop", "DebuffVulnerable",           # (all used by GameLib itself)
       "BuffUnstoppable", "Invulnerable", "Protected", "Mount", "PersistentCloak", "TemporaryCloak")
QCC_KEYS = ("st", "ro", "si", "sl", "bl", "ta", "fe", "zz", "sx", "ts", "vu", "un", "iv", "pr", "mo", "pc", "tc")   # .hsd vit keys
QEXTRA = len(QVIT) + 1 + len(QCC)        # vitals, move speed x100, the CC tick sums


def hook_quest(nl, slots):
    """quest stacks ("passq", 2026-12-10): inside the same pass-through call, once a second per living hero, the
    count of the token behavior of each quest talent the player picks in this game (quest_table.slots) —
    UnitBehaviorCount only reads an int, makes no point (퀘스트 스택 조사.md). Block per player:
    [QMAGIC + p, count, (mission loop, n0, n1, n2, n3, life, life max, shields, energy) * QBUF]
    Every hero gets the vitals (UnitGetPropertyFixed reads a number too); the quest columns stay 0 without quests."""
    w = 1 + QSLOTS + QEXTRA
    test = os.environ.get("SINONIS_QTEST", "")          # drift bisect: "empty" (no reads) | "vit" (no quest reads)
    if test in ("empty", "vit", "cc") or (not QUEST_READ and test not in ("quest", "str", "gstr", "ginit", "ifs", "strold", "strold2")):
        slots = {}
    vit = "" if test == "empty" else "".join(f"    libSNST_gv_qBuf[lp_p][lv_i + {1 + QSLOTS + k}] = FixedToInt(UnitGetPropertyFixed(lp_u, {c}, c_unitPropCurrent));" + chr(10)
                  for k, c in enumerate(QVIT))
    cc = test in ("", "cc", "quest", "str", "gstr", "ginit", "ifs", "strold", "strold2")
    gin = "".join(f'string libSNST_gv_qN{int(p)}_{k} = "{b}";' + chr(10) for p in sorted(slots) for k, (_, b) in enumerate(slots[p][:QSLOTS])) if test == "ginit" else ""
    if cc:
        o = 1 + QSLOTS + len(QVIT)
        vit += (f"    libSNST_gv_qBuf[lp_p][lv_i + {o}] = FixedToInt(UnitGetPropertyFixed(lp_u, c_unitPropMovementSpeedCurrent, c_unitPropCurrent) * 100.0);" + chr(10)
                + "".join(f"    libSNST_gv_qBuf[lp_p][lv_i + {o + 1 + k}] = libSNST_gv_qCC[lp_p][{k}];" + chr(10) for k in range(len(QCC))))
    acc = ("void libSNST_gf_QCC (int lp_p, unit lp_u) {" + chr(10) + "    if (lp_u == null) {" + chr(10) + "        return;" + chr(10) + "    }" + chr(10)
           + "".join(f"    if (UnitHasBehaviorWithCategoryFlag(lp_u, c_behaviorCategory{c}) == true) {{" + chr(10)
                     + f"        libSNST_gv_qCC[lp_p][{k}] += 1;" + chr(10) + "    }" + chr(10) for k, c in enumerate(QCC))
           + "}" + chr(10) + chr(10)) if cc else ""
    rows = []
    for p in sorted(slots):
        if test == "ifs":        # bisect: the per-player blocks, no string at all
            reads = "".join(f'        libSNST_gv_qBuf[lp_p][lv_i + {k + 1}] = {k + 7};' + chr(10) for k, _ in enumerate(slots[p][:QSLOTS]))
        elif test == "strold":     # bisect: a string GameLib already has, no read
            reads = '        lv_s = "TalentBribeTokenCounter";' + chr(10)
        elif test == "strold2":    # bisect: a string GameLib already has, read with it
            reads = '        libSNST_gv_qBuf[lp_p][lv_i + 1] = UnitBehaviorCount(lp_u, "TalentBribeTokenCounter");' + chr(10)
        elif test == "str":        # bisect: the string alone, no read
            reads = "".join(f'        lv_s = "{b}";' + chr(10) for _, b in slots[p][:QSLOTS])
        elif test == "gstr":     # the name made once into a global, then read through it
            reads = "".join(f'        if (libSNST_gv_qName[lp_p][{k}] == "") {{' + chr(10)
                            + f'            libSNST_gv_qName[lp_p][{k}] = "{b}";' + chr(10) + "        }" + chr(10)
                            + f'        libSNST_gv_qBuf[lp_p][lv_i + {k + 1}] = UnitBehaviorCount(lp_u, libSNST_gv_qName[lp_p][{k}]);' + chr(10)
                            for k, (_, b) in enumerate(slots[p][:QSLOTS]))
        elif test == "ginit":    # the names as global initial values (made once, when the script loads)
            reads = "".join(f'        libSNST_gv_qBuf[lp_p][lv_i + {k + 1}] = UnitBehaviorCount(lp_u, libSNST_gv_qN{int(p)}_{k});' + chr(10)
                            for k, _ in enumerate(slots[p][:QSLOTS]))
        else:
            reads = "".join(f'        libSNST_gv_qBuf[lp_p][lv_i + {k + 1}] = UnitBehaviorCount(lp_u, "{b}");' + chr(10)
                            for k, (_, b) in enumerate(slots[p][:QSLOTS]))
        rows.append(f"    if (lp_p == {int(p)}) {{" + chr(10) + reads + "    }" + chr(10))
    g = f"""// ---- SinonisQuest: quest stacks once a second (tools/pos_script.py "passq"). Read only ----
int[11][{2 + w * QBUF}] libSNST_gv_qBuf;
{"string[11][" + str(QSLOTS) + "] libSNST_gv_qName;" + chr(10) if test == "gstr" else ""}{gin}{"int[11][" + str(len(QCC)) + "] libSNST_gv_qCC;" + chr(10) + chr(10) + acc if cc else ""}
void libSNST_gf_QRec (int lp_p, unit lp_u, fixed lp_time) {{
    int lv_i;
{"    string lv_s;" + chr(10) if test in ("str", "strold") else ""}
    lv_i = 2 + {w} * ModI(libSNST_gv_qBuf[lp_p][1], {QBUF});
    libSNST_gv_qBuf[lp_p][0] = {QMAGIC} + lp_p;
    libSNST_gv_qBuf[lp_p][1] += 1;
    libSNST_gv_qBuf[lp_p][lv_i] = FixedToInt(lp_time * 16.0);
{vit}{"".join(rows)}}}

"""
    if any(ord(c) > 127 for c in g):
        raise SystemExit("non-ASCII in generated Galaxy")
    return g.replace(chr(10), nl)


def recorder_test(replay_id, nl, mode):
    if mode == "empty":
        g = "void libSNST_gf_PosRec () {" + chr(10) + "}" + chr(10) + chr(10)
    else:
        # "read" has no array (a big global array was among the 2026-12-02 failures): only "int" keeps anything
        arr = f"int[11][{2 + 2 * BUF}] libSNST_gv_posBuf;" + chr(10) if mode in ("int", "inline") else ""
        store = (f"""        libSNST_gv_posBuf[lv_p][0] = {MAGIC} + lv_p;
        libSNST_gv_posBuf[lv_p][1] = libSNST_gv_posTick;
        libSNST_gv_posBuf[lv_p][lv_i] = lv_x;
        libSNST_gv_posBuf[lv_p][lv_i + 1] = lv_y;
""" if mode in ("int", "inline") else "")
        body = {
            "calc": """        lv_x = libSNST_gf_PosQ(IntToFixed(lv_p) * 7.3125 + IntToFixed(lv_i) * 0.0625);
        lv_y = libSNST_gf_PosQ(IntToFixed(lv_p) * 3.1875 + IntToFixed(lv_i) * 0.125);
""",
            "alive": """        lv_x = -1;
        lv_u = libGame_gv_players[lv_p].lv_heroUnit;
        if (lv_u != null) {
            if (UnitIsAlive(lv_u) == true) {
                lv_x = 1;
            }
        }
""",
            "inline": """        lv_x = -1;
        lv_y = -1;
        lv_u = libGame_gv_players[lv_p].lv_heroUnit;
        if (lv_u != null) {
            if (UnitIsAlive(lv_u) == true) {
                lv_x = libSNST_gf_PosQ(PointGetX(UnitGetPosition(lv_u)));
                lv_y = libSNST_gf_PosQ(PointGetY(UnitGetPosition(lv_u)));
            }
        }
""",
            "pos": """        lv_x = -1;
        lv_u = libGame_gv_players[lv_p].lv_heroUnit;
        if (lv_u != null) {
            if (UnitIsAlive(lv_u) == true) {
                lv_pt = UnitGetPosition(lv_u);
                lv_x = 1;
            }
        }
""",
        }.get(mode, """        lv_x = -1;
        lv_y = -1;
        lv_u = libGame_gv_players[lv_p].lv_heroUnit;
        if (lv_u != null) {
            if (UnitIsAlive(lv_u) == true) {
                lv_pt = UnitGetPosition(lv_u);
                lv_x = libSNST_gf_PosQ(PointGetX(lv_pt));
                lv_y = libSNST_gf_PosQ(PointGetY(lv_pt));
            }
        }
""")
        g = f"""// ---- SinonisPos drift test "{mode}" (tools/pos_script.py) ----
{arr}int libSNST_gv_posTick = 0;

int libSNST_gf_PosQ (fixed lp_v) {{
    int lv_i;

    lv_i = FixedToInt(lp_v);
    return lv_i * 4096 + FixedToInt((lp_v - IntToFixed(lv_i)) * 4096.0);
}}

void libSNST_gf_PosRec () {{
    int lv_p;
    int lv_x;
    int lv_y;
    int lv_i;
    unit lv_u;
    point lv_pt;

    lv_i = 2 + 2 * ModI(libSNST_gv_posTick, {BUF});
    lv_p = 1;
    while (lv_p <= 10) {{
{body}{store}        lv_p += 1;
    }}
    libSNST_gv_posTick += 1;
}}

"""
    if any(ord(c) > 127 for c in g):
        raise SystemExit("non-ASCII in generated Galaxy")
    return g.replace(chr(10), nl)


def recorder(replay_id, nl):
    g = f"""// ---- SinonisPos: hero positions every game loop (tools/pos_script.py). Read only; no trigger of its own ----
const int libSNST_gv_posId = {replay_id};
const int libSNST_gv_posChunk = {CHUNK};
const int libSNST_gv_posRing = {RING};
int libSNST_gv_posTick = 0;
string[11] libSNST_gv_posCur;
int[11] libSNST_gv_posX;
int[11] libSNST_gv_posY;
bool[11] libSNST_gv_posHave;
string[11][{RING}] libSNST_gv_posDone;
int[11] libSNST_gv_posDoneN;

int libSNST_gf_PosQ (fixed lp_v) {{
    int lv_i;

    lv_i = FixedToInt(lp_v);
    return lv_i * 4096 + FixedToInt((lp_v - IntToFixed(lv_i)) * 4096.0);
}}

void libSNST_gf_PosRec () {{
    int lv_p;
    int lv_x;
    int lv_y;
    int lv_mloop;
    unit lv_u;
    point lv_pt;
    string lv_t;

    lv_mloop = FixedToInt(GameGetMissionTime() * 16.0);
    lv_p = 1;
    while (lv_p <= 10) {{
        if (ModI(libSNST_gv_posTick, libSNST_gv_posChunk) == 0) {{
            if (libSNST_gv_posTick > 0) {{
                libSNST_gv_posDone[lv_p][ModI(libSNST_gv_posDoneN[lv_p], libSNST_gv_posRing)] = libSNST_gv_posCur[lv_p] + "E;";
                libSNST_gv_posDoneN[lv_p] += 1;
            }}
            libSNST_gv_posCur[lv_p] = "SNSTP" + IntToString(libSNST_gv_posId) + "|" + IntToString(lv_p) + "|" + IntToString(libSNST_gv_posTick) + "|" + IntToString(lv_mloop) + "|";
            libSNST_gv_posHave[lv_p] = false;
        }}
        lv_u = libGame_gv_players[lv_p].lv_heroUnit;
        lv_t = "n;";
        if (lv_u != null) {{
            lv_t = "d;";
            if (UnitIsAlive(lv_u) == true) {{
                lv_pt = UnitGetPosition(lv_u);
                lv_x = libSNST_gf_PosQ(PointGetX(lv_pt));
                lv_y = libSNST_gf_PosQ(PointGetY(lv_pt));
                if (libSNST_gv_posHave[lv_p] == false) {{
                    lv_t = "a" + IntToString(lv_x) + "," + IntToString(lv_y) + ";";
                }}
                else {{
                    if ((lv_x == libSNST_gv_posX[lv_p]) && (lv_y == libSNST_gv_posY[lv_p])) {{
                        lv_t = "=;";
                    }}
                    else {{
                        lv_t = IntToString(lv_x - libSNST_gv_posX[lv_p]) + "," + IntToString(lv_y - libSNST_gv_posY[lv_p]) + ";";
                    }}
                }}
                libSNST_gv_posX[lv_p] = lv_x;
                libSNST_gv_posY[lv_p] = lv_y;
                libSNST_gv_posHave[lv_p] = true;
            }}
            else {{
                libSNST_gv_posHave[lv_p] = false;
            }}
        }}
        else {{
            libSNST_gv_posHave[lv_p] = false;
        }}
        libSNST_gv_posCur[lv_p] = libSNST_gv_posCur[lv_p] + lv_t;
        lv_p += 1;
    }}
    libSNST_gv_posTick += 1;
}}

"""
    bad = sorted({c for c in g if ord(c) > 127})
    if bad:
        raise SystemExit(f"non-ASCII in generated Galaxy: {bad}")
    return g.replace("\n", nl)


def patch_gamelib(raw, replay_id, mode="str", slots=None):
    """GameLib.galaxy bytes -> the same file with the recorder before Blizzard's per-loop trigger and one call in it"""
    bom = raw.startswith(b"\xef\xbb\xbf")
    src = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in src else "\n"
    if src.count(HOOK_FUNC) != 1:
        raise SystemExit("GameLib: per-loop trigger not found once")
    i = src.index(HOOK_FUNC)
    j = src.index(HOOK_AT, i)
    if src.find("bool ", i + len(HOOK_FUNC), j) != -1 or "TriggerAddEventTimePeriodic(libGame_gt_HeroKillCreditProximityTracking, 0.0625, c_timeGame);" not in src:
        raise SystemExit("GameLib: the per-loop trigger changed shape")
    if mode in ("pass", "passq"):  # Blizzard's point, created and dropped exactly as before, read on its way
        if src.count(HOOK_LINE) != 1:
            raise SystemExit("GameLib: the position line of the per-loop trigger changed")
        k = src.index(HOOK_LINE)
        new_line = ("            auto6101B342_g = UnitGroupSearch(null, lv_player, libSNST_gf_PosPass(lv_player, "
                    "UnitGetPosition(libGame_gv_players[lv_player].lv_heroUnit), lv_missionTime), ")
        hp = hook_pass(nl)
        if mode == "passq":   # + the quest counts, every 8th pass of a player (2 loops each = 1 s)
            tail = "    return lp_pt;" + nl + "}"
            assert hp.count(tail) == 1
            qq = hook_quest(nl, slots)
            hp = (qq + hp.replace(tail, ("    libSNST_gf_QCC(lp_p, libGame_gv_players[lp_p].lv_heroUnit);" + nl if "libSNST_gf_QCC" in qq else "")
                  + "    if (ModI(libSNST_gv_posBuf[lp_p][1], 8) == 1) {" + nl
                  + "        libSNST_gf_QRec(lp_p, libGame_gv_players[lp_p].lv_heroUnit, lp_time);" + nl + "    }" + nl + tail))
        out = src[:i] + hp + src[i:k] + new_line + src[k + len(HOOK_LINE):]
        return (bytes([0xEF, 0xBB, 0xBF]) if bom else b"") + out.encode("utf-8")
    if mode == "hook":      # no call of ours each loop: Blizzard's own UnitGetPosition, its point kept in a local
        if src.count(HOOK_LINE) != 1:
            raise SystemExit("GameLib: the position line of the per-loop trigger changed")
        k = src.index(HOOK_LINE)
        decl = src.index("    int lv_owner;" + nl, i) + len("    int lv_owner;" + nl)
        if not i < decl < j < k:
            raise SystemExit("GameLib: the per-loop trigger changed shape")
        new_line = ("            libSNST_lv_pt = UnitGetPosition(libGame_gv_players[lv_player].lv_heroUnit);" + nl
                    + "            libSNST_gf_PosKeep(lv_player, libSNST_lv_pt, lv_missionTime);" + nl
                    + "            auto6101B342_g = UnitGroupSearch(null, lv_player, libSNST_lv_pt, ")
        out = (src[:i] + hook_keep(nl) + src[i:decl] + "    point libSNST_lv_pt;" + nl + src[decl:k] + new_line
               + src[k + len(HOOK_LINE):])
        return (bytes([0xEF, 0xBB, 0xBF]) if bom else b"") + out.encode("utf-8")
    rec = recorder(replay_id, nl) if mode == "str" else recorder_test(replay_id, nl, mode)
    out = src[:i] + rec + src[i:j] + "    libSNST_gf_PosRec();" + nl + src[j:]
    return (b"\xef\xbb\xbf" if bom else b"") + out.encode("utf-8")


# ---- reading back ----------------------------------------------------------------------------------
def blocks(b):
    """one keyframe -> {p: {mission loop: (x, y)}}"""
    out = {}
    n = 2 + 3 * HOOK_BUF
    for p in range(1, 11):
        i = b.find(struct.pack("<i", MAGIC + p))
        if i >= 0 and len(b) >= i + 4 * n:
            v = struct.unpack_from(f"<{n}i", b, i)
            got = {v[k]: (v[k + 1], v[k + 2]) for k in range(2, n, 3) if v[k + 1] > 0 and v[k] > 0}
            if got:
                out[p] = got
    return out


def qblocks(b):
    """one keyframe -> {p: {mission loop: [n0, n1, n2, n3, life, life max, shields, energy]}} ("passq")"""
    out = {}
    w = 1 + QSLOTS + QEXTRA
    n = 2 + w * QBUF
    for p in range(1, 11):
        key, i = struct.pack("<i", QMAGIC + p), -1
        while (i := b.find(key, i + 1)) >= 0 and len(b) >= i + 4 * n:   # the first match can be something else
            v = struct.unpack_from(f"<{n}i", b, i)
            loops = [v[k] for k in range(2, n, w)]
            vals = [x for k in range(2, n, w) if v[k] for x in v[k + 1:k + w]]
            nz = sorted(l for l in loops if l)
            steady = len(nz) >= 2 and sum(not 8 <= y - x <= 40 for x, y in zip(nz, nz[1:])) <= 1   # a row a second (16 loops), one death gap
            if not (0 < v[1] < 10 ** 6 and steady and all(0 <= l < 80000 for l in loops) and all(-10 < x < 10 ** 6 for x in vals)):
                continue
            got = {v[k]: list(v[k + 1:k + w]) for k in range(2, n, w) if v[k] > 0}
            if got:
                out[p] = got
            break
    return out


def add(store, b):
    """store: {"<p>": {"<loop>": [x, y]}, "q": {"<p>": {"<loop>": [n0..n3]}}} — every keyframe's ring, merged"""
    try:
        for p, got in blocks(b).items():
            d = store.setdefault(str(p), {})
            for lp, xy in got.items():
                d[str(lp)] = list(xy)
        for p, got in qblocks(b).items():
            d = store.setdefault("q", {}).setdefault(str(p), {})
            for lp, ns in got.items():
                d[str(lp)] = ns
    except Exception:
        pass
    return store


def save(store, folder):
    tmp = pathlib.Path(folder) / (FILE + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(store, separators=(",", ":")).encode("ascii"), 9, mtime=0))
    tmp.replace(pathlib.Path(folder) / FILE)


def load(folder):
    f = pathlib.Path(folder) / FILE
    try:
        d = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
    except (OSError, ValueError):
        return {}
    return d if all(isinstance(v, dict) for v in d.values()) else {}      # not the older string recorder's file


def decode(store):
    """-> {p: [(loop, x, y), ...] sorted}"""
    return {int(p): sorted((int(lp), xy[0], xy[1]) for lp, xy in d.items()) for p, d in store.items() if d and p.isdigit()}


def quest_track(store):
    """-> {p: [[loop, n0, n1, n2, n3, life, life max, shields, energy], ...]} sorted (once a second), or {}"""
    return {int(p): sorted([int(lp)] + ns for lp, ns in d.items()) for p, d in (store.get("q") or {}).items() if d}


def track(store):
    """the .hsd block, lossless (the game's own values, world * 4096):
      {"q": 4096, "src": "hook", "step": 2, "enc": "seg-dd",
       "p": {"1": [[loop0, x0, y0, ddx, ddy, ddx, ddy, ...], [next segment ...]], ...}}
    one segment per stretch the hero is alive (a new one after each death); inside a segment one point every
    "step" loops; each point after the first: velocity += (ddx, ddy), position += velocity (velocity starts at 0).
    loops are the game's mission loops (16 = 1 s). live_points() decodes it."""
    dec = decode(store)
    if not dec:
        return None
    out = {"q": Q, "src": "hook", "step": 2, "enc": "seg-dd", "p": {}}
    for p, pts in dec.items():
        segs, prev, vx, vy = [], None, 0, 0
        for lp, x, y in pts:
            if prev is None or lp - prev[0] != 2:
                segs.append([lp, x, y])
                vx = vy = 0
            else:
                dx, dy = x - prev[1], y - prev[2]
                segs[-1] += [dx - vx, dy - vy]
                vx, vy = dx, dy
            prev = (lp, x, y)
        out["p"][str(p)] = segs
    return out


def live_points(live):
    """the .hsd "live" block -> {p: [(loop, x, y), ...]} (exact, world * q)"""
    out = {}
    for p, segs in live["p"].items():
        pts = []
        for seg in segs:
            lp, x, y = seg[:3]
            vx = vy = 0
            pts.append((lp, x, y))
            for i in range(3, len(seg), 2):
                vx += seg[i]
                vy += seg[i + 1]
                x += vx
                y += vy
                lp += live["step"]
                pts.append((lp, x, y))
        out[int(p)] = pts
    return out


def check(store, frames):
    """against the keyframe units of the same playback (kf_pos frames): a keyframe at loop L, the entry at L - off
    (a player recorded at the other parity has none there: L - off +- 1 within 0.6 tiles). off: the most exact hits.
    -> off, {p: [exact, near, compared]}, [misses]"""
    import kf_pos
    dec = {p: {lp: (x, y) for lp, x, y in pts} for p, pts in decode(store).items()}
    ht = kf_pos.hero_types(frames)
    ref = {(lp, p): (x, y) for lp, us in frames.items() for p, uid, t, x, y, z in us if 1 <= p <= 10 and t == ht.get(p)}
    off = max(range(-4, 5), key=lambda o: sum(1 for (lp, p), xy in ref.items() if dec.get(p, {}).get(lp - o) == xy))
    score, miss = collections.defaultdict(lambda: [0, 0, 0]), []
    for (lp, p), xy in sorted(ref.items()):
        d = dec.get(p, {})
        if lp - off not in d and lp - off - 1 not in d and lp - off + 1 not in d:
            continue                                     # no entry near: dead then (or before the hero exists)
        score[p][2] += 1
        if d.get(lp - off) == xy:
            score[p][0] += 1
            continue
        near = [d[k] for k in (lp - off - 1, lp - off + 1) if k in d]
        if near and min(max(abs(a - xy[0]), abs(b - xy[1])) for a, b in near) <= 0.6 * Q:
            score[p][1] += 1
        else:
            miss.append((lp, p, [(round(a / Q, 2), round(b / Q, 2)) for a, b in near] or d.get(lp - off), (round(xy[0] / Q, 2), round(xy[1] / Q, 2))))
    return off, dict(score), miss


def same_game(frames, base):
    """two playbacks of one replay (kf_pos frames): hero positions at the loops both have, value for value.
    -> (equal, compared, first loop that differs or None). A copy that plays another game differs within minutes."""
    import kf_pos
    ha, hb = kf_pos.hero_types(frames), kf_pos.hero_types(base)
    eq = n = 0
    first = None
    for lp in sorted(set(frames) & set(base)):
        for p in range(1, 11):
            a = [u[3:5] for u in frames[lp] if u[0] == p and u[2] == ha.get(p)]
            b = [u[3:5] for u in base[lp] if u[0] == p and u[2] == hb.get(p)]
            if a or b:
                n += 1
                if a and b and a[0] == b[0]:
                    eq += 1
                elif first is None:
                    first = lp
    return eq, n, first


if __name__ == "__main__":
    import kf_pos
    folder = pathlib.Path(sys.argv[1])
    store = load(folder)
    frames = kf_pos.load(folder)
    for f in sorted(folder.glob("*Sync")):
        b = f.read_bytes()
        add(store, b)
        kf_pos.add(frames, f.name[:10], b)
    dec = decode(store)
    if not dec:
        raise SystemExit("no position blocks: the recorder did not run")
    for p, pts in dec.items():
        gaps = collections.Counter(b[0] - a[0] for a, b in zip(pts, pts[1:]))
        print(f"p{p}: {len(pts)} positions, loops {pts[0][0]}-{pts[-1][0]}, steps {dict(gaps.most_common(4))}")
    if frames:
        off, score, miss = check(store, frames)
        print("keyframe check: entry loop = keyframe loop -", off,
              {p: f"exact {a} near {b} / {c}" for p, (a, b, c) in sorted(score.items())})
        for m in miss[:15]:
            print("  differs", m)
        if "--base" in sys.argv:
            base = kf_pos.load(sys.argv[sys.argv.index("--base") + 1])
            eq, n, first = same_game(frames, base)
            print(f"same game as --base: {eq}/{n} hero positions equal" + (f", first difference at loop {first} ({first / 16 / 60:.1f} min)" if first is not None else ""))
