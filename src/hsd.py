# .hsd: one game's stats as a small file (gzip JSON, "HotS Donut"), and the viewer page that opens it.
#   save(session, meta)            -> <results>/<replay>.hsd   (make_donut.build's data, packed)
#   write_viewer(path)             -> the viewer HTML (make_donut.PAGE without data + a file loader)
#   serve(results)                 -> local http server for the viewer and the results folder (the program uses it
#                                     to open a finished game straight in the browser)
# Format v1: make_donut.build's dict with every row list flattened ([skill, other, amount, time slot] x n; hit counts
# "c", the estimated breakdown "j" and the plain rows "raw" beside it: added later, old viewers skip them), icon
# files as indexes into one list, the uncertainty texts left to the viewer. Pictures are not in the file: the viewer
# loads them from the image library (hotscrap.com/cdn/images, or ?icons=<base url>).
import os, gzip, json, shutil, pathlib, threading, urllib.parse, functools
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

HERE = pathlib.Path(__file__).parent
VERSION = 1
ICON_BASE = "https://hotscrap.com/cdn/images/"


def _flat(rows):
    return [x for r in rows for x in r[:4]]


def _rows(f):
    return [f[i:i + 4] for i in range(0, len(f), 4)]


def _pack(v):
    """a metric / death recap for the file: rows flat by 4 ("r"), hit counts apart ("c", only when kept)"""
    out = {a: b for a, b in v.items() if a not in ("rows", "raw")}
    out["r"] = _flat(v["rows"])
    if any(len(r) > 4 for r in v["rows"]):
        out["c"] = [r[4] if len(r) > 4 else None for r in v["rows"]]
    if any(len(r) > 5 for r in v["rows"]):          # the estimated breakdown of each row ("보정")
        out["j"] = [r[5] if len(r) > 5 else None for r in v["rows"]]
    if "raw" in v:                                   # the plain rows ("보정 끔")
        out["raw"] = _pack({"rows": v["raw"]})
    return out


def _unpack(v):
    out = {a: b for a, b in v.items() if a not in ("r", "c", "j", "raw")}
    out["rows"] = _rows(v["r"])
    if "c" in v:
        out["rows"] = [r + [n] for r, n in zip(out["rows"], v["c"])]
    if "j" in v:
        out["rows"] = [r + [j] if j is not None else r for r, j in zip(out["rows"], v["j"])]
    if "raw" in v:
        out["raw"] = _unpack(v["raw"])["rows"]
    return out


def encode(D, check=None):
    icons = sorted(D["icons"])
    ix = {r: i for i, r in enumerate(icons)}
    I = lambda r: ix.get(r, -1) if r else -1
    heroes = []
    for h in D["heroes"]:
        x = {k: v for k, v in h.items() if k not in ("m", "deaths", "talents", "icon")}
        x["icon"] = I(h["icon"])
        x["m"] = {k: _pack(v) for k, v in h["m"].items()}
        x["deaths"] = [_pack(d) for d in h["deaths"]]
        x["talents"] = [[t["lv"], t["loop"], t["id"], t["name"], I(t["icon"]), t.get("ne", t["name"])] for t in h["talents"]]
        heroes.append(x)
    return {"v": VERSION, "cv": int(os.environ.get("HOTSDONUT_CODE") or 0), **({"gd": D["gd"]} if D.get("gd") else {}), "replay": D["replay"], **({"ver": D["ver"]} if D.get("ver") else {}), "gates": D["gates"], "slot": D["slot"], "end": D["end"],
            "teams": D["teams"], "who": D["who"], "whoIcon": {k: I(v) for k, v in D["whoIcon"].items()},
            "sk": [[s["n"], int(s["t"]), int(s["o"]), s["u"] or "", I(s["i"]), s["id"], s.get("e", s["n"])] for s in D["sk"]],
            "whoE": D.get("whoE") or D["who"],
            "icons": icons, "heroes": heroes, "check": check, **({"quick": 1} if D.get("quick") else {}),
            **({"pos": D["pos"]} if D.get("pos") else {}),
            **({"rv": D["rv"]} if D.get("rv") else {}),
            **({"mn": D["mn"]} if D.get("mn") else {}),
            **({"mt": D["mt"]} if D.get("mt") else {}),
            **({"events": D["events"]} if D.get("events") else {})}


def decode(o):
    """the inverse of encode (make_donut.build's shape, "why" and "icons" as lists): for tests"""
    if o.get("v") != VERSION:
        raise ValueError(f"unknown .hsd version {o.get('v')}")
    I = lambda i: o["icons"][i] if i >= 0 else None
    heroes = []
    for h in o["heroes"]:
        x = {k: v for k, v in h.items() if k not in ("m", "deaths", "talents", "icon")}
        x["icon"] = I(h["icon"])
        x["m"] = {k: _unpack(v) for k, v in h["m"].items()}
        x["deaths"] = [_unpack(d) for d in h["deaths"]]
        x["talents"] = [{"lv": t[0], "loop": t[1], "id": t[2], "name": t[3], "icon": I(t[4]), **({"ne": t[5]} if len(t) > 5 else {})} for t in h["talents"]]
        heroes.append(x)
    return {"replay": o["replay"], **({"ver": o["ver"]} if o.get("ver") else {}), "gates": o["gates"], "slot": o["slot"], "end": o["end"], "heroes": heroes,
            "teams": o["teams"], "sk": [{"n": s[0], "t": bool(s[1]), "o": bool(s[2]), "u": s[3] or None, "i": I(s[4]), "id": s[5],
                                         **({"e": s[6]} if len(s) > 6 else {})} for s in o["sk"]],
            **({"whoE": o["whoE"]} if "whoE" in o else {}),
            "who": o["who"], "whoIcon": {k: I(v) for k, v in o["whoIcon"].items()}, "icons": o["icons"], "quick": bool(o.get("quick")),
            **({"events": o["events"]} if o.get("events") else {}), **({"mn": o["mn"]} if o.get("mn") else {}), **({"mt": o["mt"]} if o.get("mt") else {})}


