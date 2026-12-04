# Builds the Galaxy script that tallies, during replay playback, every hit and heal of the ten heroes as cells
# (kind | player | target | skill | talent tier -> amount), shows a short live table on screen, and at the replay's
# recorded end writes every cell into string variables. The game's replay keyframes (uncompressed state snapshots
# in %TEMP%\Heroes of the Storm\TempKeyFrame*, every 160 loops) carry those strings out; stats_replay.py lengthens
# the copy so one keyframe falls after the end, and stats_keyframe.py reads them back.
# (Banks and trigger debug files are not written during replay playback, tested 2026-12-02.)
#   python stats.py <replay.StormReplay>      (prints the generated script)
#
# Kinds:  0 damage to an enemy hero          target = that player (1-10)
#         1 damage to anything else enemy     target = <class>:<unit type>   (siege: structures, minions, mercs ...)
#         2 healing to another allied hero    target = that player
#         3 self-healing                      target = the player
#         4 damage taken from a non-hero      player = the hero hit, target = <class>:<attacker unit type>
#                                             (damage taken from heroes is kind 0 seen from the target)
# Classes: S structure, M minion, C mercenary / camp creep, B map boss or map creature, U<n> unit of player n
#          (summons, vehicles), O anything else.
# Skill: the effect's own SourceButtonFace (what the death recap shows), else effect_buttons.py's table (effect
# traced back to its ability / talent / the hero's weapon in the game XML), else "@AA" for a basic attack, else
# "#<effect id>". Regeneration globes, the healing fountain, hearthstone and the Hall of Storms are left out, as
# in the game's own healing score. Tier = the source team's talent tier (0 = levels 1-3 ... 6 = 20+), from the
# replay's own LevelUp events. Game time is counted by the script (4 loops per 0.25 s tick).
# Export: "SNSTH<id>|<cells>|<total loops>|" and one "SNSTC<kind>|<player>|<target>|<skill>|<tier>|<amount>;"
# string per cell, built over a few ticks after the end (a trigger may only run so long).
# Generated Galaxy must stay ASCII (see timeline.py), so screen labels are English; hero and skill names on screen
# come from the game's own localized strings.
import sys, pathlib

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import timeline as T        # noqa: E402
import effect_buttons as EB  # noqa: E402

SCRIPT_NAME = "SinonisStats"      # Base.StormData\SinonisStats.galaxy, included by MapScript.galaxy
TIERS = T.TIERS                   # 4, 7, 10, 13, 16, 20 -> tiers 0-6
NEVER = 99999999
WIDTH, LINE_H, LEFT, TOP = 1500, 17, 8, 140
MAX_KEYS = 40                     # per source and kind, for the live table only
MAX_CELLS = 8000                  # cells exported (a full ranked game used ~? - see stats_keyframe output)
CHUNK = 150                       # effect table entries set per 0.25 s tick
EXPORT_PER_TICK = 400             # cells turned into strings per tick after the end
SCORES = ("HeroDamage", "SiegeDamage", "StructureDamage", "MinionDamage", "CreepDamage", "SummonDamage", "Healing",
          "SelfHealing", "DamageTaken", "ProtectionGivenToAllies", "ExperienceContribution")
EXCLUDED_HEALS = ("RegenGlobePickupBarbarianFlatModifyCreateHealer", "RegenGlobePickupBarbarianPercentModifyCreateHealer",
                  "RegenGlobePickupFlatModifyCreateHealer", "RegenGlobePickupPercentModifyCreateHealer",
                  "MoonwellDrinkL2ModifyHealthCreateHealer", "HearthstoneHealthCreateHealer",
                  "HallOfStormsNoManaCreateHealer", "HallOfStormsManaUserCreateHealer")


