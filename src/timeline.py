# Builds the Galaxy script that draws a replay's timeline as a wide bar at the bottom of the screen (two team
# rows of icons, a minute axis, talent-tier lines), and patches a map's MapScript.galaxy to run it.
# convert_replay.py adds both files to the converted map.
#   python timeline.py <replay.StormReplay>      (prints the marks and the generated script)
# Like the hots_scrap replay site, every mark sits on the row of the team that did it: kills on the killer's
# team (drawn as the dead hero's portrait framed in the dead hero's team colour), structures on the destroying
# team, camps/objectives on the capturing team.
# Map triggers get no viewer input in a replay, so seeking stays with the game's own progress slider in its box:
# moved out over this bar (DialogControlSetPositionRelative) it drew fine but took no clicks, even with its track
# visible, presumably because it then lies outside its ReplayPanel parent.
# The 'now' line counts game time itself (4 loops per 0.25 s tick); GameGetMissionTime did not match the replay clock.
# Generated Galaxy must stay ASCII: a Korean string literal broke the whole map script (every hidden UI frame
# showed up), and Blizzard's own scripts never put non-ASCII in literals.
import re, sys, json, pathlib

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE / "vendor"))
import mpyq                       # noqa: E402
import protocol91756 as protocol  # noqa: E402

SCRIPT_NAME = "SinonisTimeline"   # Base.StormData\SinonisTimeline.galaxy, included by MapScript.galaxy
REPLAY_PANEL = "UIContainer/FullscreenUpperContainer/ObserverPanelMovingContainer/ReplayPanel"

# bar geometry in UI units, anchored bottom-right so it clears the 420-wide replay box at the bottom-left
WIDTH, HEIGHT, BOTTOM, RIGHT = 1500, 78, 6, 8
LABEL_W = 24                      # team number column
PLOT_W = WIDTH - LABEL_W - 8
ROW_Y = (17, 61)                  # icon centre per team row; the minute axis sits between them
AXIS_Y = 39
TIERS = (4, 7, 10, 13, 16, 20)
KILL_GAP, STAGGER = 14, 5         # kills closer than KILL_GAP px alternate STAGGER px up/down

# icon id -> texture, size; kills (id 0) use the victim's portrait instead when one is known
ICONS = {
    0: ("storm_ui_icon_gamerecap_herokilled.dds", 18),
    1: ("storm_ui_icon_gamerecap_towndestroyed.dds", 18),
    2: ("storm_ui_icon_gamerecap_towndestroyed.dds", 24),   # core
    3: ("storm_ui_icon_gamerecap_merccamp.dds", 16),
    4: ("hud_bg_mechanicicon_golem.dds", 20),
    5: ("storm_ui_icon_gamerecap_catapult.dds", 20),         # any other map objective
}
BIG_STRUCTURES = ("TownTownHall", "TownCannonTower", "KingsCore")
OBJECTIVE_SKIP = {"RegenGlobePickedUp", "TownStructureInit", "TownStructureDeath", "GameStart", "GolemLanes",
                  "PlayerDeath", "PlayerInit", "PlayerSpawned", "GatesOpen", "LevelUp", "TalentChosen",
                  "PeriodicXPBreakdown", "JungleCampCapture", "JungleCampInit", "EndOfGameXPBreakdown",
                  "EndOfGameTimeSpentDead", "EndOfGameTalentChoices", "EndOfGameUpVotesCollected",
                  "LootSprayUsed", "LootVoiceLineUsed", "LootWheelUsed"}

# hero select portraits: storm_ui_ingame_heroselect_btn_<name>.dds, <name> = unit name without "Hero", lowercased,
# except these (internal names differ); KNOWN lists the portraits that exist (CASC listfile)
PORTRAITS = json.loads((HERE / "hero_portraits.json").read_text(encoding="utf-8"))