def dumps(D, check=None):
    raw = json.dumps(encode(D, check), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return gzip.compress(raw, 9, mtime=0)


def load(path):
    return json.loads(gzip.decompress(pathlib.Path(path).read_bytes()).decode("utf-8"))


def save(session, meta, out_dir):
    """build the stats of one playback and write <out_dir>/<replay>.hsd"""
    import make_donut as MD
    D = MD.build(session, meta)
    _add_pos(D, session)
    _add_quest(D, session, meta)
    det = {}
    same, text, en = MD.check(session, meta, det)
    _replay = (meta if isinstance(meta, dict) else json.loads(pathlib.Path(meta).read_text(encoding="utf-8")))["replay"]
    _add_rv(D, _replay, not same)
    _add_mt(D, _replay, session)
    out = pathlib.Path(out_dir) / f"{D['replay']}.hsd"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dumps(D, [same, text, en, det]))
    try:
        keep(session, meta, out_dir, D["replay"])
    except Exception:
        pass
    return out


def _add_rv(D, replay, moves=False):
    """what the 2D replay page (hotscrap.com/replay) plays from, made here from the replay (make_rv, the page's own
    parser): D["rv"]. With it one .hsd plays there on its own, no replay file (and no chat) in it; the moves come
    from pos.live. A game that played back unlike the real one (check failed) keeps the
    move commands too: its live positions drift, and the page draws those stretches from the moves. Skipped quietly when it can't be made (the page then asks for the replay too)."""
    try:
        replay = pathlib.Path(replay)
        if not replay.exists():
            return
        try:
            import make_rv
        except ImportError:   # this PC: the page's copy (hots_scrap/tools/make_rv.py); exe / code pack: built in
            import sys
            sys.path.append(str(pathlib.Path(__file__).resolve().parents[3] / "hots_scrap" / "tools"))
            import make_rv
        D["rv"] = make_rv.make_rv(str(replay), keep_moves=bool(moves))
    except Exception:
        pass


def _add_pos(D, folder):
    """hero positions from the keyframes (kf_pos), when the playback kept them: D["pos"] (old viewers skip it)"""
    try:
        import kf_pos
        frames = kf_pos.load(pathlib.Path(folder) if pathlib.Path(folder).is_dir() else pathlib.Path(folder).parent)
        if frames:
            D["pos"] = kf_pos.tracks(frames)
    except Exception:
        pass
    try:   # every game loop ("fullpos" playbacks, pos_script): D["pos"]["live"]
        import pos_script
        store = pos_script.load(pathlib.Path(folder) if pathlib.Path(folder).is_dir() else pathlib.Path(folder).parent)
        live = pos_script.track(store) if store else None
        if live:
            D.setdefault("pos", {})["live"] = live
    except Exception:
        pass


def _add_mt(D, replay, folder):
    """every lane minion's and mercenary's known places for the 2D view (minion_track.export): D["mt"]"""
    try:
        import minion_track
        f = pathlib.Path(folder)
        D["mt"] = minion_track.export(replay, f if f.is_dir() else f.parent, D.get("gates", 0))
    except Exception:
        pass


def _add_quest(D, folder, meta):
    """quest stacks once a second ("fullposq" playbacks, pos_script.hook_quest): each hero's
    h["quest"] = [[talent id, target or null, cap or null, [[loop, count], ...only when it changes]], ...]
    and h["vit"] = {l, hp, mx, sh, en}: life / life max / shields / energy once a second"""
    try:
        import pos_script, quest_table
        folder = pathlib.Path(folder) if pathlib.Path(folder).is_dir() else pathlib.Path(folder).parent
        qt = pos_script.quest_track(pos_script.load(folder))
        qt = {p: [r for r in rows if all(-10 < x < 10 ** 6 for x in r[1:])] for p, rows in qt.items()}   # a misread block
        if not qt:
            return
        m = meta if isinstance(meta, dict) else json.loads(pathlib.Path(meta).read_text(encoding="utf-8"))
        slots = quest_table.slots(m["replay"], m.get("build"))
        table = quest_table.quests(m.get("build"))
        for h in D["heroes"]:
            rows, out = qt.get(h.get("p")), []
            for k, (tal, _) in enumerate(slots.get(h.get("p"), []) if pos_script.QUEST_READ else []):
                ch, last = [], None
                for r in rows or []:
                    if r[1 + k] != last:
                        ch.append([r[0], r[1 + k]])
                        last = r[1 + k]
                info = table.get(tal) or [None, None, None]
                out.append([tal, info[1], info[2], ch])
            if out:
                h["quest"] = out
            if rows and len(rows[0]) >= 9:   # vitals once a second: loops, life, life max, shields, energy (columns)
                h["vit"] = {"l": [r[0] for r in rows], "hp": [r[5] for r in rows], "mx": [r[6] for r in rows],
                            "sh": [r[7] for r in rows], "en": [r[8] for r in rows]}
            if rows and len(rows[0]) >= 15:  # + move speed x100 and the 1/8 s tick sums of each state (pos_script.QCC)
                keys = pos_script.QCC_KEYS[:len(rows[0]) - 10]
                h["vit"].update({"sp": [r[9] for r in rows], **{k: [r[10 + j] for r in rows] for j, k in enumerate(keys)}})
        _add_survive(D, folder, m)
    except Exception:
        pass