def heroes(replay):
    """player id (1..10) -> (team 0/1, hero unit type), the loop each team reached each talent tier, total loops,
    base build."""
    total, teams, tracker = T.read(replay)
    hero = {}
    for e in tracker:
        if e["_event"].endswith("SUnitBornEvent"):
            name, pid = T._d(e["m_unitTypeName"]), e["m_controlPlayerId"]
            if name.startswith("Hero") and 1 <= pid <= 10 and pid not in hero:
                hero[pid] = name
    _, _, tiers = T.marks(replay)
    tier_loop = {(t, lvl): loop for loop, t, lvl in tiers}
    arc = T.mpyq.MPQArchive(str(replay))
    build = T.protocol.decode_replay_header(arc.header["user_data_header"]["content"])["m_version"]["m_baseBuild"]
    players = {p: (teams[p - 1], hero.get(p, "")) for p in range(1, len(teams) + 1) if p <= 10}
    return players, tier_loop, total, build


def meta(replay):
    """What the reader and the viewer need besides the cells: players, heroes, tiers, total loops, build."""
    players, tier_loop, total, build = heroes(replay)
    import gamedata
    table, _ = gamedata.effect_faces(sorted({u for _, u in players.values() if u}), build)
    return {"players": {p: {"team": t, "hero": u} for p, (t, u) in players.items()},
            "tiers": {f"{t}-{lvl}": loop for (t, lvl), loop in tier_loop.items()},
            "total_loops": total, "build": build, "table": table}