def portrait(unit):
    name = PORTRAITS["overrides"].get(unit, unit[4:].lower())
    return f"storm_ui_ingame_heroselect_btn_{name}.dds" if name in PORTRAITS["known"] else None


def _d(s):
    return s.decode("utf-8", "replace") if isinstance(s, bytes) else s


def _kv(items):
    return {_d(i["m_key"]): i["m_value"] for i in items or []}


def read(replay):
    arc = mpyq.MPQArchive(str(replay))
    header = protocol.decode_replay_header(arc.header["user_data_header"]["content"])
    details = protocol.decode_replay_details(arc.read_file("replay.details"))
    tracker = protocol.decode_replay_tracker_events(arc.read_file("replay.tracker.events"))
    teams = [p["m_teamId"] for p in details["m_playerList"]]
    return header["m_elapsedGameLoops"], teams, tracker


def marks(replay):
    """icons: (loop, row, icon, texture or None, frame team or None); tiers: (loop, row, level).
    row 0 = team 1 (blue)."""
    total, teams, tracker = read(replay)
    team_of = lambda pid: teams[pid - 1] if pid and 1 <= pid <= len(teams) else None
    other = lambda t: None if t is None else 1 - t
    units, icons, tiers, seen = {}, [], {}, set()
    for e in tracker:
        name, loop = e["_event"].rsplit(".", 1)[-1], e["_gameloop"]
        if name == "SUnitBornEvent":
            units[(e["m_unitTagIndex"], e["m_unitTagRecycle"])] = (_d(e["m_unitTypeName"]), e["m_controlPlayerId"])
        elif name == "SUnitDiedEvent":
            uname, owner = units.get((e["m_unitTagIndex"], e["m_unitTagRecycle"]), ("", 0))
            killer = team_of(e.get("m_killerPlayerId"))
            if uname.startswith("Hero") and 1 <= owner <= 10:
                victim = team_of(owner)
                row = killer if killer is not None else other(victim)
                if row in (0, 1):
                    icons.append((loop, row, 0, portrait(uname), victim))
            elif uname.startswith(BIG_STRUCTURES):
                owner_team = {11: 0, 12: 1}.get(owner)
                row = killer if killer is not None else other(owner_team)
                if row in (0, 1):
                    icons.append((loop, row, 2 if uname.startswith("KingsCore") else 1, None, None))
        elif name == "SStatGameEvent":
            ev = _d(e["m_eventName"])
            ints, fixed = _kv(e["m_intData"]), _kv(e["m_fixedData"])
            team = round(fixed["TeamID"] / 4096) - 1 if "TeamID" in fixed else None
            if ev == "LevelUp":
                t = team_of(ints.get("PlayerID"))
                lvl = ints.get("Level")
                if t in (0, 1) and lvl in TIERS and (t, lvl) not in tiers:
                    tiers[(t, lvl)] = loop
            elif ev == "JungleCampCapture" and team in (0, 1):
                icons.append((loop, team, 3, None, None))
            elif ev not in OBJECTIVE_SKIP and team in (0, 1) and (ev, loop, team) not in seen:
                seen.add((ev, loop, team))
                icons.append((loop, team, 4 if "Golem" in ev else 5, None, None))
    icons.sort(key=lambda i: (i[0], i[1], i[2]))
    return total, icons, sorted((loop, t, lvl) for (t, lvl), loop in tiers.items())


def _clock(sec):
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _ascii(src):
    bad = sorted({c for c in src if ord(c) > 127})
    if bad:
        raise SystemExit(f"non-ASCII in generated Galaxy: {bad}")
    return src


def layout(total, icons):
    """Pixel x and y nudge for each icon. Kills keep their exact time (pushing them right misplaced a teamfight
    by ~10 s); one closer than KILL_GAP to the previous kill in its row is staggered up/down instead."""
    last = {0: -999, 1: -999}
    flip = {0: 0, 1: 0}
    out = []
    for loop, row, icon, tex, frame in icons:
        x = LABEL_W + PLOT_W * loop // total
        dy = 0
        if icon == 0:
            flip[row] = -flip[row] or -STAGGER if x - last[row] < KILL_GAP else 0
            dy = flip[row]
            last[row] = x
        out.append((x, dy, row, icon, tex or "", -1 if frame is None else frame))
    return out