def _add_survive(D, folder, m):
    """h["cl"]: the fights a hero nearly died in (survive.fights), where life was read once a second"""
    try:
        import effect_history as EH, make_donut as MD, replay_analyze as RA, survive
        vit = {h["p"]: h["vit"] for h in D["heroes"] if h.get("vit")}
        if not vit:
            return
        trk = RA.from_tracker(m["replay"])
        recs = EH.records(folder)
        recs, _ = MD._with_dth(recs, folder, int(str(m["build"]).rsplit(".", 1)[-1]))
        dt = trk["scores"].get("DamageTaken") or []
        hu = EH.hero_units(recs, trk["players"], {p: dt[p - 1] for p in trk["players"] if p - 1 < len(dt) and dt[p - 1]}, MD._not_heroes())
        got = survive.fights(recs, trk["players"], hu, trk["deaths"], vit)
        for h in D["heroes"]:
            if h["p"] in got:
                h["cl"] = got[h["p"]]
    except Exception as e:
        print("survive:", e)


SRC = "원본"      # <results>/원본/<game>/: records.json.gz, meta.json, the replay — enough to compute the game again


def keep(session, meta, out_dir, name):
    """keep what one game's stats are made of, so a newer program can make its .hsd again without playing it"""
    import effect_history as EH
    d = pathlib.Path(out_dir) / SRC / name
    d.mkdir(parents=True, exist_ok=True)
    EH.dump_json(EH.records(session), d / "records.json.gz")
    m = meta if isinstance(meta, dict) else json.loads(pathlib.Path(meta).read_text(encoding="utf-8"))
    rp = pathlib.Path(m["replay"])
    if rp.exists() and not (d / rp.name).exists():
        shutil.copyfile(rp, d / rp.name)
    # a game made again (a newer playback) must not keep the older playback's files: a stale dth.json.gz of a playback
    # that had drifted added another game's hits to the 2026-12-09 Warhead Junction rebuild (4% -> 13%)
    for extra in ("positions.json.gz", "loops.json.gz", "scores.json.gz", "dth.json.gz", "units.json.gz"):
        if (pathlib.Path(session) / extra).exists():
            shutil.copyfile(pathlib.Path(session) / extra, d / extra)
        elif (d / extra).exists():
            (d / extra).unlink()
    (d / "meta.json").write_text(json.dumps(dict(m, replay=rp.name), ensure_ascii=False), encoding="utf-8")
    return d


def rebuild(src, out_dir):
    """<results>/원본/<game> -> <results>/<game>.hsd made again by this program"""
    import make_donut as MD
    src = pathlib.Path(src)
    meta = json.loads((src / "meta.json").read_text(encoding="utf-8"))
    meta["replay"] = str(src / meta["replay"])
    try:      # a pack downloaded before newer tables (quests…) were added: renew it first (2026-12-11; renew() never
        import gamedata as GD          # fetched, so kept games were rebuilt without quests)
        if GD.mode() == "pack" and meta.get("build"):
            GD.fetch(meta["build"], timeout=15)
            GD.pack.cache_clear()
    except Exception:
        pass
    D = MD.build(src, meta)
    _add_pos(D, src)
    _add_quest(D, src, meta)
    det = {}
    same, text, en = MD.check(src, meta, det)
    _add_rv(D, meta["replay"], not same)
    _add_mt(D, meta["replay"], src)
    out = pathlib.Path(out_dir) / f"{D['replay']}.hsd"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".hsd.part")
    tmp.write_bytes(dumps(D, [same, text, en, det]))
    tmp.replace(out)
    return out


def stale(out_dir, code):
    """kept games whose .hsd was made by older code than `code` (or is missing)"""
    out = []
    for d in sorted((pathlib.Path(out_dir) / SRC).glob("*/meta.json")):
        f = pathlib.Path(out_dir) / f"{d.parent.name}.hsd"
        try:
            cv = load(f).get("cv", 0) if f.exists() else -1
        except Exception:
            cv = -1
        if cv < code:
            out.append(d.parent)
    return out