def galaxy(replay, replay_id=0, info=None, minimal=False):
    """minimal: no tally and no screen table, only the export of the game's own scores at the end (to tell a
    playback that drifts because of the map swap from one that drifts because of the tally)."""
    info = info or meta(replay)
    players, tier_loop = info["players"], info["tiers"]
    init = []
    for p, v in sorted(players.items(), key=lambda kv: int(kv[0])):
        init.append(f'    libSNST_gv_team[{p}] = {v["team"]};')
        init.append(f'    libSNST_gv_hero[{p}] = "{v["hero"]}";')
    for team in (0, 1):
        for i, lvl in enumerate(TIERS):
            init.append(f"    libSNST_gv_tierLoop[{team * 6 + i}] = {tier_loop.get(f'{team}-{lvl}', NEVER)};")
    entries = [f'    DataTableSetString(true, "SNE{e}", "{f}");' for e, f in sorted(info["table"].items())]
    entries += [f'    DataTableSetString(true, "SNE{e}", "-");' for e in EXCLUDED_HEALS]
    chunks = [entries[i:i + CHUNK] for i in range(0, len(entries), CHUNK)] or [[]]
    chunk_funcs = "\n".join(f"void libSNST_gf_Table{n} () {{\n" + "\n".join(c) + "\n}\n" for n, c in enumerate(chunks))
    chunk_calls = "\n".join(f"    if (libSNST_gv_tableStep == {n}) {{\n        libSNST_gf_Table{n}();\n    }}"
                            for n in range(len(chunks)))
    height = 20 * LINE_H + 30
    return T._ascii(f"""//==================================================================================================
// SinonisStats: every hit and heal of the ten heroes, by target, skill and talent tier (generated by tools/stats.py)
//==================================================================================================
include "TriggerLibs/NativeLib"

const int libSNST_gv_maxKeys = {MAX_KEYS};
const int libSNST_gv_maxCells = {MAX_CELLS};
const int libSNST_gv_totalLoops = {info["total_loops"]};
const int libSNST_gv_tableSteps = {len(chunks)};
const int libSNST_gv_replayId = {replay_id};
const bool libSNST_gv_minimal = {"true" if minimal else "false"};
// cells: "kind|player|target|skill|tier" -> amount; libSNST_gv_cell[i] becomes the export string at the end
string[libSNST_gv_maxCells] libSNST_gv_cell;
fixed[libSNST_gv_maxCells] libSNST_gv_cellAmount;
int libSNST_gv_cellCount = 0;
int libSNST_gv_cellsDropped = 0;
// live table: slot = kind * 11 + player for kinds 0 (hero damage) and 2 (healing to allies)
string[33][libSNST_gv_maxKeys] libSNST_gv_key;
fixed[33][libSNST_gv_maxKeys] libSNST_gv_amount;
int[33] libSNST_gv_keyCount;
fixed[33] libSNST_gv_total;
int[11] libSNST_gv_siege;
int[11] libSNST_gv_selfHeal;
int[11] libSNST_gv_team;
string[11] libSNST_gv_hero;
int[12] libSNST_gv_tierLoop;
int[21] libSNST_gv_line;
int libSNST_gv_dialog;
int libSNST_gv_loop = 0;
int libSNST_gv_tableStep = 0;
bool libSNST_gv_created = false;
bool libSNST_gv_stopped = false;       // the recorded end: no more counting (the copy plays on a little)
int libSNST_gv_exported = 0;
string libSNST_gv_head = "";           // "SNSTH..." once every cell is exported
string libSNST_gv_scores = "";         // "SNSTS<p1 values,>|<p2 ...>|...;" the game's own score values
string[{len(SCORES)}] libSNST_gv_scoreName;
trigger libSNST_gv_damage;
trigger libSNST_gv_heal;
trigger libSNST_gv_tick;

{chunk_funcs}
int libSNST_gf_Tier (int lp_player) {{
    int lv_i;
    int lv_tier;

    lv_tier = 0;
    for (lv_i = 0; lv_i < 6; lv_i += 1) {{
        if (libSNST_gv_loop >= libSNST_gv_tierLoop[libSNST_gv_team[lp_player] * 6 + lv_i]) {{
            lv_tier = lv_i + 1;
        }}
    }}
    return lv_tier;
}}

int libSNST_gf_TeamOf (int lp_owner) {{
    // players 1-5 / 6-10 by the replay, 11 and 12 the two teams' computer players; -1 = neutral / hostile
    if ((lp_owner >= 1) && (lp_owner <= 10)) {{
        return libSNST_gv_team[lp_owner];
    }}
    if (lp_owner == 11) {{
        return 0;
    }}
    if (lp_owner == 12) {{
        return 1;
    }}
    return -1;
}}

string libSNST_gf_Skill (string lp_effect) {{
    string lv_face;

    lv_face = DataTableGetString(true, "SNE" + lp_effect);
    if (lv_face == "-") {{
        return lv_face;
    }}
    if (CatalogFieldValueGet(c_gameCatalogEffect, lp_effect, "SourceButtonFace", c_playerAny) == "Attack") {{
        return "@AA";
    }}
    if (CatalogFieldValueGet(c_gameCatalogEffect, lp_effect, "SourceButtonFace", c_playerAny) != "") {{
        return CatalogFieldValueGet(c_gameCatalogEffect, lp_effect, "SourceButtonFace", c_playerAny);
    }}
    if (lv_face != "") {{
        return lv_face;
    }}
    if (CatalogFieldValueGet(c_gameCatalogEffect, lp_effect, "Kind", c_playerAny) == "Basic") {{
        return "@AA";
    }}
    return "#" + lp_effect;
}}

string libSNST_gf_UnitCode (unit lp_unit) {{
    string lv_type;
    int lv_owner;

    lv_type = UnitGetType(lp_unit);
    lv_owner = UnitGetOwner(lp_unit);
    if (UnitTypeTestAttribute(lv_type, c_unitAttributeStructure) == true) {{
        return "S:" + lv_type;
    }}
    if (UnitTypeTestAttribute(lv_type, c_unitAttributeMinion) == true) {{
        return "M:" + lv_type;
    }}
    if (UnitTypeTestAttribute(lv_type, c_unitAttributeMerc) == true) {{
        return "C:" + lv_type;
    }}
    if ((UnitTypeTestAttribute(lv_type, c_unitAttributeMapBoss) == true) || (UnitTypeTestAttribute(lv_type, c_unitAttributeMapCreature) == true)) {{
        return "B:" + lv_type;
    }}
    if (UnitTypeTestAttribute(lv_type, c_unitAttributeCreep) == true) {{
        return "C:" + lv_type;
    }}
    if ((lv_owner >= 1) && (lv_owner <= 10)) {{
        return "U" + IntToString(lv_owner) + ":" + lv_type;
    }}
    return "O:" + lv_type;
}}

void libSNST_gf_Cell (int lp_kind, int lp_player, string lp_target, string lp_skill, int lp_tier, fixed lp_amount) {{
    string lv_key;
    int lv_at;

    lv_key = IntToString(lp_kind) + "|" + IntToString(lp_player) + "|" + lp_target + "|" + lp_skill + "|" + IntToString(lp_tier);
    lv_at = DataTableGetInt(true, "SNC" + lv_key) - 1;
    if (lv_at < 0) {{
        if (libSNST_gv_cellCount >= libSNST_gv_maxCells) {{
            libSNST_gv_cellsDropped += 1;
            return;
        }}
        lv_at = libSNST_gv_cellCount;
        libSNST_gv_cellCount += 1;
        libSNST_gv_cell[lv_at] = lv_key;
        DataTableSetInt(true, "SNC" + lv_key, lv_at + 1);
    }}
    libSNST_gv_cellAmount[lv_at] += lp_amount;
}}

void libSNST_gf_LiveKey (int lp_slot, string lp_key, fixed lp_amount) {{
    int lv_i;
    int lv_at;

    lv_at = -1;
    for (lv_i = 0; lv_i < libSNST_gv_keyCount[lp_slot]; lv_i += 1) {{
        if (libSNST_gv_key[lp_slot][lv_i] == lp_key) {{
            lv_at = lv_i;
            break;
        }}
    }}
    if (lv_at < 0) {{
        if (libSNST_gv_keyCount[lp_slot] < libSNST_gv_maxKeys) {{
            libSNST_gv_keyCount[lp_slot] += 1;
        }}
        lv_at = libSNST_gv_keyCount[lp_slot] - 1;
        if (libSNST_gv_key[lp_slot][lv_at] == "") {{
            libSNST_gv_key[lp_slot][lv_at] = lp_key;
        }}
    }}
    libSNST_gv_amount[lp_slot][lv_at] += lp_amount;
    libSNST_gv_total[lp_slot] += lp_amount;
}}

bool libSNST_gf_IsPlayerHero (unit lp_unit) {{
    int lv_owner;

    lv_owner = UnitGetOwner(lp_unit);
    if ((lv_owner < 1) || (lv_owner > 10)) {{
        return false;
    }}
    if (UnitTypeTestAttribute(UnitGetType(lp_unit), c_unitAttributeHeroic) == false) {{
        return false;
    }}
    if (UnitTestState(lp_unit, c_unitStateHallucination) == true) {{
        return false;
    }}
    return true;
}}

bool libSNST_gt_Damage_Func (bool testConds, bool runActions) {{
    int lv_source;
    int lv_target;
    fixed lv_amount;
    string lv_skill;

    if (libSNST_gv_stopped == true) {{
        return true;
    }}
    lv_amount = EventUnitDamageAmount() + EventUnitDamageBehaviorShield();
    if (lv_amount <= 0.0) {{
        return true;
    }}
    lv_source = EventUnitDamageSourcePlayer();
    lv_target = UnitGetOwner(EventUnit());
    if ((lv_source >= 1) && (lv_source <= 10)) {{
        if (libSNST_gf_TeamOf(lv_target) == libSNST_gv_team[lv_source]) {{
            return true;
        }}
        lv_skill = libSNST_gf_Skill(EventUnitDamageEffect());
        if (libSNST_gf_IsPlayerHero(EventUnit()) == true) {{
            libSNST_gf_Cell(0, lv_source, IntToString(lv_target), lv_skill, libSNST_gf_Tier(lv_source), lv_amount);
            libSNST_gf_LiveKey(lv_source, lv_skill, lv_amount);
        }}
        else {{
            libSNST_gf_Cell(1, lv_source, libSNST_gf_UnitCode(EventUnit()), lv_skill, libSNST_gf_Tier(lv_source), lv_amount);
            libSNST_gv_siege[lv_source] += FixedToInt(lv_amount);
        }}
        return true;
    }}
    // a hero hit by something no player owns (minions, structures, mercenaries, bosses)
    if (libSNST_gf_IsPlayerHero(EventUnit()) == true) {{
        libSNST_gf_Cell(4, lv_target, libSNST_gf_UnitCode(EventUnitDamageSourceUnit()), libSNST_gf_Skill(EventUnitDamageEffect()), libSNST_gf_Tier(lv_target), lv_amount);
    }}
    return true;
}}

bool libSNST_gt_Heal_Func (bool testConds, bool runActions) {{
    int lv_source;
    int lv_target;
    fixed lv_amount;
    string lv_skill;

    if (libSNST_gv_stopped == true) {{
        return true;
    }}
    lv_source = EventUnitHealLaunchPlayer();
    if ((lv_source < 1) || (lv_source > 10)) {{
        return true;
    }}
    if (libSNST_gf_IsPlayerHero(EventUnit()) == false) {{
        return true;
    }}
    lv_target = UnitGetOwner(EventUnit());
    if (libSNST_gv_team[lv_target] != libSNST_gv_team[lv_source]) {{
        return true;
    }}
    lv_amount = EventUnitHealAmount();
    if (lv_amount <= 0.0) {{
        return true;
    }}
    lv_skill = libSNST_gf_Skill(EventUnitHealEffect());
    if (lv_skill == "-") {{
        return true;
    }}
    if (lv_target == lv_source) {{
        libSNST_gf_Cell(3, lv_source, IntToString(lv_target), lv_skill, libSNST_gf_Tier(lv_source), lv_amount);
        libSNST_gv_selfHeal[lv_source] += FixedToInt(lv_amount);
    }}
    else {{
        libSNST_gf_Cell(2, lv_source, IntToString(lv_target), lv_skill, libSNST_gf_Tier(lv_source), lv_amount);
        libSNST_gf_LiveKey(22 + lv_source, lv_skill, lv_amount);
    }}
    return true;
}}

// ---- export (read back from the replay keyframes) ------------------------------------------------
void libSNST_gf_ExportScores () {{
    // the game's own score values at the end, to check the tally (and the playback) against the recorded game
    int lv_p;
    int lv_i;

    libSNST_gv_scores = "SNSTS";
    for (lv_p = 1; lv_p <= 10; lv_p += 1) {{
        for (lv_i = 0; lv_i < {len(SCORES)}; lv_i += 1) {{
            libSNST_gv_scores = libSNST_gv_scores + IntToString(PlayerScoreValueGetAsInt(lv_p, libSNST_gv_scoreName[lv_i])) + ",";
        }}
        libSNST_gv_scores = libSNST_gv_scores + "|";
    }}
    libSNST_gv_scores = libSNST_gv_scores + ";";
}}

void libSNST_gf_ExportStep () {{
    int lv_end;

    lv_end = libSNST_gv_exported + {EXPORT_PER_TICK};
    if (lv_end > libSNST_gv_cellCount) {{
        lv_end = libSNST_gv_cellCount;
    }}
    while (libSNST_gv_exported < lv_end) {{
        libSNST_gv_cell[libSNST_gv_exported] = "SNSTC" + libSNST_gv_cell[libSNST_gv_exported] + "|" + FixedToString(libSNST_gv_cellAmount[libSNST_gv_exported], 1) + ";";
        libSNST_gv_exported += 1;
    }}
    if (libSNST_gv_exported >= libSNST_gv_cellCount) {{
        libSNST_gf_ExportScores();
        libSNST_gv_head ="SNSTH" + IntToString(libSNST_gv_replayId) + "|" + IntToString(libSNST_gv_cellCount) + "|" + IntToString(libSNST_gv_totalLoops) + "|" + IntToString(libSNST_gv_cellsDropped) + "|";
    }}
}}

// ---- live table ----------------------------------------------------------------------------------
text libSNST_gf_KeyName (string lp_key) {{
    if (lp_key == "@AA") {{
        return StringToText("AA");
    }}
    if (StringFind(lp_key, "#", true) == 1) {{
        return StringToText(lp_key);
    }}
    return StringExternal("Button/Name/" + lp_key);
}}

text libSNST_gf_Percent (fixed lp_part, fixed lp_total) {{
    if (lp_total <= 0.0) {{
        return StringToText("0%");
    }}
    return IntToText(FixedToInt(lp_part / lp_total * 100.0 + 0.5)) + StringToText("%");
}}

text libSNST_gf_Top (int lp_slot, int lp_count) {{
    text lv_out;
    int lv_n;
    int lv_i;
    int lv_best;
    int lv_last;
    fixed lv_lastAmount;

    lv_out = StringToText("");
    lv_last = -1;
    lv_lastAmount = 524287.0;
    for (lv_n = 0; lv_n < lp_count; lv_n += 1) {{
        lv_best = -1;
        for (lv_i = 0; lv_i < libSNST_gv_keyCount[lp_slot]; lv_i += 1) {{
            if ((libSNST_gv_amount[lp_slot][lv_i] < lv_lastAmount) || ((libSNST_gv_amount[lp_slot][lv_i] == lv_lastAmount) && (lv_i > lv_last))) {{
                if (lv_best < 0) {{
                    lv_best = lv_i;
                }}
                else if (libSNST_gv_amount[lp_slot][lv_i] > libSNST_gv_amount[lp_slot][lv_best]) {{
                    lv_best = lv_i;
                }}
            }}
        }}
        if (lv_best < 0) {{
            break;
        }}
        lv_last = lv_best;
        lv_lastAmount = libSNST_gv_amount[lp_slot][lv_best];
        lv_out = lv_out + StringToText("   ") + libSNST_gf_KeyName(libSNST_gv_key[lp_slot][lv_best]) + StringToText(" ") + libSNST_gf_Percent(lv_lastAmount, libSNST_gv_total[lp_slot]);
    }}
    return lv_out;
}}

void libSNST_gf_Create () {{
    int lv_i;

    DialogCreate({WIDTH}, {height}, c_anchorTopLeft, {LEFT}, {TOP}, false);
    libSNST_gv_dialog = DialogLastCreated();
    DialogSetImageVisible(libSNST_gv_dialog, false);
    DialogControlCreate(libSNST_gv_dialog, c_triggerControlTypeImage);
    DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), {WIDTH}, {height});
    DialogControlSetPosition(DialogControlLastCreated(), PlayerGroupAll(), c_anchorTopLeft, 0, 0);
    libNtve_gf_SetDialogItemImage(DialogControlLastCreated(), "Assets\\\\Textures\\\\white.dds", PlayerGroupAll());
    libNtve_gf_SetDialogItemColor(DialogControlLastCreated(), Color(4.0, 7.0, 13.0), PlayerGroupAll());
    libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
    for (lv_i = 0; lv_i <= 20; lv_i += 1) {{
        DialogControlCreate(libSNST_gv_dialog, c_triggerControlTypeLabel);
        libSNST_gv_line[lv_i] = DialogControlLastCreated();
        DialogControlSetSize(DialogControlLastCreated(), PlayerGroupAll(), {WIDTH - 16}, {LINE_H + 2});
        DialogControlSetPosition(DialogControlLastCreated(), PlayerGroupAll(), c_anchorTopLeft, 8, 6 + lv_i * {LINE_H});
        libNtve_gf_SetDialogItemStyle(DialogControlLastCreated(), "StandardTemplate", PlayerGroupAll());
        libNtve_gf_SetDialogItemAcceptMouse(DialogControlLastCreated(), false, PlayerGroupAll());
    }}
    DialogSetVisible(libSNST_gv_dialog, PlayerGroupAll(), true);
}}

void libSNST_gf_Refresh () {{
    int lv_p;
    text lv_name;
    text lv_state;

    lv_state = StringToText("");
    if (libSNST_gv_head != "") {{
        lv_state = StringToText("   <c val=\\"7CFC8C\\">EXPORTED ") + IntToText(libSNST_gv_cellCount) + StringToText(" cells</c>");
    }}
    else if (libSNST_gv_stopped == true) {{
        lv_state = StringToText("   <c val=\\"FFD34D\\">exporting...</c>");
    }}
    libNtve_gf_SetDialogItemText(libSNST_gv_line[0], StringToText("<c val=\\"8C96A8\\">SINONIS STATS   cells ") + IntToText(libSNST_gv_cellCount) + StringToText("</c>") + lv_state, PlayerGroupAll());
    for (lv_p = 1; lv_p <= 10; lv_p += 1) {{
        if (libSNST_gv_team[lv_p] == 0) {{
            lv_name = StringToText("<c val=\\"5AA0FF\\">");
        }}
        else {{
            lv_name = StringToText("<c val=\\"FF5A5A\\">");
        }}
        lv_name = lv_name + UnitTypeGetName(libSNST_gv_hero[lv_p]) + StringToText("</c>");
        libNtve_gf_SetDialogItemText(libSNST_gv_line[lv_p * 2 - 1], lv_name + StringToText("  HERO ") + IntToText(FixedToInt(libSNST_gv_total[lv_p])) + libSNST_gf_Top(lv_p, 4) + StringToText("   SIEGE ") + IntToText(libSNST_gv_siege[lv_p]), PlayerGroupAll());
        libNtve_gf_SetDialogItemText(libSNST_gv_line[lv_p * 2], StringToText("<c val=\\"8C96A8\\">        HEAL ") + IntToText(FixedToInt(libSNST_gv_total[22 + lv_p])) + libSNST_gf_Top(22 + lv_p, 3) + StringToText("   SELF ") + IntToText(libSNST_gv_selfHeal[lv_p]) + StringToText("</c>"), PlayerGroupAll());
    }}
}}

bool libSNST_gt_Tick_Func (bool testConds, bool runActions) {{
    if (libSNST_gv_minimal == true) {{
        libSNST_gv_loop += 4;
        if ((libSNST_gv_head == "") && (libSNST_gv_loop >= libSNST_gv_totalLoops - 24)) {{
            libSNST_gv_stopped = true;
            libSNST_gf_ExportStep();
        }}
        return true;
    }}
    if (libSNST_gv_created == false) {{
        libSNST_gv_created = true;
        libSNST_gf_Create();
    }}
    if (libSNST_gv_tableStep < libSNST_gv_tableSteps) {{
{chunk_calls}
        libSNST_gv_tableStep += 1;
    }}
    libSNST_gv_loop += 4;
    // the recorded end (the script's clock ends ~a tick short of the replay's loop count)
    if ((libSNST_gv_stopped == false) && (libSNST_gv_loop >= libSNST_gv_totalLoops - 24)) {{
        libSNST_gv_stopped = true;
    }}
    if ((libSNST_gv_stopped == true) && (libSNST_gv_head == "")) {{
        libSNST_gf_ExportStep();
    }}
    if (ModI(libSNST_gv_loop, 16) == 0) {{
        libSNST_gf_Refresh();
    }}
    return true;
}}

void {SCRIPT_NAME}_Init () {{
{chr(10).join(init)}
{chr(10).join(f'    libSNST_gv_scoreName[{i}] = "{s}";' for i, s in enumerate(SCORES))}
    if (libSNST_gv_minimal == false) {{
        libSNST_gv_damage = TriggerCreate("libSNST_gt_Damage_Func");
        TriggerAddEventUnitDamaged(libSNST_gv_damage, null, c_unitDamageTypeAny, c_unitDamageEither, null);
        libSNST_gv_heal = TriggerCreate("libSNST_gt_Heal_Func");
        TriggerAddEventUnitHealed(libSNST_gv_heal, null, c_unitVitalLife, null);
    }}
    libSNST_gv_tick =TriggerCreate("libSNST_gt_Tick_Func");
    TriggerAddEventTimePeriodic(libSNST_gv_tick, 0.25, c_timeGame);
}}
""")


def patch_mapscript(src):
    return T.patch_mapscript(src).replace(T.SCRIPT_NAME, SCRIPT_NAME)


if __name__ == "__main__":
    print(galaxy(sys.argv[1]))