def ticks(total):
    """30 s marks: (loop, kind, label); kind 2 = labelled minute, 1 = minute, 0 = half minute."""
    major = 300 if total > 25 * 60 * 16 else 120
    out = []
    for s in range(0, total // 16 + 1, 30):
        kind = 2 if s % major == 0 else 1 if s % 60 == 0 else 0
        out.append((s * 16, kind, _clock(s) if s % 120 == 0 else ""))
    return out


def galaxy(replay):
    total, icons, tiers = marks(replay)
    total = max(1, total)
    marks30 = ticks(total)
    lines = [f'    libSNTL_gf_AddTick({loop}, {kind}, "{label if kind == 2 else ""}");' for loop, kind, label in marks30]
    lines += [f"    libSNTL_gf_AddTier({loop}, {row}, {lvl});" for loop, row, lvl in tiers]
    lines += [f'    libSNTL_gf_AddIcon({x}, {dy}, {row}, {icon}, "{tex}", {frame});'
              for x, dy, row, icon, tex, frame in layout(total, icons)]
    # the replay box's slider is only ~370 px: 2-minute labels overlapped there, so it labels every 5 minutes
    # minutes only ("0", "5", "10"): "05:00" was too wide for it
    box = [f'    libSNTL_gv_boxText[{i}] = "{loop // 16 // 60}";' for i, (loop, _, _) in enumerate(marks30)
           if (loop // 16) % 300 == 0]
    textures = "\n".join(f'    if (lp_icon == {i}) {{\n        return "{tex}";\n    }}' for i, (tex, _) in ICONS.items())
    sizes = "\n".join(f"    if (lp_icon == {i}) {{\n        return {size};\n    }}" for i, (_, size) in ICONS.items())
    return _ascii(f"""//==================================================================================================
// SinonisTimeline: replay timeline bar at the bottom of the screen (generated by tools/timeline.py)
//==================================================================================================
include "TriggerLibs/NativeLib"

const int libSNTL_gv_totalLoops = {total};
const int libSNTL_gv_plotX = {LABEL_W};
const int libSNTL_gv_plotW = {PLOT_W};
const int libSNTL_gv_height = {HEIGHT};
const int libSNTL_gv_boxCount = {len(marks30)};
int[libSNTL_gv_boxCount] libSNTL_gv_boxTick;
int[libSNTL_gv_boxCount] libSNTL_gv_boxLabel;
string[libSNTL_gv_boxCount] libSNTL_gv_boxText;
int libSNTL_gv_box = c_invalidDialogControlId;
int libSNTL_gv_boxWidth = -1;
int libSNTL_gv_dialog;
int libSNTL_gv_now;
int libSNTL_gv_loop = 0;
bool libSNTL_gv_created = false;
trigger libSNTL_gv_tick;

color libSNTL_gf_TeamColor (int lp_row, fixed lp_light) {{
    if (lp_row == 0) {{
        return Color(25.0 + lp_light, 55.0 + lp_light, 100.0);
    }}
    return Color(100.0, 22.0 + lp_light, 22.0 + lp_light);
}}

string libSNTL_gf_Texture (int lp_icon) {{
{textures}
    return "white.dds";
}}

int libSNTL_gf_IconSize (int lp_icon) {{
{sizes}
    return 16;
}}

int libSNTL_gf_X (int lp_loop) {{
    return libSNTL_gv_plotX + libSNTL_gv_plotW * lp_loop / libSNTL_gv_totalLoops;
}}

int libSNTL_gf_Image (int lp_x, int lp_y, int lp_w, int lp_h, string lp_texture, color lp_color) {{
    DialogControlCreate(libSNTL_gv_dialog, c_triggerControlTypeImage);
    DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), lp_w, lp_h);
    DialogControlSetPosition(DialogControlLastCreated(), PlayerGroupAll(), c_anchorTopLeft, lp_x, lp_y);
    libNtve_gf_SetDialogItemImage(DialogControlLastCreated(), "Assets\\\\Textures\\\\" + lp_texture, PlayerGroupAll());
    libNtve_gf_SetDialogItemColor(DialogControlLastCreated(), lp_color, PlayerGroupAll());
    libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
    return DialogControlLastCreated();
}}

void libSNTL_gf_Label (int lp_x, int lp_y, int lp_w, string lp_text) {{
    DialogControlCreate(libSNTL_gv_dialog, c_triggerControlTypeLabel);
    DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), lp_w, 18);
    DialogControlSetPosition(DialogControlLastCreated(), PlayerGroupAll(), c_anchorTopLeft, lp_x, lp_y);
    libNtve_gf_SetDialogItemStyle(DialogControlLastCreated(), "StandardTemplate", PlayerGroupAll());
    libNtve_gf_SetDialogItemText(DialogControlLastCreated(), StringToText(lp_text), PlayerGroupAll());
    libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
}}

void libSNTL_gf_AddIcon (int lp_x, int lp_dy, int lp_row, int lp_icon, string lp_portrait, int lp_frameRow) {{
    int lv_size;
    int lv_y;

    lv_size = libSNTL_gf_IconSize(lp_icon);
    lv_y = {ROW_Y[0]} + lp_dy;
    if (lp_row == 1) {{
        lv_y = {ROW_Y[1]} + lp_dy;
    }}
    if (lp_portrait != "") {{
        libSNTL_gf_Image(lp_x - lv_size / 2, lv_y - lv_size / 2, lv_size, lv_size, lp_portrait, Color(80.0, 80.0, 80.0));
        libNtve_gf_SetDialogItemDesaturated(DialogControlLastCreated(), true, PlayerGroupAll());
        if (lp_frameRow == 0) {{
            libSNTL_gf_Image(lp_x - 6, lv_y - 6, 12, 12, "hud_topbar_death_cross_blue.dds", Color(100.0, 100.0, 100.0));
        }}
        else {{
            libSNTL_gf_Image(lp_x - 6, lv_y - 6, 12, 12, "hud_topbar_death_cross_red.dds", Color(100.0, 100.0, 100.0));
        }}
        return;
    }}
    libSNTL_gf_Image(lp_x - lv_size / 2, lv_y - lv_size / 2, lv_size, lv_size, libSNTL_gf_Texture(lp_icon), libSNTL_gf_TeamColor(lp_row, 25.0));
}}

void libSNTL_gf_AddTier (int lp_loop, int lp_row, int lp_level) {{
    int lv_top;

    lv_top = 4;
    if (lp_row == 1) {{
        lv_top = {ROW_Y[1] - 13};
    }}
    libSNTL_gf_Image(libSNTL_gf_X(lp_loop) - 1, lv_top, 2, 26, "white.dds", libSNTL_gf_TeamColor(lp_row, 0.0));
    libSNTL_gf_Label(libSNTL_gf_X(lp_loop) + 3, lv_top - 2, 30, "<c val=\\"FFFFFF\\">" + IntToString(lp_level) + "</c>");
}}

void libSNTL_gf_AddTick (int lp_loop, int lp_kind, string lp_label) {{
    // a thin full-height guide every 30 s across both rows, a bit brighter on the minute
    if (lp_kind == 0) {{
        libSNTL_gf_Image(libSNTL_gf_X(lp_loop), 4, 1, {HEIGHT - 8}, "white.dds", Color(12.0, 16.0, 24.0));
        libSNTL_gf_Image(libSNTL_gf_X(lp_loop), {AXIS_Y - 2}, 1, 4, "white.dds", Color(45.0, 50.0, 60.0));
        return;
    }}
    libSNTL_gf_Image(libSNTL_gf_X(lp_loop), 4, 1, {HEIGHT - 8}, "white.dds", Color(18.0, 23.0, 33.0));
    libSNTL_gf_Image(libSNTL_gf_X(lp_loop), {AXIS_Y - 4}, 1, 8, "white.dds", Color(55.0, 60.0, 70.0));
    if (lp_label != "") {{
        libSNTL_gf_Label(libSNTL_gf_X(lp_loop) + 3, {AXIS_Y - 9}, 50, "<c val=\\"8C96A8\\">" + lp_label + "</c>");
    }}
}}

void libSNTL_gf_Data () {{
{chr(10).join(lines)}
}}

void libSNTL_gf_BoxCreate () {{
    // the same 30 s marks inside the replay box's own progress slider (its FillContainer spans the track)
    int lv_i;

{chr(10).join(box)}
    DialogControlHookupStandard(c_triggerControlTypePanel, "{REPLAY_PANEL}/ProgressSlider/FillContainer");
    libSNTL_gv_box = DialogControlLastCreated();
    for (lv_i = 0; lv_i < libSNTL_gv_boxCount; lv_i += 1) {{
        DialogControlCreateInPanel(libSNTL_gv_box, c_triggerControlTypeImage);
        libSNTL_gv_boxTick[lv_i] = DialogControlLastCreated();
        if (ModI(lv_i, 2) == 0) {{
            DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), 1, 12);
        }}
        else {{
            DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), 1, 6);
        }}
        libNtve_gf_SetDialogItemImage(DialogControlLastCreated(), "Assets\\\\Textures\\\\white.dds", PlayerGroupAll());
        libNtve_gf_SetDialogItemColor(DialogControlLastCreated(), Color(55.0, 60.0, 70.0), PlayerGroupAll());
        libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
        libSNTL_gv_boxLabel[lv_i] = c_invalidDialogControlId;
        if (libSNTL_gv_boxText[lv_i] != "") {{
            DialogControlCreateInPanel(libSNTL_gv_box, c_triggerControlTypeLabel);
            libSNTL_gv_boxLabel[lv_i] = DialogControlLastCreated();
            DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), 50, 18);
            libNtve_gf_SetDialogItemStyle(DialogControlLastCreated(), "StandardTemplate", PlayerGroupAll());
            libNtve_gf_SetDialogItemText(DialogControlLastCreated(), StringToText("<c val=\\"8C96A8\\">" + libSNTL_gv_boxText[lv_i] + "</c>"), PlayerGroupAll());
            libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
        }}
    }}
}}

void libSNTL_gf_BoxLayout () {{
    // labels every 5 min (10 ticks), or every 10 min when 5-minute labels would sit closer than 60 px
    int lv_i;
    int lv_x;
    int lv_every;

    lv_every = 10;
    if (libSNTL_gv_boxWidth * 4800 / libSNTL_gv_totalLoops < 60) {{
        lv_every = 20;
    }}
    for (lv_i = 0; lv_i < libSNTL_gv_boxCount; lv_i += 1) {{
        lv_x = libSNTL_gv_boxWidth * lv_i * 480 / libSNTL_gv_totalLoops;
        DialogControlSetPosition(libSNTL_gv_boxTick[lv_i], PlayerGroupAll(), c_anchorLeft, lv_x, 0);
        if (libSNTL_gv_boxLabel[lv_i] != c_invalidDialogControlId) {{
            // above the bar (inside it they sat on the track; below it the play buttons are only 10 px away)
            DialogControlSetPosition(libSNTL_gv_boxLabel[lv_i], PlayerGroupAll(), c_anchorLeft, lv_x - 4, -20);
            DialogControlSetVisible(libSNTL_gv_boxLabel[lv_i], PlayerGroupAll(), ModI(lv_i, lv_every) == 0);
        }}
    }}
}}

void libSNTL_gf_BoxUpdate () {{
    int lv_width;

    lv_width = DialogControlGetWidth(libSNTL_gv_box, 1);
    if (lv_width <= 0) {{
        lv_width = 370;
    }}
    if (lv_width != libSNTL_gv_boxWidth) {{
        libSNTL_gv_boxWidth = lv_width;
        libSNTL_gf_BoxLayout();
    }}
}}

void libSNTL_gf_Create () {{
    DialogCreate({WIDTH}, {HEIGHT}, c_anchorBottomRight, {RIGHT}, {BOTTOM}, false);
    libSNTL_gv_dialog = DialogLastCreated();
    DialogSetImageVisible(libSNTL_gv_dialog, false);
    libSNTL_gf_Image(0, 0, {WIDTH}, {HEIGHT}, "white.dds", Color(4.0, 7.0, 13.0));
    libSNTL_gf_Image(libSNTL_gv_plotX, 4, libSNTL_gv_plotW, 26, "white.dds", Color(7.0, 11.0, 20.0));
    libSNTL_gf_Image(libSNTL_gv_plotX, {ROW_Y[1] - 13}, libSNTL_gv_plotW, 26, "white.dds", Color(7.0, 11.0, 20.0));
    libSNTL_gf_Label(8, {ROW_Y[0] - 9}, 20, "<c val=\\"5AA0FF\\">1</c>");
    libSNTL_gf_Label(8, {ROW_Y[1] - 9}, 20, "<c val=\\"FF5A5A\\">2</c>");
    libSNTL_gf_Data();
    libSNTL_gv_now = libSNTL_gf_Image(libSNTL_gv_plotX, 0, 2, {HEIGHT}, "white.dds", Color(100.0, 100.0, 100.0));
    DialogSetVisible(libSNTL_gv_dialog, PlayerGroupAll(), true);
}}

bool libSNTL_gt_Tick_Func (bool testConds, bool runActions) {{
    if (libSNTL_gv_created == false) {{
        libSNTL_gv_created = true;
        libSNTL_gf_Create();
        libSNTL_gf_BoxCreate();
    }}
    libSNTL_gf_BoxUpdate();
    libSNTL_gv_loop += 4;
    if (libSNTL_gv_loop > libSNTL_gv_totalLoops) {{
        libSNTL_gv_loop = libSNTL_gv_totalLoops;
    }}
    DialogControlSetPosition(libSNTL_gv_now, PlayerGroupAll(), c_anchorTopLeft, libSNTL_gf_X(libSNTL_gv_loop) - 1, 0);
    return true;
}}

void SinonisTimeline_Init () {{
    libSNTL_gv_tick = TriggerCreate("libSNTL_gt_Tick_Func");
    TriggerAddEventTimePeriodic(libSNTL_gv_tick, 0.25, c_timeGame);
}}
""")


def patch_mapscript(src):
    # include our script with the others and start it at the end of InitMap
    eol = "\r\n" if "\r\n" in src else "\n"
    includes = list(re.finditer(r'^include "[^"]+"[ \t]*\r?$', src, re.M))
    init = re.search(r"^void InitMap \(\) \{.*?^\}", src, re.M | re.S)
    if not includes or not init:
        raise SystemExit("MapScript.galaxy has no include block or InitMap")
    body = init.group(0)
    body = body[:body.rindex("}")] + f"    {SCRIPT_NAME}_Init();{eol}}}"
    src = src[:init.start()] + body + src[init.end():]
    at = includes[-1].end()
    return src[:at] + f'{eol}include "{SCRIPT_NAME}"' + src[at:]


if __name__ == "__main__":
    total, icons, tiers = marks(sys.argv[1])
    from collections import Counter
    print("loops", total, "icons", Counter((r, i) for _, r, i, *_ in icons), "tiers", tiers)
    print("kills without portrait", sorted({i[3] for i in icons if i[2] == 0 and not i[3]}))
    print(galaxy(sys.argv[1]))