def add_events(out_dir, replays, stop=lambda: False):
    """games made before the timeline had structures / camps / objectives: read them from the replay (its tracker
    events only, a second or two) and add them to the .hsd. replays: {file stem: path} (the .hsd's "replay" is the
    replay's stem; a kept game's own copy is looked up too). Tried once per file ("evd"); returns how many got them"""
    import make_donut as MD, replay_analyze as RA
    done = 0
    for f in sorted(pathlib.Path(out_dir).glob("*.hsd")):
        if stop():
            break
        try:
            o = load(f)
            if o.get("events") or o.get("evd"):
                continue
            rp = replays.get(o.get("replay")) or next((pathlib.Path(out_dir) / SRC / f.stem).glob("*.StormReplay"), None)
            o["evd"] = 1
            if rp and pathlib.Path(rp).exists():
                ev = MD.map_events(RA.from_tracker(str(rp)), o["gates"])
                if ev:
                    o["events"] = ev
                    done += 1
            tmp = f.with_suffix(".hsd.part")
            tmp.write_bytes(gzip.compress(json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0))
            tmp.replace(f)
        except Exception:
            continue
    return done


def save_quick(replay, out_dir):
    """quick stats from the replay file alone (no playback): <out_dir>/<replay> (간이).hsd"""
    import make_donut as MD
    meta, _, note = MD.quick_meta(replay)
    D = MD.build(None, meta)
    out = pathlib.Path(out_dir) / f"{D['replay']} (간이).hsd"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dumps(D, [None, "간이 통계 — 리플레이 파일만으로 만든 값(기록 점수·처치/죽음·레벨·특성). 기술별·대상별 나눔과 "
                                   "시간 범위의 피해·치유는 [통계 만들기]로 재생해서 만든 자세한 통계에서 볼 수 있습니다" + note[0],
                                   "Quick stats — from the replay file alone (recorded scores, kills / deaths, levels, talents). The split by "
                                   "skill and target and damage / healing over a time range need the detailed stats ([Make stats], played through)" + note[1]]))
    return out


# --- viewer page
LOADER = r"""<style>
#loadbar{display:flex;gap:8px;align-items:center;margin:-6px 0 10px;font-size:13px;color:var(--text-secondary)}
#loadbar select{font:inherit;background:var(--surface-2);color:var(--text-primary);border:1px solid var(--grid);border-radius:6px;padding:4px 6px;max-width:520px}
#empty .alt{margin-top:14px;padding-top:12px;border-top:1px solid var(--grid);font-size:14px}#empty a{color:inherit;text-decoration:underline}
#empty{margin:40px auto;max-width:640px;text-align:center;border:2px dashed var(--grid);border-radius:12px;padding:40px;color:var(--text-secondary);font-size:15px;line-height:1.8}
#title .ver{font-size:12px;font-weight:400;color:var(--text-secondary);margin-left:10px}
body.drag #empty,body.drag .viz-root{outline:3px dashed #ffd27a;outline-offset:-6px}
@media (max-width:1023px),(max-height:500px) and (max-width:1100px){#loadbar{flex-wrap:wrap;margin:0 0 10px}#loadbar select{max-width:100%;flex:1 1 100%}#hint{display:none}#empty{margin:20px 0;padding:20px}}
</style>
<script>
const ICON_BASE=new URLSearchParams(location.search).get("icons")||"__ICON_BASE__";
const WHY0=__WHY__,WHYE0=__WHYE__;
function decodeHsd(o){
 if(o.v!==1)throw new Error(tr("이 보기 화면이 모르는 파일 형식(v"+o.v+")입니다. 보기 화면을 새로 받아 주세요","Unknown file format (v"+o.v+"): get the latest viewer"));
 const I=o.icons,ic=i=>i>=0?I[i]:null,rows=(f,c,J)=>{const r=[];for(let i=0;i<f.length;i+=4)r.push(f.slice(i,i+4));if(c||J)r.forEach((x,j)=>x.push(c?c[j]:null));if(J)r.forEach((x,j)=>{if(J[j])x.push(J[j])});return r};
 const d={gd:o.gd||null,cv:o.cv||0,replay:o.replay,ver:o.ver||"",gates:o.gates,slot:o.slot,end:o.end,teams:o.teams,who:o.who,whoE:o.whoE,why:WHY0,whyE:WHYE0,check:o.check,quick:!!o.quick,events:o.events||null,whoIcon:{}};
 for(const k in o.whoIcon)d.whoIcon[k]=ic(o.whoIcon[k]);
 // files made before 2026-12-12 hold our own words: shown in the game's official Korean (skill names like 속박의 원반 stay)
 const KW=[["기타 (전장 오브젝트 등)","기타 (전장 목표 등)"],["전장 오브젝트","전장 목표"],["오브젝트","전장 목표"],["막타","처치"],["라인 용병","공격로 용병"],["평타는","일반 공격은"],["평타로","일반 공격으로"],["평타","일반 공격"],["건물","구조물"],["둔화","감속"],["(속박)","(이동 불가)"],["기절·속박","기절·이동 불가"],["회복 구슬","재생의 구슬"],["자가 치유","자신 치유"],["비컨","신호기"],["공성 용병","공성 캠프"],["투사 용병","투사 캠프"],["해적 용병","금화 캠프"],["지원 용병","지원 캠프"],["시간 흐름은","시간 경과는"],["시간 흐름을","시간 경과를"],["시간 흐름","시간 경과"],["CC ","군중 제어 "]],
  KX={"골렘":"무덤 골렘","로봇":"트리글라브 수호자"},ko=s=>typeof s!=="string"||!/[가-힣]/.test(s)?s:KX[s]||KW.reduce((x,[a,b])=>x.split(a).join(b),s),kd=x=>Array.isArray(x)?x.map(kd):x&&typeof x==="object"?Object.fromEntries(Object.entries(x).map(([k,v])=>[k,kd(v)])):ko(x);
 d.who=kd(o.who);if(d.events)d.events=kd(d.events);d.whoIcon=Object.fromEntries(Object.entries(d.whoIcon).map(([k,v])=>[ko(k),v]));
 o.sk.forEach(s=>{s[0]=ko(s[0]);if(/^\(|^[가-힣]/.test(s[5]||""))s[5]=ko(s[5])});o.heroes.forEach(h=>{for(const k in h.m)if(h.m[k].note)h.m[k].note=ko(h.m[k].note)});
 d.sk=o.sk.map(([n,t,ob,u,i,id,e])=>({n,e,t:!!t,o:!!ob,u:u||null,i:ic(i),id}));
 const RAWSK={VehicleDragonKnightBullRushDamage:["용기사 · 맹렬한 돌진","Dragon Knight · Savage Charge","abilitytalents/storm_ui_icon_dragonknight_savagecharge.png"],
  DragonFireBreathDamage:["용기사 · 화염 숨결","Dragon Knight · Flame Breath","abilitytalents/storm_ui_icon_dragonknight_flamebreath.png"],
  VehicleDragonDragonFireBreathNapalmDamage:["용기사 · 화염 숨결 (불길)","Dragon Knight · Flame Breath (burn)","abilitytalents/storm_ui_icon_dragonknight_flamebreath.png"],
  VehicleDragonKnightAttackDamage:["용기사 · 일반 공격","Dragon Knight · Basic attack","abilitytalents/storm_ui_icon_talent_autoattack_base.png"],
  ZagaraRoachAttackDamage:["감염된 강하 · 바퀴 일반 공격","Infested Drop · Roach attack","abilitytalents/storm_ui_icon_zagara_infesteddrop.png"],
  TassadarArchonSplashDamage:["집정관 · 일반 공격 (튀는 피해)","Archon · Basic attack (splash)","abilitytalents/storm_ui_icon_tassadar_archon.png"],
  TassadarArchonWeaponDamage:["집정관 · 일반 공격","Archon · Basic attack","abilitytalents/storm_ui_icon_tassadar_archon.png"],
  AnubarakShieldRefreshDummyDamage:["일반 공격","Basic attack","abilitytalents/storm_ui_icon_talent_autoattack_base.png"]};   // effects the game files give no name: shown by their raw id before (Dragon Knight, 2026-12-09)
 d.sk.forEach(s=>{const r=RAWSK[s.n];if(r){s.n=r[0];s.e=r[1];if(!s.i)s.i=r[2]}});
 d.heroes=o.heroes.map(h=>{const x=Object.assign({},h);x.icon=ic(h.icon);x.m={};
  for(const k in h.m){const v=Object.assign({},h.m[k]);v.rows=rows(v.r,v.c,v.j);if(v.raw)v.raw=rows(v.raw.r,v.raw.c);delete v.r;delete v.c;delete v.j;x.m[k]=v}
  x.deaths=h.deaths.map(z=>{const v=Object.assign({},z);v.rows=rows(v.r,v.c);delete v.r;delete v.c;return v});
  x.talents=h.talents.map(([lv,loop,id,name,i,ne])=>({lv,loop,id,name,ne,icon:ic(i)}));return x});
 d.icons=new Proxy({},{get:(_,k)=>typeof k==="string"&&k&&!k.startsWith("__")?ICON_BASE+k:undefined});
 return d}
async function openBytes(buf){
 let b=new Uint8Array(buf);
 if(b[0]===0x1f&&b[1]===0x8b){const s=new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"));b=new Uint8Array(await new Response(s).arrayBuffer())}
 D=decodeHsd(JSON.parse(new TextDecoder().decode(b)));
 gameHead();
 document.getElementById("empty").style.display="none";document.querySelector(".wrap").style.display="";
 start()}
// which code made this .hsd (D.cv = yyyymmddHHMM of the code pack) against the newest one: the exe writes its own into
// the page (DONUT_CODE), the site reads code/latest.json (2026-12-11)
function cvTxt(c){c=String(c||"");return c.length===12?`${c.slice(2,4)}.${c.slice(4,6)}.${c.slice(6,8)} ${c.slice(8,10)}:${c.slice(10)}`:tr("개발판","dev")}
let NEWCV=window.DONUT_CODE||0;
// the game-data pack that made it (D.gd = [build, made]) against the newest of that build (DONUT_PACKS):
// true = older, false = the newest, null = can't tell (made in development, or the build isn't listed)
function gdOld(){const g=D&&D.gd,P=window.DONUT_PACKS||{};if(D&&!g&&D.cv)return true;   // made before the record: can't be checked, count it as older
 if(!g||!g[1]||!P[g[0]])return null;return g[1]<P[g[0]]}
function cvOld(){return NEWCV&&D?(D.cv||0)<NEWCV:null}
function cvMark(){const t=document.getElementById("title");if(!t||!D)return;let e=document.getElementById("cvmark");if(!e){e=document.createElement("small");e.id="cvmark";e.className="ver";t.append(e)}
 const c=D.cv||0,old=NEWCV&&c<NEWCV,cur=NEWCV&&c>=NEWCV,g=D.gd,go=gdOld();
 const gdm=!g&&go?` · ${tr("게임 자료","game data")} <b style="color:#e8b64c" title="${tr("이 결과에는 게임 자료 판 기록이 없습니다. 프로그램을 켜면 다시 만들어지며 기록됩니다","This result has no game-data record. Opening the program remakes it with one")}">? ${tr("기록 없음","not recorded")}</b>`:g?` · ${tr("게임 자료","game data")} ${g[0]} ${g[1]?g[1].slice(2):tr("개발판","dev")}`+(go===false?` <b style="color:#4fd18b">✔ ${tr("최신","latest")}</b>`:go?` <b style="color:#e8b64c" title="${tr("프로그램을 켜면 게임 자료를 새로 받고 남겨 둔 경기를 다시 만듭니다","Opening the program gets the new game data and remakes kept games")}">⟳ ${tr("옛 자료","older")} (${tr("최신","latest")} ${window.DONUT_PACKS[g[0]].slice(2)})</b>`:""):"";
 e.innerHTML=`${tr("세부 통계","Stats code")} ${cvTxt(c)}`+(cur?` <b style="color:#4fd18b">✔ ${tr("최신","latest")}</b>`:old?` <b style="color:#e8b64c" title="${tr("프로그램을 켜면 남겨 둔 경기는 새 코드로 다시 만들어집니다","Opening the program remakes kept games with the new code")}">⟳ ${tr("옛 버전","older")} (${tr("최신","latest")} ${cvTxt(NEWCV)})</b>`:"")+gdm;
 if(!NEWCV&&window.DONUT_SITE&&!cvMark.f){cvMark.f=1;fetch("code/latest.json").then(r=>r.ok?r.json():null).then(j=>{if(j&&j.code){NEWCV=j.code;gameHead()}}).catch(()=>{})}}
function gameHead(){if(!D)return;document.title=D.replay+tr(" — 영웅별 통계"," — hero stats");document.getElementById("title").textContent=D.replay+tr(" — 영웅별 피해·치유"," — damage & healing by hero");if(D.ver)document.getElementById("title").insertAdjacentHTML("beforeend",`<small class="ver">${tr("히오스","HotS")} ${D.ver}</small>`);cvMark();
 const c=D.check||[null,""],mark=c[0]===true?"✔":c[0]===false?"⚠":"?",txt=(LANG==="en"&&c[2]?c[2]:c[1]||"").replace(/^신뢰도 (\d+)%/,(m,n)=>"오차율 "+(100-n)+"%").replace(/^Reliability (\d+)%/,(m,n)=>"Error rate "+(100-n)+"%");
 document.getElementById("checkbox").innerHTML=txt?`<div class="check ${c[0]===true?"ok":c[0]===false?"bad":"unk"}"><b>${mark}</b></div>`:"";if(txt)document.querySelector("#checkbox .check").append(txt);if(txt&&!D.quick){const r=document.createElement("div");r.className="rely";
 if(c[0]===false&&(cvOld()||gdOld())){   // made with an older code or game data: remake first, report only if it stays (2026-12-11)
  r.style.cssText="border:2px solid #e8b64c;background:#e8b64c1f;color:var(--text-primary);border-radius:8px;padding:10px 14px;margin:6px 0 10px;font-size:14px;line-height:1.6";
  r.innerHTML=tr(`<b style="color:#e8b64c;font-size:16px">옛 버전으로 만든 결과입니다</b><br>오차율이 높은 건 옛 ${cvOld()?"세부 통계 코드":""}${cvOld()&&gdOld()?"·":""}${gdOld()?"게임 자료":""} 때문일 수 있습니다. 프로그램(exe)을 다시 켜면 최신으로 새로 만들어집니다.<br>새로 만든 뒤에도(위쪽 버전이 모두 ✔ 최신) 오차율이 높으면 그때 신고해 주세요.`,
   `<b style="color:#e8b64c;font-size:16px">Made with an older version</b><br>The high error rate may come from the older ${cvOld()?"stats code":""}${cvOld()&&gdOld()?" and ":""}${gdOld()?"game data":""}. Opening the program (exe) again remakes it with the newest.<br>If the error rate is still high after that (every version above ✔ latest), please report it.`)}
 else if(c[0]===false){   // made with the newest code and game data and still played back differently: ask for a report (2026-12-09)
  const I="https://github.com/SIN0NIS/hots-scrap-replay-stats/issues";r.style.cssText="border:2px solid #e0484f;background:#e0484f1f;color:var(--text-primary);border-radius:8px;padding:10px 14px;margin:6px 0 10px;font-size:14px;line-height:1.6";
  r.innerHTML=tr(`<b style="color:#ff6b70;font-size:16px">버그 또는 자료 수집용 — 신고 부탁드립니다</b><br>최신 세부 통계 코드와 최신 게임 자료로 만들었는데도 이 경기는 실제 경기와 다르게 재생되었습니다. 매우 드문 경우로, 아래 값은 실제 경기가 아니라 재생된 경기 기준이라 크게 다를 수 있습니다.<br>원인을 찾고 재생 자료를 모으는 데 쓰입니다. <b>이 리플레이 파일(.StormReplay)과 이 .hsd 파일</b>을 <a href="${I}" target="_blank" rel="noopener">버그 신고(GitHub Issues)</a>에 올려 주세요.`,
   `<b style="color:#ff6b70;font-size:16px">Bug or data collection — please report it</b><br>Made with the newest stats code and game data, this game still played back differently from the real game. It is rare: the numbers below are from the game played back, not the real one, and can differ a lot.<br>Please attach <b>the replay file (.StormReplay) and this .hsd file</b> to a <a href="${I}" target="_blank" rel="noopener">bug report (GitHub Issues)</a>: it helps find the cause and collect playback data.`)}else r.textContent=tr("오차율 = 영웅마다 영웅 피해·받은 피해를 리플레이에 저장된 점수와 비교한 차이의 평균(0% = 똑같음). 통계에는 오차가 있을 수 있습니다: 기술 이름 일부는 빗나갈 수 있고, [보정 켬]의 나눔은 추정치입니다.","Error rate = how far each hero's hero damage and damage taken are, on average, from the scores saved in the replay (0% = identical). The stats can be off a little: some skill names may be wrong and the [Adjust on] split is an estimate.");document.getElementById("checkbox").append(r);const b=document.createElement("button");b.id="relb";b.textContent=tr("오차율 자세히 ▸","Error rate details ▸");b.onclick=relShow;r.append(" ",b)}}
// the empty page: how to open a file, where the program comes from (its release page, never a direct exe link), and
// the other way to view (the downloaded page <-> the site)
function emptyText(){const R="https://github.com/SIN0NIS/hots-scrap-replay-stats",S="https://hotscrap.com/donut/",
 a=(u,x)=>`<a href="${u}" target="_blank" rel="noopener">${x}</a>`;
 return tr("경기 파일(<b>.hsd</b>)을 이 창에 끌어다 놓거나 위의 <b>경기 파일 열기</b>를 누르세요.","Drop a game file (<b>.hsd</b>) on this window or press <b>Open game file</b> above.")
 +"<br>"+tr("파일은 "+a(R,"리플레이 세부 통계 프로그램")+"(Windows)이 만듭니다. 받기: "+a(R+"/releases/latest","Releases 페이지"),
  "The files are made by the "+a(R,"Replay Stats program")+" (Windows). Get it on the "+a(R+"/releases/latest","Releases page")+".")
 +'<div class="alt">'+(window.DONUT_SITE
  ?tr("이 화면은 받은 zip 안의 <b>세부 통계 보기.html</b> 로도 똑같이 열립니다(인터넷 없이).","The same viewer is in the downloaded zip as <b>세부 통계 보기.html</b> (works offline).")
   +"<br>"+tr('패치별로 리플레이에 어떤 효과가 몇 건 남는지: <a href="effects/">효과 통계</a>','Which effects replays record, per patch: <a href="effects/">Effect statistics</a> (Korean)')
  :tr("설치 없이 사이트에서도 열 수 있습니다(폰 포함): ","You can also open files on the site, nothing to install (phones too): ")+a(S,"hotscrap.com/donut"))+"</div>"}
// the loader's own words, again on a language switch
function loaderLang(){const t=(id,k,e)=>{const x=document.getElementById(id);if(x)x.textContent=tr(k,e)};
 t("pick","경기 파일 열기 (.hsd)","Open game file (.hsd)");t("fxgo","패치별 효과 통계","Effects per patch");t("hint","파일을 이 창에 끌어다 놓아도 됩니다","or drop a file on this window");
 const em=document.getElementById("empty");if(em)em.innerHTML=emptyText();
 const o=document.querySelector("#list option[value='']");if(o)o.textContent=tr("내 경기 목록…","My games…");
 if(D)gameHead();else document.getElementById("title").textContent=tr("리플레이 세부 통계","Replay Detailed Stats")}
async function openUrl(u){try{const r=await fetch(u);if(!r.ok)throw new Error(r.status);await openBytes(await r.arrayBuffer())}catch(e){alert(tr("파일을 열지 못했습니다: ","Could not open the file: ")+e.message)}}
function openFile(f){f.arrayBuffer().then(openBytes).catch(e=>alert(tr("파일을 열지 못했습니다: ","Could not open the file: ")+e.message))}
(function(){
 const root=document.querySelector(".viz-root"),bar=document.createElement("div");bar.id="loadbar";
 bar.innerHTML='<button id="pick">경기 파일 열기 (.hsd)</button><input type="file" id="fileIn" hidden><select id="list" hidden></select><span id="hint">파일을 이 창에 끌어다 놓아도 됩니다</span>';
 // the site: the per-patch effect statistics stay one click away, a game open or not
 if(window.DONUT_SITE){const f=document.createElement("button");f.id="fxgo";f.onclick=()=>{location.href="effects/"};bar.querySelector("#pick").after(f)}
 root.insertBefore(bar,root.firstChild);
 const em=document.createElement("div");em.id="empty";em.innerHTML=emptyText();
 document.querySelector(".wrap").before(em);
 if(!D)document.querySelector(".wrap").style.display="none";
 loaderLang();
 const fi=document.getElementById("fileIn");if(!matchMedia("(pointer:coarse)").matches)fi.accept=".hsd";   // phones grey out an unknown extension
 document.getElementById("pick").onclick=()=>fi.click();fi.onchange=()=>fi.files[0]&&openFile(fi.files[0]);
 addEventListener("dragover",e=>{e.preventDefault();document.body.classList.add("drag")});
 addEventListener("dragleave",e=>{if(!e.relatedTarget)document.body.classList.remove("drag")});
 addEventListener("drop",e=>{e.preventDefault();document.body.classList.remove("drag");const f=e.dataTransfer.files[0];if(f)openFile(f)});
 const q=new URLSearchParams(location.search);
 // served by the program: the results folder's list, newest first
 if(!window.DONUT_SITE)fetch("list.json").then(r=>r.ok?r.json():null).then(L=>{if(!L||!L.length)return;const s=document.getElementById("list");s.hidden=false;
  s.innerHTML='<option value="">'+tr("내 경기 목록…","My games…")+'</option>'+L.map(x=>`<option value="${encodeURIComponent(x.name)}">${x.date}  ${x.name.replace(/\.hsd$/,"")}</option>`).join("");
  s.onchange=()=>{if(s.value)openUrl("files/"+s.value)}}).catch(()=>{});
 if(q.get("f"))openUrl(q.get("f"));
 // the program opens a result on the site: ?src = its own local server (127.0.0.1, this PC only). If the browser
 // won't let the site read it (blocked / not allowed), the same file opens in the program's local copy of this page.
 const src=q.get("src")||"",m=src.match(/^http:\/\/127\.0\.0\.1:(\d{2,5})\/files\/([^\/?#]+\.hsd)$/);
 if(window.DONUT_SITE&&m){const local=`http://127.0.0.1:${m[1]}/?lang=${LANG}&f=files/${m[2]}`,ac=new AbortController(),t=setTimeout(()=>ac.abort(),30000);
  fetch(src,{signal:ac.signal}).then(r=>{if(!r.ok)throw new Error(r.status);return r.arrayBuffer()}).then(b=>{clearTimeout(t);history.replaceState(null,"",location.pathname);return openBytes(b)})
   .catch(()=>location.replace(local))}
})();
</script>"""


def _packs_js():
    """the newest game-data pack of each build (packs_made.json, written into the code pack by make_dist; in
    development: the packs folder) -> window.DONUT_PACKS"""
    f = HERE / "packs_made.json"
    try:
        made = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if not made:
            import gzip as _gz, re as _re
            for p in sorted((HERE / "packs").glob("*.pack.gz")):
                with _gz.open(p) as g:
                    m = _re.search(rb'"made":\s*"([^"]+)"', g.read(4000))
                if m:
                    made[p.name.split(".")[0]] = m.group(1).decode()
    except Exception:
        made = {}
    return f"<script>window.DONUT_PACKS={json.dumps(made)};</script>" if made else ""


def viewer_html():
    import make_donut as MD
    why = {k: {"t": t, "why": w, "how": h} for k, (t, w, h) in MD.WHY.items()}
    code = int(os.environ.get("HOTSDONUT_CODE") or 0)
    return (MD.PAGE.replace("__TITLE__", "리플레이 세부 통계").replace("__CHECK__", "").replace("__DATA__", "null").replace("__COVALL__", MD.cov_all_json())
            .replace("__LOADER__", (f"<script>window.DONUT_CODE={code};</script>" if code else "") + _packs_js() + LOADER.replace("__ICON_BASE__", ICON_BASE)
                     .replace("__WHY__", json.dumps(why, ensure_ascii=False))
                     .replace("__WHYE__", json.dumps({k: {"t": t, "why": w, "how": h} for k, (t, w, h) in MD.WHY_EN.items()}, ensure_ascii=False))))


def write_viewer(path):
    path = pathlib.Path(path)
    path.write_text(viewer_html(), encoding="utf-8")
    return path


# --- local server: the viewer at /, the results folder's .hsd files at /files/<name>, their list at /list.json
class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, results=None, **k):
        self.results = results
        super().__init__(*a, directory=str(results), **k)

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        if path in ("/", "/index.html"):
            return self._send(viewer_html().encode("utf-8"), "text/html; charset=utf-8")
        if path == "/list.json":
            import time
            files = sorted(self.results.glob("*.hsd"), key=lambda f: -f.stat().st_mtime)
            L = [{"name": f.name, "date": time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime))} for f in files]
            return self._send(json.dumps(L, ensure_ascii=False).encode("utf-8"), "application/json")
        if path.startswith("/files/"):
            f = (self.results / path[7:]).resolve()
            if f.parent == self.results.resolve() and f.suffix == ".hsd" and f.exists():
                return self._send(f.read_bytes(), "application/octet-stream")
        self.send_error(404)

    SITES = ("https://hotscrap.com", "http://localhost:8801", "http://localhost:8832", "http://localhost:8833", "http://localhost:8834")

    def _cors(self):
        o = self.headers.get("Origin")
        if o in self.SITES:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Methods", "GET")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, body, ctype):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def serve(results, port=0):
    """start the viewer server on 127.0.0.1 (a free port) in the background; returns its base url"""
    results = pathlib.Path(results)
    results.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(_Handler, results=results))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/"


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "viewer":
        print(write_viewer(sys.argv[2]))
    elif sys.argv[1] == "serve":
        import time
        print(serve(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0))
        while True:
            time.sleep(3600)
    else:                                     # save <session> <meta> <out_dir>
        print(save(*sys.argv[2:5]))
