# 리플레이 세부 통계 (HotSDonut.exe): 히오스를 켜고(로그인) 이 창에서 리플레이를 고르면
#   1) 원본은 그대로 두고 통계용 사본(full: 모든 유닛이 피해 기록을, 영웅은 치유 기록도 끝까지 남김)을 만들고
#   2) 실행 중인 게임에서 그 사본을 열고 (배속은 게임에서 직접)
#   3) 재생하는 동안 게임이 10초마다 쓰는 저장 지점(TempKeyFrameP1)을 모두 읽어 기록을 합치고
#   4) 끝까지 재생되면 경기 파일(<리플레이>.hsd, hsd.py)을 만들고 보기 화면에 엽니다(hotscrap.com/donut 이 이 프로그램의
#      로컬 서버에서 파일을 읽음, 사이트가 안 되면 프로그램 안의 같은 보기 화면).
# 게임 자료: 개발 PC 는 추출 원본, 배포판은 packs/<빌드>.pack.gz (gamedata.py). 새 패치는 묶음이 있어야 함.
# 개발 PC 에서만: 패치가 바뀌어 효과 번호표가 없으면 [번호표 만들기] (allfx 사본을 1분쯤 재생).
#   pythonw donut_app.py
import os, sys, time, json, ctypes, pickle, pathlib, threading, traceback, datetime, webbrowser, urllib.parse
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import effect_history as EH       # noqa: E402
import kf_pos as KP               # noqa: E402  (hero positions from the same keyframes)
import dth_script as DS           # noqa: E402  (death history)
import pos_script as PS           # noqa: E402  (hero positions every 2 game loops, "fullpos" copies)
import kf_score as KS             # noqa: E402  (per-player game scores every keyframe: the 10 s check)
import gamedata as GD             # noqa: E402

FROZEN = getattr(sys, "frozen", False)
APP_DIR = pathlib.Path(sys.executable).parent if FROZEN else HERE.parent
SRC = pathlib.Path(os.environ["TEMP"]) / "Heroes of the Storm" / "TempKeyFrameP1"
KF = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "kf"
OUT_DIR = APP_DIR / "통계 결과"
SKIP = ("(통계", "(변환")
VIEWER = "세부 통계 보기.html"
SETTINGS = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "donut_settings.json"
LANG = "ko"


def L(ko, en):
    """the text in the chosen language"""
    return en if LANG == "en" else ko


def settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(**kw):
    s = settings()
    s.update(kw)
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s), encoding="utf-8")


def windows_lang():
    try:
        return "ko" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x12 else "en"
    except Exception:
        return "ko"


def ask_lang(root, current, fixed):
    """the language picker: Korean / English, and "always start in this language" (no picker next time)"""
    win = tk.Toplevel(root)
    win.title("언어 / Language")
    win.resizable(False, False)
    if root.winfo_viewable():           # a window tied to a hidden root is hidden too (the first start)
        win.transient(root)
    win.attributes("-topmost", True)
    out = {"lang": None}
    keep = tk.BooleanVar(value=fixed)
    f = ttk.Frame(win, padding=16)
    f.pack()
    ttk.Label(f, text="언어를 고르세요  /  Choose a language", font=("Malgun Gothic", 11)).pack(pady=(0, 10))
    row = ttk.Frame(f)
    row.pack()

    def pick(v):
        out["lang"] = v
        win.destroy()
    for v, t in (("ko", "한국어"), ("en", "English")):
        b = ttk.Button(row, text=t, width=14, command=lambda v=v: pick(v))
        b.pack(side="left", padx=6, ipady=6)
        if v == current:
            b.focus_set()
    ttk.Checkbutton(f, text="다음부터 이 언어로만 시작  /  Always start in this language", variable=keep).pack(pady=(12, 0))
    ttk.Label(f, style="Muted.TLabel", text="나중에 [언어 / Language] 버튼으로 바꿀 수 있습니다  /  Change it later with the [언어 / Language] button").pack(pady=(4, 0))
    win.protocol("WM_DELETE_WINDOW", lambda: pick(current))
    win.grab_set()
    root.wait_window(win)
    return out["lang"] or current, keep.get()


def title():
    v = os.environ.get("HOTSDONUT_EXE")
    return L("리플레이 세부 통계", "Replay Detailed Stats") + (f"  v{v}" if v and v != "0" else "")


def documents():
    """the user's Documents folder (moved / OneDrive ones too)"""
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
    return pathlib.Path(buf.value)


REGION = {"1": "NA", "2": "EU", "3": "KR", "5": "CN", "98": "PTR"}


def accounts():
    """[(key "<account id>/<region-Hero-realm-toon>", [(mtime, replay) newest first])], the latest played first. One
    Accounts/<id> folder is one Battle.net account; each region's toon folder keeps its own replays."""
    acc = documents() / "Heroes of the Storm" / "Accounts"
    groups = {}
    for p in acc.glob("*/*/Replays/Multiplayer/**/*.StormReplay"):
        if not any(s in p.name for s in SKIP):
            groups.setdefault("/".join(p.relative_to(acc).parts[:2]), []).append((p.stat().st_mtime, p))
    for v in groups.values():
        v.sort(key=lambda t: -t[0])
    return sorted(groups.items(), key=lambda kv: -kv[1][0][0])


def account_name(key, replay):
    """the player's BattleTag (name#1234) from his own replay: his name in replay.details (the toon folder's number is
    his toon id), the #number from the lobby file (replay.server.battlelobby keeps "name#1234"); kept in the settings"""
    names = settings().get("acc_tags", {})
    if key in names:
        return names[key]
    name = ""
    try:
        import re, timeline as T
        reg, _, _, tid = key.split("/")[1].split("-")
        arc = T.mpyq.MPQArchive(str(replay))
        det = T.protocol.decode_replay_details(arc.read_file("replay.details"))
        nm = next((pl["m_name"] for pl in det["m_playerList"]
                   if pl["m_toon"]["m_id"] == int(tid) and pl["m_toon"]["m_region"] == int(reg)), b"")
        if nm:
            name = nm.decode("utf-8", "replace")
            tags = re.findall(re.escape(nm) + rb"#(\d{3,6})", arc.read_file("replay.server.battlelobby") or b"")
            if tags:
                name += "#" + max(set(tags), key=tags.count).decode()
    except Exception:
        pass
    if name:
        names[key] = name
        save_settings(acc_tags=names)
    return name


def account_numbers(keys):
    """account key -> its number (계정1번 ...): fixed once given (kept in the settings), new accounts take the next"""
    order = settings().get("acc_order", [])
    new = [k for k in keys if k not in order]
    if new:
        order += new
        save_settings(acc_order=order)
    return {k: i + 1 for i, k in enumerate(order)}


def account_title(key, n):
    """the user's own name for the account, else 계정N번; the toon number (unique id) after it"""
    toon = key.split("/")[1]
    reg, tid = toon.split("-")[0], toon.split("-")[-1]
    alias = settings().get("acc_alias", {}).get(key) or L(f"계정{n}", f"Account {n}")
    return f"{alias}  ({tid}{'' if reg == '3' else ' ' + REGION.get(reg, reg)})"


def account_info(key, items):
    name = account_name(key, items[0][1]) or "?"
    last = time.strftime("%y-%m-%d", time.localtime(items[0][0]))
    return L(f"{name} · {len(items)}판 · 마지막 {last}", f"{name} · {len(items)} games · last {last}")


INDEX = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "replay_index.json"


def load_index():
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_index(idx):
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, INDEX)


def replay_meta(key, replay):
    """what the replay list filters on, from replay.details: the map, the account's own hero and win, all heroes and
    player names (the account = the toon folder's region / toon id)"""
    import timeline as T
    reg, _, _, tid = key.split("/")[1].split("-") if key else ("0", "", "", "0")
    arc = T.mpyq.MPQArchive(str(replay))
    det = T.protocol.decode_replay_details(arc.read_file("replay.details"))
    try:
        v = T.protocol.decode_replay_header(arc.header["user_data_header"]["content"])["m_version"]
        ver, build = f"{v['m_major']}.{v['m_minor']}.{v['m_revision']}.{v['m_build']}", int(v["m_baseBuild"])
    except Exception:
        ver, build = "", 0
    s = lambda b: b.decode("utf-8", "replace") if isinstance(b, bytes) else str(b)
    pl = det["m_playerList"]
    me = next((x for x in pl if x["m_toon"]["m_id"] == int(tid) and x["m_toon"]["m_region"] == int(reg)), None)
    try:      # the game mode (50101 ARAM, 50031 brawl, None custom / try mode, 50001 quick match, 50091 storm league…)
        ini = T.protocol.decode_replay_initdata(arc.read_file("replay.initData"))
        amm = ini["m_syncLobbyState"]["m_gameDescription"]["m_gameOptions"].get("m_ammId")
    except Exception:
        amm = None
    return {"v": 4, "amm": amm, "ver": ver, "build": build, "map": s(det["m_title"]), "hero": s(me["m_hero"]) if me else "", "win": (me["m_result"] == 1) if me else None,
            "heroes": [s(x["m_hero"]) for x in pl], "names": [s(x["m_name"]) for x in pl],
            "teams": [x["m_teamId"] for x in pl], "myteam": me["m_teamId"] if me else None}


# the readme files next to an exe of 1.0.2 or older say random-hero (ARAM) games get quick stats only: a code pack
# can't replace them, so the lines are rewritten in place (the same text as make_dist.py's README / README_EN now)
README_FIX = {
    "읽어보기.txt": ("- 칼바람 나락·난투 리플레이는 간이 통계만 됩니다.",
                   "- [통계 만들기]는 일반 전장과 무작위 경기를 지원합니다. 난투 리플레이는 간이 통계만 됩니다.\n"
                   "- 통계에는 오차가 있을 수 있습니다. 결과 페이지 맨 위에 경기마다 오차율(영웅 피해·받은 피해를 리플레이에 저장된\n"
                   "  점수와 비교한 차이)가 나옵니다. ⚠(다르게 재생됨) 경기는 재생된 경기 기준 값이라 실제와 다를 수 있습니다.\n"
                   "- 무작위 경기는 고친 맵을 Battle.net 캐시 폴더에 새 파일로 잠깐 넣었다가 결과가 나오면 지웁니다(원래 파일은 그대로)."),
    "README (English).txt": ("- ARAM / brawl replays: quick stats only.",
                             "- [Make stats] supports normal maps and random-hero (ARAM) games; brawl replays get quick stats only.\n"
                             "- The stats can be off a little. The top of each result shows its error rate (hero damage and damage\n"
                             "  taken vs the scores saved in the replay). A ⚠ (played differently) game shows the replayed game,\n"
                             "  which may differ from the real one.\n"
                             "- For a random-hero game the edited map goes into the Battle.net cache folder as a new file for a while\n"
                             "  and is removed once the result is made (the original files stay as they are)."),
}


# code 202612061141 wrote that random-hero games don't split siege by skill: they do since 14 (walls / gates only left out)
README_DROP = {"읽어보기.txt": "  무작위 경기는 미니언·건물 피해를 기술별로 나누지 않습니다.",
               "README (English).txt": " Random-hero games don't split minion / structure damage by skill."}


def readme_fix():
    for name, (old, new) in README_FIX.items():
        f = APP_DIR / name
        try:
            t = f.read_bytes().decode("utf-8-sig")
            nl = "\r\n" if "\r\n" in t else "\n"
            u = t.replace(old, new.replace("\n", nl))
            drop = README_DROP[name]
            u = u.replace(nl + drop + nl, nl) if name == "읽어보기.txt" else u.replace(drop, "")
            if u != t:
                f.write_bytes(u.encode("utf-8-sig"))
        except OSError:
            pass


_CV = {}


def code_of(f):
    """the code pack (yyyymmddHHMM) that made a .hsd (its "cv"; 0 = made in development / before codes); cached by
    the file's time so the list needs no second read"""
    f = pathlib.Path(f)
    try:
        key = (f.name, f.stat().st_mtime_ns)
        if key not in _CV:
            import gzip, re
            with gzip.open(f) as g:            # "cv" sits at the start of the .hsd's JSON: no need to read it all
                m = re.search(rb'"cv":(\d+)', g.read(200))
            _CV[key] = int(m.group(1)) if m else 0
        return _CV[key]
    except Exception:
        return 0


def code_txt(cv):
    c = str(cv or "")
    return f"{c[2:4]}.{c[4:6]}.{c[6:8]} {c[8:10]}:{c[10:]}" if len(c) == 12 else L("개발판", "dev")


def kind_of(f):
    return "quick" if pathlib.Path(f).stem.endswith("(간이)") else "full"


def result_of(replay):
    """the game's result file if it was made: full stats first, else quick stats"""
    stem = pathlib.Path(replay).stem
    for f in (OUT_DIR / f"{stem}.hsd", OUT_DIR / f"{stem} (간이).hsd"):
        if f.exists():
            return f
    return None


def build_of(replay):
    """the replay's base build (the game patch), from its header"""
    import timeline as T
    arc = T.mpyq.MPQArchive(str(replay))
    return int(T.protocol.decode_replay_header(arc.header["user_data_header"]["content"])["m_version"]["m_baseBuild"])


def table_ready(build):
    """(ready, missing): the effect number table for this build (an allfx playback leaves ~1200 anchors)"""
    if not GD.has(build):
        return False, [L(f"빌드 {build} 자료", f"build {build} data")]
    try:
        return len(GD.effect_tables(build)["anchors"]) >= 500, []
    except (OSError, ValueError, GD.MissingPack):
        return False, [L(f"빌드 {build} 자료", f"build {build} data")]


class Collector:
    """Merges the effect history of every keyframe the game writes from now on (one playback)."""

    def __init__(self, on_loop):
        self.on_loop, self.stop = on_loop, threading.Event()
        self.session = KF / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.seen, self.done, self.last = {}, {}, -1
        self.pos = {}                                   # keyframe loop -> player units (kf_pos)
        self.loops = {}                                 # per-loop position blocks (pos_script, "fullpos")
        self.dth = {}                                   # death history entries (dth_script)
        self.scores = {}                                # keyframe loop -> per-player game scores (kf_score)
        self.units = {}                                 # keyframe loop -> every unit's place (minion_track.kf_units)
        KS.reset()
        self.started = time.time()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        self.session.mkdir(parents=True, exist_ok=True)
        while not self.stop.is_set():
            try:
                files = sorted(SRC.glob("*Sync")) if SRC.exists() else []
                new = []
                for f in files:
                    m = f.stat().st_mtime
                    if m >= self.started - 2 and self.done.get(f.name) != m:
                        new.append((f, m))
                if new:
                    time.sleep(1.0)                      # let the game finish writing the newest
                    for f, m in new:
                        data = f.read_bytes()
                        EH.merge(self.seen, EH.parse(data))
                        try:                         # positions: never in the way of the stats
                            KP.add(self.pos, f.name[:10], data)
                            PS.add(self.loops, data)
                            DS.add(self.dth, data)
                        except Exception:
                            traceback.print_exc()
                        try:                         # minions / mercenaries on the 2D view (2026-12-11)
                            import minion_track as MT
                            self.units[int(f.name[:10])] = MT.kf_units(data)
                        except Exception:
                            traceback.print_exc()
                        try:
                            KS.add(self.scores, f.name[:10], data)
                        except Exception:
                            traceback.print_exc()
                        self.done[f.name] = m
                        self.last = max(self.last, int(f.name[:10]))
                    self.save()
                    self.on_loop(self.last)
            except (OSError, ValueError):
                pass
            self.stop.wait(2.0)

    def save(self):
        tmp = self.session / "records.pkl.tmp"
        tmp.write_bytes(pickle.dumps(EH.flatten(self.seen)))
        os.replace(tmp, self.session / "records.pkl")
        (self.session / "loop.txt").write_text(str(self.last))
        try:
            KP.save(self.pos, self.session)
            if self.loops:
                PS.save(self.loops, self.session)
            if self.dth:
                DS.save(self.dth, self.session)
            if self.scores:
                KS.save(self.scores, self.session)
            if self.units:
                import minion_track as MT
                MT.kf_save(self.units, self.session)
        except Exception:
            traceback.print_exc()


# --- look (stdlib ttk only: the exe needs no new package): the site's colours (hotscrap.com/donut, make_donut PAGE
# --surface / --tab / --pu ...), dark by default with a light one beside it; Malgun Gothic, 4/8 px spacing, striped lists
UI_FONT = "Malgun Gothic"
THEMES = {
    "dark": dict(bg="#14122b", card="#1d1a45", field="#221f44", odd="#29264f", head="#2a2660", border="#4a46a0",
                 fg="#eef0ff", muted="#a3a6cf", sel="#3b3590", selb="#9b95ff", accent="#3b3590", accent_on="#4a43b0",
                 ok="#4fd18b", quick="#ffd27a", bad="#ff6b6b", link="#8fd0ff", dis="#6b6b8b", title="#ffffff"),
    "light": dict(bg="#f4f5fa", card="#ffffff", field="#ffffff", odd="#f1f2f9", head="#e8eaf4", border="#c9cde0",
                  fg="#1b1d2e", muted="#585d75", sel="#6a4fc8", selb="#6a4fc8", accent="#6a4fc8", accent_on="#5a3fb8",
                  ok="#1a7a43", quick="#a85f00", bad="#c62828", link="#1f6fb8", dis="#a0a3b8", title="#1b1d2e"),
}
PAL = THEMES["dark"]
MUTED, OK_FG, QUICK_FG, LINK_FG, BAD_FG, ODD_BG = (PAL[k] for k in ("muted", "ok", "quick", "link", "bad", "odd"))


def dpi_aware():
    """sharp text on a scaled (125 / 150 %) screen; Tk then sizes its fonts by the real DPI"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def mins(sec, en=False):
    m = max(1, round(sec / 60))
    if en:
        return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
    return f"{m // 60}시간 {m % 60}분" if m >= 60 else f"{m}분"


def theme_name():
    t = settings().get("theme")
    return t if t in THEMES else "dark"


def style_ui(root):
    """every ttk style from the theme in the settings (again after [다크/라이트]: the widgets made after it follow)"""
    global PAL, MUTED, OK_FG, QUICK_FG, LINK_FG, BAD_FG, ODD_BG
    from tkinter import font as tkfont
    PAL = p = THEMES[theme_name()]
    MUTED, OK_FG, QUICK_FG, LINK_FG, BAD_FG, ODD_BG = (p[k] for k in ("muted", "ok", "quick", "link", "bad", "odd"))
    for n, size, w in (("TkDefaultFont", 10, "normal"), ("TkTextFont", 10, "normal"), ("TkMenuFont", 10, "normal"),
                       ("TkHeadingFont", 10, "bold"), ("TkCaptionFont", 10, "bold"), ("TkTooltipFont", 9, "normal")):
        try:
            tkfont.nametofont(n).configure(family=UI_FONT, size=size, weight=w)
        except tk.TclError:
            pass
    st = ttk.Style(root)
    st.theme_use("clam")              # the one built-in theme whose colours can all be set
    lh = tkfont.nametofont("TkDefaultFont").metrics("linespace")
    st.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"], bordercolor=p["border"],
                 lightcolor=p["card"], darkcolor=p["card"], troughcolor=p["field"], selectbackground=p["sel"],
                 selectforeground="#ffffff", insertcolor=p["fg"], arrowcolor=p["fg"], focuscolor=p["selb"], font=(UI_FONT, 10))
    st.map(".", foreground=[("disabled", p["dis"])])
    st.configure("TButton", background=p["card"], bordercolor=p["border"], padding=(10, 4), focusthickness=1)
    st.map("TButton", background=[("disabled", p["bg"]), ("pressed", p["sel"]), ("active", p["head"])],
           bordercolor=[("disabled", p["head"]), ("active", p["selb"])], foreground=[("disabled", p["dis"])])
    st.configure("Big.TButton", padding=(12, 6))
    st.configure("Accent.TButton", background=p["accent"], foreground="#ffffff", bordercolor=p["selb"],
                 font=(UI_FONT, 10, "bold"), padding=(14, 6))
    st.map("Accent.TButton", background=[("disabled", p["card"]), ("pressed", p["accent_on"]), ("active", p["accent_on"])],
           foreground=[("disabled", p["dis"])], bordercolor=[("disabled", p["head"])])
    st.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["fg"],
                 bordercolor=p["border"], rowheight=int(lh * 1.7))
    st.map("Treeview", background=[("selected", p["sel"])], foreground=[("selected", "#ffffff")])
    st.configure("Treeview.Heading", background=p["head"], foreground=p["fg"], bordercolor=p["border"],
                 font=(UI_FONT, 10, "bold"), padding=(6, 4), relief="flat")
    st.map("Treeview.Heading", background=[("active", p["sel"])])
    st.configure("TEntry", fieldbackground=p["field"], foreground=p["fg"], bordercolor=p["border"], padding=(4, 3))
    st.map("TEntry", bordercolor=[("focus", p["selb"])])
    st.configure("TCombobox", fieldbackground=p["field"], background=p["card"], foreground=p["fg"], arrowcolor=p["fg"],
                 bordercolor=p["border"], padding=(4, 2))
    st.map("TCombobox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["fg"])],
           selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["fg"])],
           bordercolor=[("focus", p["selb"])], background=[("active", p["head"])])
    st.configure("TCheckbutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"],
                 indicatorforeground=p["fg"])
    st.map("TCheckbutton", background=[("active", p["bg"])])
    for o in ("Horizontal.TProgressbar", "TProgressbar"):
        st.configure(o, background=p["selb"], troughcolor=p["field"], bordercolor=p["border"],
                     lightcolor=p["selb"], darkcolor=p["selb"])
    st.configure("Vertical.TScrollbar", background=p["card"], troughcolor=p["bg"], bordercolor=p["bg"], arrowcolor=p["muted"])
    st.map("Vertical.TScrollbar", background=[("active", p["head"])])
    st.configure("TPanedwindow", background=p["bg"])
    st.configure("Sash", sashthickness=8, gripcount=0, background=p["bg"], lightcolor=p["bg"], bordercolor=p["bg"])
    st.configure("TSeparator", background=p["border"])
    st.configure("H.TLabel", font=(UI_FONT, 11, "bold"), foreground=p["title"])
    st.configure("Title.TLabel", font=(UI_FONT, 15, "bold"), foreground=p["title"])
    st.configure("Muted.TLabel", foreground=p["muted"])
    st.configure("Link.TLabel", foreground=p["link"])
    st.configure("Card.TFrame", background=p["card"], bordercolor=p["border"], relief="solid", borderwidth=1)
    st.configure("Status.TLabel", font=(UI_FONT, 10), background=p["card"])
    st.configure("CardMuted.TLabel", background=p["card"], foreground=p["muted"])
    st.configure("CardBig.TLabel", background=p["card"], foreground=p["title"], font=(UI_FONT, 13, "bold"))
    st.configure("CardOk.TLabel", background=p["card"], foreground=p["ok"], font=(UI_FONT, 10, "bold"))
    st.configure("Card.TLabel", background=p["card"], foreground=p["fg"])
    root.configure(bg=p["bg"])
    for k, v in (("*Toplevel.background", p["bg"]), ("*Menu.background", p["card"]), ("*Menu.foreground", p["fg"]),
                 ("*Menu.activeBackground", p["sel"]), ("*Menu.activeForeground", "#ffffff"),
                 ("*TCombobox*Listbox.background", p["field"]), ("*TCombobox*Listbox.foreground", p["fg"]),
                 ("*TCombobox*Listbox.selectBackground", p["sel"]), ("*TCombobox*Listbox.selectForeground", "#ffffff"),
                 ("*Button.background", p["card"]), ("*Button.foreground", p["fg"]), ("*Button.activeBackground", p["head"]),
                 ("*Button.activeForeground", p["fg"]), ("*Canvas.background", p["bg"])):
        root.option_add(k, v)
    return st


def stripe(t, parent=""):
    """light zebra rows over what is visible (open folders only), the other tags kept"""
    n = 0

    def walk(p):
        nonlocal n
        for i in t.get_children(p):
            tg = tuple(x for x in t.item(i, "tags") if x != "odd")
            t.item(i, tags=tg + (("odd",) if n % 2 else ()))
            n += 1
            if t.item(i, "open"):
                walk(i)
    walk(parent)


_DROP_KEEP = []       # the window procedures handed to Windows: never freed while the program runs


def accept_drop(win, put):
    """files / folders dropped from Explorer on a Tk window -> put([paths]). The window procedure only notes the names
    (no Tk call is safe inside it); a Tk timer hands them over"""
    from ctypes import wintypes as W
    u32, sh = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    u32.SetWindowLongPtrW.argtypes, u32.SetWindowLongPtrW.restype = [W.HWND, ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p
    u32.CallWindowProcW.argtypes = [ctypes.c_void_p, W.HWND, W.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    u32.CallWindowProcW.restype = ctypes.c_ssize_t
    sh.DragAcceptFiles.argtypes = [W.HWND, W.BOOL]
    sh.DragQueryFileW.argtypes = [ctypes.c_void_p, W.UINT, ctypes.c_wchar_p, W.UINT]
    sh.DragFinish.argtypes = [ctypes.c_void_p]
    win.update_idletasks()
    hwnd, got, old = int(win.wm_frame(), 16), [], [None]

    def proc(h, msg, wp, lp):
        if msg == 0x0233:                  # WM_DROPFILES
            try:
                for i in range(sh.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)):
                    b = ctypes.create_unicode_buffer(sh.DragQueryFileW(wp, i, None, 0) + 1)
                    sh.DragQueryFileW(wp, i, b, len(b))
                    got.append(b.value)
            finally:
                sh.DragFinish(wp)
            return 0
        return u32.CallWindowProcW(old[0], h, msg, wp, lp)

    cb = proc_t(proc)
    _DROP_KEEP.append((cb, old))
    for m in (0x0233, 0x0049):             # run as administrator: Explorer may still drop here
        u32.ChangeWindowMessageFilterEx(W.HWND(hwnd), m, 1, None)
    u32.GetWindowLongPtrW.argtypes, u32.GetWindowLongPtrW.restype = [W.HWND, ctypes.c_int], ctypes.c_void_p
    old[0] = u32.GetWindowLongPtrW(hwnd, -4)
    u32.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))
    sh.DragAcceptFiles(hwnd, True)

    def poll():
        if not win.winfo_exists():
            return
        if got:
            ps = [pathlib.Path(x) for x in got]
            got.clear()
            put(ps)
        win.after(150, poll)
    win.after(150, poll)


class App:
    def __init__(self, root):
        self.root, self.job = root, None
        self.server = None
        k = max(1.0, root.winfo_fpixels("1i") / 96)     # a scaled screen (125 / 150 %): bigger in pixels too
        root.geometry(f"{min(int(1320 * k), root.winfo_screenwidth() - 60)}x{min(int(820 * k), root.winfo_screenheight() - 90)}")   # roomy, never past the screen
        root.minsize(min(int(980 * k), root.winfo_screenwidth() - 60), min(int(620 * k), root.winfo_screenheight() - 90))
        self.status = tk.StringVar()
        self.accs = accounts()
        self.nums = account_numbers([k for k, _ in self.accs])
        self.picked = []                  # files from [Pick a file…], in their own folder on top
        self.paths, self.filled = {}, set()   # tree row -> replay; accounts whose replays are listed already
        s = settings()
        keys = [k for k, _ in self.accs]
        # the account opened last, else the one played last
        self.acc = s.get("account") if s.get("account") in keys else (keys[0] if keys else "")
        self.idx = load_index()
        self.q, self.f_map, self.f_hero, self.f_when = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.f_scope, self.f_patch, self.f_kind = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.f_order = tk.StringVar()
        self._after = None
        self.closing = False
        self.ui()
        try:
            SHOW_REQ.unlink()
        except OSError:
            pass
        root.after(1000, self.show_req_poll)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.drop_on(root)
        threading.Thread(target=self.renew, daemon=True).start()
        threading.Thread(target=self.index_all, daemon=True).start()
        threading.Thread(target=self.cache_back, args=(False,), daemon=True).start()   # a random-hero map left in the cache
        threading.Thread(target=self.copy_back, daemon=True).start()   # stats copies left from before
        threading.Thread(target=leftovers_clean, daemon=True).start()  # records / metas / maps left from before

    def renew(self):
        """after the program's code was renewed (launcher.py): the kept games' stats made again with it, and the
        viewer page next to the exe written again"""
        code = int(os.environ.get("HOTSDONUT_CODE") or 0)
        if not FROZEN or not code:
            return
        import hsd
        if settings().get("viewer_code") != code:
            try:
                hsd.write_viewer(APP_DIR / VIEWER)
                old = APP_DIR / "도넛 통계 보기.html"      # the page's old name (same page)
                if old.exists():
                    old.unlink()
                readme_fix()
                save_settings(viewer_code=code)
            except Exception:
                pass
        todo = hsd.stale(OUT_DIR, code)
        done = 0
        for d in todo:
            if self.job:                  # a playback started: leave the rest for the next start
                break
            try:
                hsd.rebuild(d, OUT_DIR)
                done += 1
            except Exception:
                traceback.print_exc()
        try:     # older games: structures / camps / objectives from their replays
            reps = {r.stem: r for _, items in accounts() for _, r in items}
            if hsd.add_events(OUT_DIR, reps, stop=lambda: bool(self.job)):
                self.root.after(0, self.refresh)
        except Exception:
            traceback.print_exc()
        if done:
            self.root.after(0, self.refresh)
        if done and not self.job:
            self.say(L(f"새 계산 방식으로 지난 경기 {done}개를 다시 만들었습니다 (통계 결과 폴더)",
                       f"Remade {done} past game(s) with the new calculation (results folder)"))

    def index_all(self):
        """read every replay's details once (new / changed files only) for the filters; quietly, paused while a
        playback runs; the list and the filter choices follow as it goes"""
        todo = [(k, mt, p) for k, items in self.accs for mt, p in items
                if (self.idx.get(str(p)) or {}).get("t") != mt or (self.idx.get(str(p)) or {}).get("v") != 4]
        for n, (k, mt, p) in enumerate(todo, 1):
            while self.job:
                time.sleep(1)
            try:
                m = replay_meta(k, p)
            except Exception:
                m = {"v": 4, "amm": None, "ver": "", "build": 0, "map": "", "hero": "", "win": None, "heroes": [], "names": [], "teams": [], "myteam": None}
            m["t"] = mt
            self.idx[str(p)] = m
            if n % 200 == 0 or n == len(todo):
                try:
                    save_index(dict(self.idx))
                except OSError:
                    pass
                self.root.after(0, self.index_progress, n, len(todo))
            if n % 25 == 0:
                time.sleep(0.01)

    def index_progress(self, n, total):
        self.filter_choices()
        busy = self.job or getattr(self, "auto_stop", None)
        if n == total:
            self.fill()
            if not busy:
                self.status.set(L(f"리플레이 {total}개 정보를 읽었습니다 (맵·영웅 거르기 준비됨)",
                                  f"Read {total} replays (map / hero filters ready)"))
        elif not busy:
            self.status.set(L(f"리플레이 정보 읽는 중… {n}/{total}", f"Reading replays… {n}/{total}"))

    # --- the filters above the replay list: a search box, map, my hero, period
    ALL_MAP, ALL_HERO = ("전체 맵", "All maps"), ("영웅 전체", "All heroes")
    # the kind of battleground: normal ones and random-hero (ARAM) games take [Make stats]; brawl / custom / try mode only quick stats
    KIND = (("모든 전장", "All modes", ""), ("일반 전장", "Normal maps", "normal"), ("무작위", "Random heroes (ARAM)", "aram"),
            ("기타 (난투·연습 등)", "Other (brawl, custom, try)", "other"))
    SCOPE = (("내가 한", "Played by me", "me"), ("우리 팀", "My team", "ally"), ("상대 팀", "Enemy team", "enemy"), ("아무나", "Anyone", "any"))
    ORDER = (("계정별", "By account", "acc"), ("최신순", "Newest first", "new"), ("오래된 순", "Oldest first", "old"))
    WHEN = (("전체 기간", "All time", 0), ("오늘", "Today", 1), ("최근 7일", "Last 7 days", 7), ("최근 30일", "Last 30 days", 30))

    @staticmethod
    def kind_of_meta(m):
        if not m or m.get("v", 0) < 4:
            return ""                     # not read yet
        a = m.get("amm")
        return "aram" if a == 50101 else "other" if a in (None, 50031) else "normal"

    def kind(self):
        return next((k for ko, en, k in self.KIND if self.f_kind.get() in (ko, en)), "")

    def filter_choices(self):
        if not hasattr(self, "cb_map"):
            return
        live = [v for v in self.idx.values()]
        kd = self.kind()
        maps = sorted({v["map"] for v in live if v.get("map") and (not kd or self.kind_of_meta(v) == kd)})
        sc = self.scope()
        heroes = sorted({v["hero"] for v in live if v.get("hero")} if sc == "me" else
                        {h for v in live for h in (v.get("heroes") or []) if h})
        self.cb_map["values"] = [L(*self.ALL_MAP)] + maps
        self.hero_values = heroes
        vs, d = self.versions(), lambda t: time.strftime("%y-%m-%d", time.localtime(t))
        self.cb_patch["values"] = [L(*self.PATCH_ALL)] +             ([f"{L(*self.PATCH_NEW)} ({vs[0][0]})"] if vs else []) + ([f"{L(*self.PATCH_PREV)} ({vs[1][0]})"] if len(vs) > 1 else []) +             [L(f"{v}  ({d(a)}~{d(b)}, {n}판)", f"{v}  ({d(a)}~{d(b)}, {n} games)") for v, a, b, n in vs]

    def filtering(self):
        return bool(self.q.get().strip()) or self.f_map.get() not in ("",) + self.ALL_MAP or bool(self.kind()) or \
            self.f_hero.get() not in ("",) + self.ALL_HERO or self.days() != 0 or self.patch_of() is not None

    PATCH_ALL, PATCH_NEW, PATCH_PREV = ("전체 패치", "All patches"), ("최신 패치", "Latest patch"), ("그 전 패치", "Previous patch")

    def versions(self):
        """[(version, first played, last played, games)] newest build first"""
        got = {}
        for k, items in self.accs:
            for mt, p in items:
                m = self.idx.get(str(p)) or {}
                if m.get("ver"):
                    g = got.setdefault(m["ver"], [m.get("build", 0), mt, mt, 0])
                    g[1], g[2], g[3] = min(g[1], mt), max(g[2], mt), g[3] + 1
        return [(v, a, b, n) for v, (_, a, b, n) in sorted(got.items(), key=lambda kv: (-kv[1][0], kv[0]))]

    def patch_of(self):
        """the version picked: None = all"""
        s, vs = self.f_patch.get(), self.versions()
        if s.startswith(self.PATCH_NEW):
            return vs[0][0] if vs else None
        if s.startswith(self.PATCH_PREV):
            return vs[1][0] if len(vs) > 1 else None
        return s.split(" ")[0] if s and not s.startswith(self.PATCH_ALL) else None

    def scope(self):
        return next((k for ko, en, k in self.SCOPE if self.f_scope.get() in (ko, en)), "me")

    def hero_in(self, m, hr):
        sc, hs, ts, mt = self.scope(), m.get("heroes") or [], m.get("teams") or [], m.get("myteam")
        if sc == "me":
            return m.get("hero") == hr
        if sc == "any":
            return hr in hs
        return any(h == hr and i < len(ts) and mt is not None and (ts[i] == mt) == (sc == "ally") for i, h in enumerate(hs))

    def order(self):
        return next((k for ko, en, k in self.ORDER if self.f_order.get() in (ko, en)), "acc")

    def order_changed(self, *_):
        save_settings(order=self.order())
        self.fill()

    def days(self):
        return next((d for ko, en, d in self.WHEN if self.f_when.get() in (ko, en)), 0)

    def match(self, mt, p):
        d = self.days()
        if d:
            now = time.localtime()
            start = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1)) - (d - 1) * 86400
            if mt < start:
                return False
        m = self.idx.get(str(p)) or {}
        pv = self.patch_of()
        if pv and m.get("ver") != pv:
            return False
        kd = self.kind()
        if kd and self.kind_of_meta(m) != kd:
            return False
        mp, hr = self.f_map.get(), self.f_hero.get()
        if mp not in ("",) + self.ALL_MAP and (m.get("map") or "") != mp and not (not m and mp in p.stem):
            return False
        if hr not in ("",) + self.ALL_HERO and not self.hero_in(m, hr):
            return False
        q = self.q.get().strip().lower()
        if q:
            hay = " ".join([p.stem, m.get("map") or ""] + (m.get("heroes") or []) + (m.get("names") or [])).lower()
            if not all(w in hay for w in q.split()):
                return False
        return True

    def kind_changed(self):
        """the map list shows only that kind's maps; a picked map of another kind is let go"""
        self.filter_choices()
        if self.f_map.get() not in tuple(self.cb_map["values"]):
            self.f_map.set(L(*self.ALL_MAP))

    def refilter(self, *_):
        """[검색] / Enter: the list again with every condition set (picking alone does not search)"""
        if self._after:
            self.root.after_cancel(self._after)
        self._after = None
        self.fill()

    # --- hero picker: a grid of small portraits (pictures from the site once, then from this PC)
    PIC_URL = "https://hotscrap.com/cdn/images/"
    PIC_DIR = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "icons"

    def hero_pics(self):
        """{hero name (ko / en): portrait file} from the newest build's data on this PC"""
        if getattr(self, "_hero_pic", None) is not None:
            return self._hero_pic
        out = {}
        try:
            import make_view as MV
            bs = sorted({int(v.get("build") or 0) for v in self.idx.values()}, reverse=True)
            b = next((x for x in bs if x and GD.has(x)), None) or (GD.builds() or [None])[-1]
            if b:
                N, NE = GD.strings(b), {"strings": GD.strings(b, "en")["strings"]}
                for h in GD.herodata(b).values():
                    u = h.get("unitId")
                    pic = u and GD.hero_icon(b, u)
                    if pic:
                        out[MV.hero_name(N, u)] = pic
                        out[MV.hero_name(NE, u)] = pic
        except Exception:
            traceback.print_exc()
        self._hero_pic = out
        return out

    def pic_file(self, rel):
        """the portrait on this PC (downloaded once), or None"""
        f = self.PIC_DIR / rel
        if f.exists():
            return f
        try:
            if GD.mode() == "dev":
                import icons as IC
                if (IC.IMG / rel).exists():
                    return IC.IMG / rel
            import urllib.request
            req = urllib.request.Request(self.PIC_URL + rel, headers={"User-Agent": "HotSDonut"})
            data = urllib.request.urlopen(req, timeout=10).read()
            if data[:8] != b"\x89PNG\r\n\x1a\n":
                return None
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
            return f
        except Exception:
            return None

    def hero_label(self, *_):
        if hasattr(self, "hero_btn"):
            h = self.f_hero.get()
            self.hero_btn.configure(text=(L("영웅: 전체", "Hero: all") if h in ("",) + self.ALL_HERO else L("영웅: ", "Hero: ") + h) + " ▾")

    def pick_hero(self):
        """a window of hero portraits (only heroes in the replays), click one; [전체] lets the hero go"""
        win = tk.Toplevel(self.root)
        win.title(L("영웅 고르기", "Pick a hero"))
        win.transient(self.root)
        top = ttk.Frame(win, padding=8)
        top.pack(fill="both", expand=True)
        bar = ttk.Frame(top)
        bar.pack(fill="x", pady=(0, 6))
        qv = tk.StringVar()

        def choose(name):
            self.f_hero.set(name)
            win.destroy()
        ttk.Button(bar, text=L("전체 (영웅 조건 없음)", "All (no hero condition)"), command=lambda: choose(L(*self.ALL_HERO))).pack(side="left")
        ttk.Label(bar, text=L("   이름", "   Name")).pack(side="left")
        qe = ttk.Entry(bar, textvariable=qv, width=14)
        qe.pack(side="left", padx=4)
        grid = ttk.Frame(top)
        grid.pack(fill="both", expand=True)
        names = list(getattr(self, "hero_values", []))
        pics = self.hero_pics()
        imgs = self._pics = getattr(self, "_pics", {})
        cells = {}
        COLS = 12

        def place():
            q = qv.get().strip().lower()
            shown = [n for n in names if q in n.lower()]
            for w in cells.values():
                w.grid_forget()
            for i, n in enumerate(shown):
                cells[n].grid(row=i // COLS, column=i % COLS, padx=1, pady=1, sticky="n")

        blank = imgs.setdefault("", tk.PhotoImage(width=43, height=43))     # same size before / without a picture
        for n in names:
            b = tk.Button(grid, text=n, image=blank, compound="top", font=("", 8), width=58, height=62, relief="flat", wraplength=60,
                          command=lambda n=n: choose(n), cursor="hand2")
            if n == self.f_hero.get():
                b.configure(relief="solid", bd=2)
            cells[n] = b
        place()
        qv.trace_add("write", lambda *_: place())
        qe.bind("<Return>", lambda e: (lambda s_: choose(s_[0]) if len(s_) == 1 else None)([n for n in names if qv.get().strip().lower() in n.lower()]))
        win.bind("<Escape>", lambda e: win.destroy())
        qe.focus_set()

        def load():                       # pictures in the background: the window opens at once
            for n in names:
                rel = pics.get(n) or next((v for k, v in pics.items() if k.startswith(n + " ") or n.startswith(k + " ")), None)
                f = rel and self.pic_file(rel)
                if f and win.winfo_exists():
                    self.root.after(0, put, n, rel, f)

        def put(n, rel, f):
            try:
                if rel not in imgs:
                    imgs[rel] = tk.PhotoImage(file=str(f)).subsample(3)
                if win.winfo_exists():
                    cells[n].configure(image=imgs[rel])
            except Exception:
                pass
        threading.Thread(target=load, daemon=True).start()

    def clear_filters(self):
        self.q.set("")
        self.f_kind.set(L(*self.KIND[0][:2]))
        self.f_map.set(L(*self.ALL_MAP))
        self.f_hero.set(L(*self.ALL_HERO))
        self.f_when.set(L(*self.WHEN[0][:2]))
        self.f_patch.set(L(*self.PATCH_ALL))

    def ui(self):
        """the window's widgets, in the current language (built again on a language switch)"""
        root = self.root
        for w in root.winfo_children():
            if not isinstance(w, tk.Toplevel):
                w.destroy()
        root.title(title())
        running = bool(self.job or getattr(self, "auto_stop", None))
        if not running:
            self.status.set(L("대기 중", "Ready"))
        top = ttk.Frame(root, padding=(12, 10, 12, 8))
        top.pack(fill="both", expand=True)
        head = ttk.Frame(top)
        head.pack(fill="x")
        ttk.Button(head, text="언어 / Language", command=self.change_lang).pack(side="right", anchor="n")
        ttk.Button(head, text=L("다크/라이트", "Dark/Light"), command=self.change_theme).pack(side="right", anchor="n", padx=(0, 6))
        ttk.Label(head, style="Title.TLabel", text=L("리플레이 세부 통계", "Replay detailed stats")).pack(anchor="w")
        ttk.Label(head, wraplength=900, style="Muted.TLabel", justify="left", text=L(
            "리플레이를 고르고 [통계 만들기]를 누르세요. 게임을 켜서(배틀넷 앱에 로그인돼 있으면 바로 들어감) 통계용 사본을 "
            "최고 배속으로 끝까지 재생하고 게임을 스스로 끕니다. 끝나면 결과가 보기 화면(hotscrap.com, 안 되면 내부 화면)에 바로 열립니다. "
            "원본은 건드리지 않습니다." + chr(10) +
            "[간이 통계]는 게임 없이 리플레이 파일만 읽어 몇 초 만에 점수·레벨·특성·킬/죽음을 보여 줍니다(기술별 나눔 없음).",
            "Pick a replay and press [Make stats]. It starts the game (signed in at once if the Battle.net app is), plays the "
            "stats copy to the end at top speed and closes the game by itself; the result opens in the viewer (hotscrap.com, else the "
            "built-in one). The original replay is "
            "not touched." + chr(10) +
            "[Quick stats] reads the replay file alone, without the game, in seconds: scores, levels, talents, kills / deaths "
            "(no split by skill).")).pack(anchor="w", pady=(2, 0))
        b = GD.builds() if GD.mode() == "pack" else []
        if b:
            ttk.Label(top, style="Muted.TLabel", text=L(f"받아 둔 패치(빌드): {', '.join(map(str, b))} — 새 패치는 [통계 만들기]를 누를 때 자료를 저절로 받아 옵니다",
                                                     f"Patches on this PC (build): {', '.join(map(str, b))} — a new patch's data is downloaded by itself when you press [Make stats]")).pack(anchor="w")
        pw = ttk.PanedWindow(top, orient="horizontal")
        pw.pack(fill="both", expand=True, pady=(10, 8))
        # left: the replay folders, one per account (click to open), and their replays
        lf = ttk.Frame(pw)
        ltop = ttk.Frame(lf)                # header + filters: the right list starts below the same height
        ltop.pack(fill="x")
        lh = ttk.Frame(ltop)
        lh.pack(fill="x")
        ttk.Label(lh, text=L("리플레이", "Replays"), style="H.TLabel").pack(side="left")
        if self.f_order.get() not in [x for ko, en, _ in self.ORDER for x in (ko, en)]:
            o = settings().get("order", "acc")
            self.f_order.set(next((L(ko, en) for ko, en, k in self.ORDER if k == o), L(*self.ORDER[0][:2])))
        else:     # a language switch: the same choice in the new language
            o = self.order()
            self.f_order.set(next(L(ko, en) for ko, en, k in self.ORDER if k == o))
        ttk.Label(lh, text=L("  보기", "  Show")).pack(side="left")
        co = ttk.Combobox(lh, textvariable=self.f_order, state="readonly", width=12, values=[L(ko, en) for ko, en, _ in self.ORDER])
        co.pack(side="left", padx=(4, 0))
        co.bind("<<ComboboxSelected>>", self.order_changed)
        ttk.Button(lh, text=L("계정 이름 바꾸기 (F2)", "Rename account (F2)"), width=20, command=self.rename).pack(side="right")
        fb = ttk.Frame(ltop)
        fb.pack(fill="x", pady=(4, 4))
        ttk.Label(fb, text=L("검색", "Search")).pack(side="left")
        se = ttk.Entry(fb, textvariable=self.q, width=24)
        se.pack(side="left", padx=(4, 8))
        self.search_entry = se
        ttk.Combobox(fb, textvariable=self.f_kind, state="readonly", width=14,
                     values=[L(ko, en) for ko, en, _ in self.KIND]).pack(side="left", padx=(0, 4))
        self.cb_map = ttk.Combobox(fb, textvariable=self.f_map, state="readonly", width=14)
        self.cb_map.pack(side="left", padx=(0, 4))
        fb = ttk.Frame(ltop)               # second row: who / hero / when / patch, then [검색]
        fb.pack(fill="x", pady=(0, 4))
        ttk.Combobox(fb, textvariable=self.f_scope, state="readonly", width=8,
                     values=[L(ko, en) for ko, en, _ in self.SCOPE]).pack(side="left", padx=(0, 4))
        self.hero_btn = ttk.Button(fb, width=14, command=self.pick_hero)
        self.hero_btn.pack(side="left", padx=(0, 4))
        cw = ttk.Combobox(fb, textvariable=self.f_when, state="readonly", width=10, values=[L(ko, en) for ko, en, _ in self.WHEN])
        cw.pack(side="left", padx=(0, 4))
        self.cb_patch = ttk.Combobox(fb, textvariable=self.f_patch, state="readonly", width=24)
        self.cb_patch.pack(side="left", padx=(0, 4))
        ttk.Button(fb, text=L("검색", "Search"), width=6, command=self.refilter).pack(side="left", padx=(0, 4))
        ttk.Button(fb, text=L("지우기", "Clear"), width=6, command=lambda: (self.clear_filters(), self.refilter())).pack(side="left")
        for v, alls in ((self.f_kind, self.KIND[0][:2]), (self.f_map, self.ALL_MAP), (self.f_hero, self.ALL_HERO), (self.f_when, self.WHEN[0][:2]), (self.f_scope, self.SCOPE[0][:2]), (self.f_patch, self.PATCH_ALL)):
            if v.get() in ("",) + tuple(alls):
                v.set(L(*alls))
        self.filter_choices()
        self.f_scope.trace_add("write", lambda *_: self.filter_choices())
        for v in (self.q, self.f_kind, self.f_map, self.f_hero, self.f_when, self.f_scope, self.f_patch):
            for tr_ in v.trace_info():
                v.trace_remove(*tr_)
        self.f_hero.trace_add("write", self.hero_label)
        self.hero_label()
        self.f_scope.trace_add("write", lambda *_: self.filter_choices())
        self.f_kind.trace_add("write", lambda *_: self.kind_changed())
        se.bind("<Escape>", lambda e: (self.clear_filters(), self.refilter()))
        se.bind("<Return>", lambda e: self.refilter())
        ttk.Label(ltop, style="Muted.TLabel", wraplength=640, justify="left", text=L("조건을 모두 고른 뒤 [검색] (또는 Enter)  ·  글자: 리플레이 이름·맵·영웅·선수 이름 (띄어 쓰면 모두 맞는 것)  ·  영웅: 내가 한 / 우리 팀 / 상대 팀 / 아무나",
                                               "Set every condition, then [Search] (or Enter)  ·  Text: replay name, map, hero, player name (words: all must match)  ·  Hero: played by me / my team / enemy team / anyone")).pack(anchor="w", pady=(0, 4))
        self.tree = ttk.Treeview(lf, columns=("info",), selectmode="extended")   # Ctrl / Shift: several (auto-play list)
        self.tree.heading("#0", text=L("계정 / 리플레이", "Account / replay"), anchor="w")
        self.tree.heading("info", text=L("정보 · 결과", "Info · result"), anchor="w")
        self.tree.column("#0", width=440, stretch=True)
        self.tree.column("info", width=260, stretch=True)
        self.tree.tag_configure("acc", font=(UI_FONT, 10, "bold"))
        self.tree.tag_configure("full", foreground=OK_FG)
        self.tree.tag_configure("quick", foreground=QUICK_FG)
        self.tree.tag_configure("odd", background=ODD_BG)
        ys = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewOpen>>", lambda e: (self.opened(), self.root.after_idle(stripe, self.tree)))
        self.tree.bind("<<TreeviewClose>>", lambda e: self.root.after_idle(stripe, self.tree))
        self.tree.bind("<Double-Button-1>", self.double)
        self.tree.bind("<F2>", lambda e: self.rename())
        menu = tk.Menu(self.tree, tearoff=0)
        menu.add_command(label=L("계정 이름 바꾸기…", "Rename account…"), command=self.rename)
        menu.add_command(label=L("이 계정 폴더 열기", "Open this account's folder"), command=self.open_acc_folder)
        menu.add_separator()
        menu.add_command(label=L("연속 재생 목록에 넣기", "Add to the auto-play list"), command=lambda: self.auto(add=True))

        def popup(e):
            row = self.tree.identify_row(e.y)
            if row:
                if row not in self.tree.selection():      # keep a several-row selection
                    self.tree.selection_set(row)
                self.tree.focus(row)
                menu.tk_popup(e.x_root, e.y_root)
        self.tree.bind("<Button-3>", popup)
        pw.add(lf, weight=3)
        # right: the results folder (.hsd)
        rf = ttk.Frame(pw)
        rtop = ttk.Frame(rf, height=1)
        rtop.pack(fill="x")
        rtop.pack_propagate(False)
        ltop.bind("<Configure>", lambda e: rtop.configure(height=e.height))
        rh = ttk.Frame(rtop)
        rh.pack(fill="x")
        ttk.Label(rh, text=L("처리된 결과 (.hsd)", "Results (.hsd)"), style="H.TLabel").pack(side="left")
        ttk.Button(rh, text=L("폴더", "Folder"), command=lambda: os.startfile(OUT_DIR) if OUT_DIR.exists() else None).pack(side="right")
        ttk.Button(rh, text=L("열기", "Open"), command=self.open_result).pack(side="right", padx=4)
        ttk.Button(rh, text=L("제보 파일 만들기", "Make a report"), command=self.report).pack(side="right", padx=(0, 4))
        self.res = ttk.Treeview(rf, columns=("kind", "code", "when"), selectmode="browse")
        self.res.heading("#0", text=L("경기", "Game"), anchor="w")
        self.res.heading("kind", text=L("종류", "Kind"), anchor="w")
        self.res.heading("code", text=L("버전", "Version"), anchor="w")
        self.res.heading("when", text=L("만든 때", "Made"), anchor="w")
        self.res.column("#0", width=260, stretch=True)
        self.res.column("kind", width=60, stretch=False, anchor="center")
        self.res.column("code", width=150, stretch=False)
        self.res.column("when", width=90, stretch=False)
        self.res.tag_configure("full", foreground=OK_FG)
        self.res.tag_configure("oldcode", foreground="#e8b64c")
        self.res.tag_configure("quick", foreground=QUICK_FG)
        self.res.tag_configure("odd", background=ODD_BG)
        rs = ttk.Scrollbar(rf, orient="vertical", command=self.res.yview)
        self.res.configure(yscrollcommand=rs.set)
        rs.pack(side="right", fill="y")
        self.res.pack(fill="both", expand=True)
        self.res.bind("<Double-Button-1>", lambda e: self.open_result())
        self.res.bind("<<TreeviewSelect>>", lambda e: setattr(self, "_last_list", "res"), add="+")
        self.tree.bind("<<TreeviewSelect>>", lambda e: setattr(self, "_last_list", "tree"), add="+")
        self.res.bind("<Return>", lambda e: self.open_result())
        pw.add(rf, weight=2)
        self.fill()
        self.fill_results()
        row = ttk.Frame(top)
        row.pack(fill="x")
        self.go = ttk.Button(row, text=L("▶ 통계 만들기", "▶ Make stats"), style="Accent.TButton", command=self.start)
        self.go.pack(side="left")
        ttk.Button(row, text=L("간이 통계 (재생 없이)", "Quick stats (no playback)"), style="Big.TButton", command=self.quick).pack(side="left", padx=(6, 0))
        self.cancel_btn = ttk.Button(row, text=L("■ 그만두기", "■ Stop"), style="Big.TButton", command=self.cancel, state="normal" if running else "disabled")
        self.cancel_btn.pack(side="left", padx=(6, 0))
        ttk.Separator(row, orient="vertical").pack(side="left", fill="y", padx=10, pady=4)
        ttk.Button(row, text=L("결과 보기", "View result"), style="Big.TButton", command=self.view).pack(side="left")
        ttk.Button(row, text=L("동선 통계…", "Route stats…"), style="Big.TButton", command=self.route).pack(side="left", padx=(6, 0))
        ttk.Button(row, text=L("파일 고르기…", "Pick a file…"), style="Big.TButton", command=self.pick).pack(side="left", padx=(6, 0))
        self.auto_btn = ttk.Button(row, text=L("연속 재생…", "Auto play…"), style="Big.TButton", command=self.auto)
        self.auto_btn.pack(side="left", padx=(6, 0))
        if running:
            self.go.configure(state="disabled")
        if GD.mode() == "dev":
            ttk.Button(row, text="번호표 만들기(새 패치)", command=self.make_table).pack(side="left", padx=6)
        ttk.Button(row, text=L("결과 목록 (웹)", "All results (web)"), style="Big.TButton", command=lambda: self.show(None)).pack(side="right")
        sb = ttk.Frame(top, style="Card.TFrame", padding=(10, 6))
        sb.pack(fill="x", pady=(10, 0))
        self.bar = ttk.Progressbar(sb, maximum=100, length=240)
        self.bar.pack(side="right", padx=(12, 0))
        self.status_lbl = ttk.Label(sb, textvariable=self.status, style="Status.TLabel", justify="left")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        sb.bind("<Configure>", lambda e: self.status_lbl.configure(wraplength=max(200, e.width - 280)))
        ttk.Label(top, style="Muted.TLabel", text=L("단축키: Ctrl+Enter 통계 만들기 · Shift+Enter 간이 통계 · Ctrl+F 검색 · Ctrl+O 파일 고르기 · F5 목록 새로 고침",
                                                  "Keys: Ctrl+Enter make stats · Shift+Enter quick stats · Ctrl+F search · Ctrl+O pick a file · F5 refresh the lists")).pack(anchor="w", pady=(6, 0))
        ttk.Label(top, wraplength=1080, style="Muted.TLabel", text=L(
            "[통계 만들기]는 일반 전장과 무작위 경기를 지원합니다. 난투 리플레이는 간이 통계만 됩니다. "
            "결과 페이지 맨 위에 실제 경기와 같은지(리플레이에 저장된 점수와 비교)가 표시됩니다.",
            "[Make stats] supports normal maps and random-hero (ARAM) games; brawl replays get quick stats only. The top of "
            "the result page tells whether the playback matched the real game (compared with the scores saved in the replay).")).pack(anchor="w")
        site = ttk.Label(top, wraplength=1080, style="Link.TLabel", cursor="hand2", text=L(
            f".hsd 결과는 [결과 보기], exe 옆 '{VIEWER}', 또는 사이트 hotscrap.com/donut 에서 열립니다(폰 포함) — 누르면 사이트 열기",
            f"Open .hsd results with [View result], '{VIEWER}' next to the exe, or on the site hotscrap.com/donut (phones too) — click to open"))
        site.pack(anchor="w", pady=(2, 0))
        site.bind("<Button-1>", lambda e: webbrowser.open("https://hotscrap.com/donut/"))
        new = os.environ.get("HOTSDONUT_EXE_NEW")
        if new:            # only a change the downloaded code can't make needs a new exe (launcher.py)
            up = ttk.Label(top, wraplength=1080, foreground=BAD_FG, cursor="hand2", font=(UI_FONT, 10, "bold"), text=L(
                f"새 프로그램 v{new} 이 나왔습니다 (지금 v{os.environ.get('HOTSDONUT_EXE')}) — 누르면 받는 페이지(Releases) 열기",
                f"A new program v{new} is out (this is v{os.environ.get('HOTSDONUT_EXE')}) — click to open the download page (Releases)"))
            up.pack(anchor="w", pady=(4, 0))
            up.bind("<Button-1>", lambda e: webbrowser.open("https://github.com/SIN0NIS/hots-scrap-replay-stats/releases/latest"))
        keys = (("<Control-Return>", lambda e: self.start()), ("<Shift-Return>", lambda e: self.quick()),
                ("<Control-f>", lambda e: (self.search_entry.focus_set(), self.search_entry.select_range(0, "end"))),
                ("<Control-o>", lambda e: self.pick()), ("<F5>", lambda e: (self.fill_results(), self.refilter())))
        for k, f in keys:
            root.bind(k, f)

    def change_theme(self):
        save_settings(theme="light" if theme_name() == "dark" else "dark")
        style_ui(self.root)
        w = getattr(self, "auto_win", None)
        if w is not None and w.winfo_exists() and not getattr(self, "auto_stop", None):
            w.destroy()                   # made again in the new colours when opened
        self.ui()
        if w is not None and w.winfo_exists():
            w.configure(bg=PAL["bg"])

    def change_lang(self):
        global LANG
        s = settings()
        LANG, fixed = ask_lang(self.root, LANG, bool(s.get("fixed")))
        save_settings(lang=LANG, fixed=fixed)
        self.ui()

    # --- helpers
    def say(self, text):
        self.root.after(0, self.status.set, text)

    def progress(self, v):
        self.root.after(0, lambda: self.bar.configure(value=v))

    def selected(self):
        """the replay chosen on the left (None for an account folder)"""
        sel = self.tree.selection()
        return self.paths.get(sel[0]) if sel else None

    def mark(self, p):
        r = result_of(p)
        if not r:
            return "", ()
        k = kind_of(r)
        return (L("✔ 세부 통계", "✔ full stats") if k == "full" else L("○ 간이 통계", "○ quick stats")), (k,)

    def row(self, k, mt, p, flat=False):
        """a replay row: (text, values, tags); flat (one list by time) adds the year and the account"""
        m, tg = self.mark(p)
        md = self.idx.get(str(p)) or {}
        wl = (L("승", "W") if md.get("win") else L("패", "L")) if md.get("win") is not None else ""
        me = f"{md['hero']} {wl}".strip() if md.get("hero") else ""
        ver = ".".join((md.get("ver") or "").split(".")[:3])
        when = time.strftime("%y-%m-%d %H:%M" if flat else "%m-%d %H:%M", time.localtime(mt))
        acc = (settings().get("acc_alias", {}).get(k) or L(f"계정{self.nums.get(k, 0)}", f"Account {self.nums.get(k, 0)}")) if flat else ""
        return (f"{when}   {('[' + me + ']   ') if me else ''}{p.stem}",
                ((f"{acc}  " if acc else "") + (f"{ver}  " if ver else "") + m,), tg)

    def fill(self):
        """the left tree: a folder per account (numbered, user's own name), its replays listed when opened;
        or every replay in one list, newest / oldest first"""
        keep = self.selected()
        t = self.tree
        t.delete(*t.get_children())
        self.paths, self.filled = {}, set()
        flat = self.order() != "acc"
        t.heading("#0", text=L("리플레이", "Replay") if flat else L("계정 / 리플레이", "Account / replay"), anchor="w")
        if self.picked:
            t.insert("", "end", iid="picked", text=L("직접 고른 파일", "Picked files"), values=("",), open=True, tags=("acc",))
            for i, p in enumerate(self.picked):
                m, tg = self.mark(p)
                t.insert("picked", "end", iid=f"picked/{i}", text=p.stem, values=(m,), tags=tg)
                self.paths[f"picked/{i}"] = p
        flt = self.filtering()
        shown = 0
        if flat:
            rows = [(mt, p, k, i) for k, items in self.accs for i, (mt, p) in enumerate(items) if not flt or self.match(mt, p)]
            rows.sort(key=lambda r: r[0], reverse=self.order() == "new")
            for mt, p, k, i in rows:
                text, values, tg = self.row(k, mt, p, True)
                t.insert("", "end", iid=f"{k}/{i}", text=text, values=values, tags=tg)
                self.paths[f"{k}/{i}"] = p
            shown = len(rows)
        for k, items in sorted(self.accs, key=lambda kv: self.nums.get(kv[0], 999)) if not flat else []:
            if flt:
                hit = [(mt, p) for mt, p in items if self.match(mt, p)]
                if not hit:
                    continue
                shown += len(hit)
                t.insert("", "end", iid=k, text=account_title(k, self.nums.get(k, 0)), open=True, tags=("acc",),
                         values=(L(f"{len(hit)}판 맞음 · ", f"{len(hit)} match · ") + account_info(k, items),))
                self.list_replays(k)
                continue
            t.insert("", "end", iid=k, text=account_title(k, self.nums.get(k, 0)), values=(account_info(k, items),), tags=("acc",))
            t.insert(k, "end", iid=k + "/…", text="…")           # a placeholder: replays are listed when opened
        if not self.accs:
            t.insert("", "end", text=L("(리플레이가 없습니다)", "(no replays)"))
        elif (flt or flat) and not shown:
            t.insert("", "end", text=L("(맞는 리플레이가 없습니다)", "(no replay matches)"))
        if flt:
            if not self.job:
                self.status.set(L(f"거른 결과: {shown}판", f"Filtered: {shown} games"))
        elif not self.job and self.status.get().startswith(("거른 결과", "Filtered")):
            self.status.set(L("대기 중", "Ready"))
        if not flt and not flat and self.acc in dict(self.accs):
            t.item(self.acc, open=True)
            self.list_replays(self.acc)
        want = next((i for i, p in self.paths.items() if p == keep), None)
        if not want and self.acc in dict(self.accs) and t.exists(self.acc):
            want = next((i for i in t.get_children(self.acc) if i in self.paths), None)
        if want:
            t.selection_set(want)
            t.focus(want)
            t.see(want)
            if not flat and t.exists(self.acc):
                t.see(self.acc)           # its account folder in sight too
        stripe(t)

    def list_replays(self, k):
        if k in self.filled:
            return
        self.filled.add(k)
        t = self.tree
        t.delete(*t.get_children(k))
        flt = self.filtering()
        for i, (mt, p) in enumerate(dict(self.accs)[k]):
            if flt and not self.match(mt, p):
                continue
            iid = f"{k}/{i}"
            text, values, tg = self.row(k, mt, p)
            t.insert(k, "end", iid=iid, text=text, values=values, tags=tg)
            self.paths[iid] = p
        stripe(t)

    def opened(self):
        k = self.tree.focus()
        if k in dict(self.accs):
            self.list_replays(k)
            self.acc = k
            save_settings(account=k)

    def account_of_selection(self):
        sel = self.tree.selection()
        if not sel:
            return None
        k = sel[0] if sel[0] in dict(self.accs) else self.tree.parent(sel[0]) or sel[0].rsplit("/", 1)[0]
        return k if k in dict(self.accs) else None

    def rename(self):
        """the account's own name (shown instead of 계정N번; empty = back to the number)"""
        from tkinter import simpledialog
        k = self.account_of_selection()
        if not k:
            self.status.set(L("이름을 바꿀 계정을 왼쪽에서 고르세요", "Pick an account on the left first"))
            return
        al = settings().get("acc_alias", {})
        v = simpledialog.askstring(L("계정 이름", "Account name"),
                                   L(f"{k.split('/')[1]} 계정의 이름 (비우면 계정{self.nums.get(k)})",
                                     f"Name for account {k.split('/')[1]} (empty: Account {self.nums.get(k)})"),
                                   initialvalue=al.get(k, ""), parent=self.root)
        if v is None:
            return
        if v.strip():
            al[k] = v.strip()
        else:
            al.pop(k, None)
        save_settings(acc_alias=al)
        self.tree.item(k, text=account_title(k, self.nums.get(k, 0)))

    def open_acc_folder(self):
        k = self.account_of_selection()
        if k:
            d = documents() / "Heroes of the Storm" / "Accounts" / k / "Replays" / "Multiplayer"
            os.startfile(d if d.exists() else d.parent.parent)

    def fill_results(self):
        """the right list: every result in the results folder, newest first"""
        t = self.res
        t.delete(*t.get_children())
        files = sorted(OUT_DIR.glob("*.hsd"), key=lambda f: -f.stat().st_mtime) if OUT_DIR.exists() else []
        now = int(os.environ.get("HOTSDONUT_CODE") or 0)
        for f in files:
            k = kind_of(f)
            name = f.stem[:-4].rstrip() if k == "quick" else f.stem
            cv = code_of(f)
            old = bool(now and cv < now)
            t.insert("", "end", iid=f.name, text=name, tags=(k,) + (("oldcode",) if old else ()),
                     values=(L("세부", "full") if k == "full" else L("간이", "quick"),
                             code_txt(cv) + ((L(" ⟳ 옛", " ⟳ older") if old else L(" ✔ 최신", " ✔ latest")) if now else ""),
                             time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime))))
        if not files:
            t.insert("", "end", iid="-", text=L("(아직 없습니다)", "(none yet)"))
        stripe(t)

    def refresh(self):
        """after a result was written: the marks on the left and the list on the right"""
        for iid, p in self.paths.items():
            m, tg = self.mark(p)
            if self.tree.parent(iid) != "picked":
                k = iid.rsplit("/", 1)[0]
                _, (m,), tg = self.row(k, 0, p, self.tree.parent(iid) == "")
            self.tree.item(iid, values=(m,), tags=tg)
        self.fill_results()

    def report(self):
        """a bug / data report made easy (2026-12-11): the chosen result's .hsd + its replay in one zip (GitHub takes
        no .StormReplay as is), the folder opened with it picked, and a GitHub issue page opened with the title and
        the versions filled in — the reporter only drops the zip on the page and posts it"""
        import zipfile, subprocess, hsd
        sel = self.res.selection()
        if not sel or sel[0] == "-":
            messagebox.showinfo(title(), L("오른쪽 [처리된 결과] 목록에서 제보할 경기를 먼저 고르세요.",
                                           "Pick the game to report in the results list on the right first."))
            return
        f = OUT_DIR / sel[0]
        stem = f.name[:-4].replace(" (간이)", "")
        rep, src = None, OUT_DIR / "원본" / stem
        try:
            m = json.loads((src / "meta.json").read_text(encoding="utf-8"))
            rep = src / m["replay"]
        except Exception:
            pass
        if not rep or not rep.exists():
            rep = next((r for _, items in accounts() for _, r in items if r.stem == stem), None)
        try:
            o = hsd.load(f)
        except Exception:
            o = {}
        out = OUT_DIR / "제보" / f"{stem}.zip"
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(f, f.name)
            if rep and rep.exists():
                z.write(rep, rep.name)
        c = o.get("check") or [None, ""]
        gd = o.get("gd") or [None, None]
        lines = [L("자동으로 채운 정보입니다. 아래에 zip 파일을 끌어다 놓고 [Submit new issue]를 눌러 주세요.",
                   "Filled in for you. Drop the zip file below and press [Submit new issue]."), "",
                 f"- {L('경기', 'Game')}: {stem}",
                 f"- {L('히오스', 'HotS')}: {o.get('ver') or '?'}",
                 f"- {L('세부 통계 코드', 'Stats code')}: {o.get('cv') or L('개발판', 'dev')}",
                 f"- {L('게임 자료', 'Game data')}: {gd[0] or '?'} {gd[1] or ''}",
                 f"- {L('프로그램', 'Program')}: v{os.environ.get('HOTSDONUT_EXE') or '?'}",
                 f"- {L('판정', 'Check')}: {(c[1] or '')[:120]}", "",
                 L("(있으면) 이상하게 보인 곳:", "(optional) What looked wrong:"), ""]
        if not (rep and rep.exists()):
            lines.insert(2, L("※ 리플레이 파일을 찾지 못해 .hsd 만 묶었습니다. 리플레이(.StormReplay)를 zip 으로 묶어 함께 올려 주세요.",
                              "※ The replay wasn't found: only the .hsd is in the zip. Please zip the replay (.StormReplay) and add it too."))
        url = ("https://github.com/SIN0NIS/hots-scrap-replay-stats/issues/new?" +
               urllib.parse.urlencode({"title": L("[제보] ", "[report] ") + stem, "body": "\n".join(lines)}))
        try:
            subprocess.Popen(["explorer", "/select,", str(out)])
        except Exception:
            pass
        webbrowser.open(url)
        self.status.set(L(f"제보 파일을 만들었습니다: {out.name} — 열린 GitHub 창에 끌어다 놓고 올려 주세요",
                          f"Report file made: {out.name} — drop it on the GitHub page that opened and post"))
        messagebox.showinfo(title(), L(
            f"제보 파일을 만들었습니다.\n\n{out}\n\n1. 방금 열린 GitHub 창(로그인 필요)의 본문 칸에 이 zip 파일을 끌어다 놓으세요.\n"
            "2. 올라가기를 기다린 뒤 [Submit new issue]를 누르면 끝입니다.\n\n"
            "리플레이에는 경기에 나온 선수들의 배틀태그가 들어 있습니다. 공개 게시판에 올라가니 괜찮을 때만 올려 주세요.",
            f"The report file is ready.\n\n{out}\n\n1. Drop this zip into the text box of the GitHub page that just opened (sign-in needed).\n"
            "2. Wait for the upload, then press [Submit new issue].\n\n"
            "Replays hold the BattleTags of the players in the game. The page is public: post only if that's fine."))

    def open_result(self):
        sel = self.res.selection()
        if sel and sel[0] != "-":
            f = OUT_DIR / sel[0]
            self.show(f)
            self.status.set(L(f"결과 여는 중: {f.name}", f"Opening the result: {f.name}"))

    def double(self, e):
        """double click: an account folder opens / closes (Treeview does it), a replay opens its result"""
        row = self.tree.identify_row(e.y)
        if row in self.paths:
            self.view()

    def view(self):
        """the chosen game's result in the viewer (made before: full stats, else quick stats)"""
        f = self.selected()
        if not f:
            return
        r = result_of(f)
        if r:
            self.show(r)
            if self.res.exists(r.name):
                self.res.selection_set(r.name)
                self.res.see(r.name)
            self.status.set(L(f"결과 여는 중: {r.name}", f"Opening the result: {r.name}"))
        else:
            self.status.set(L("이 경기는 아직 결과가 없습니다 — [통계 만들기] 또는 [간이 통계]를 먼저 하세요",
                              "No result for this game yet — use [Make stats] or [Quick stats] first"))

    SITE = "https://hotscrap.com/donut/"
    REPLAY = "https://hotscrap.com/replay/"

    def route(self):
        """route stats: the game on the site's 2D replay (hotscrap.com/replay) with the stats panel — the heroes' paths
        on the map over a time range picked on the timeline, the donuts / graphs of that range. The game: the result
        picked on the right, else the replay picked on the left. Full stats only (a quick result has no playback)."""
        import hsd
        sel = self.res.selection()
        right = OUT_DIR / sel[0] if sel and sel[0] != "-" else None
        p = self.selected()
        left = result_of(p) if p else None
        f = (right or left) if getattr(self, "_last_list", "") == "res" else (left or right)
        if not f or not f.exists():
            return self.status.set(L("경기를 고르세요 — 왼쪽 리플레이(세부 통계가 있는 것) 또는 오른쪽 결과",
                                     "Pick a game — a replay on the left (with full stats) or a result on the right"))
        if kind_of(f) != "full":
            return self.status.set(L("동선 통계는 세부 통계 결과만 됩니다 — 간이 통계에는 재생 자료가 없습니다. [통계 만들기]를 먼저 하세요",
                                     "Route stats need full stats — a quick result has no playback data. Use [Make stats] first"))
        if not self.server:
            self.server = hsd.serve(OUT_DIR)

        def go():
            if self.site_ok():
                src = self.server + "files/" + urllib.parse.quote(f.name)
                webbrowser.open(self.REPLAY + "?src=" + urllib.parse.quote(src, safe=""))
                self.say(L(f"동선 통계 여는 중: {f.name}", f"Opening route stats: {f.name}"))
            else:
                self.say(L("동선 통계는 사이트(hotscrap.com)에서 열립니다 — 인터넷 연결을 확인하세요",
                           "Route stats open on the site (hotscrap.com) — check the internet connection"))
        threading.Thread(target=go, daemon=True).start()

    def site_ok(self):
        """the site is reachable and its viewer can take a file from this program (?src=); asked once per run"""
        if getattr(self, "_site", None) is None:
            try:
                import urllib.request
                req = urllib.request.Request(self.SITE, headers={"User-Agent": "HotSDonut"})
                with urllib.request.urlopen(req, timeout=4) as r:
                    self._site = b'q.get("src")' in r.read()
            except Exception:
                self._site = False
        return self._site

    def show(self, hsd_file):
        """open a game: on the site (hotscrap.com/donut, it reads the file from this program's local server) when it
        is reachable, else in the program's own copy of the viewer (local server on 127.0.0.1); None = the list of past
        games (local)"""
        import hsd
        if not self.server:
            self.server = hsd.serve(OUT_DIR)
        local = self.server + f"?lang={LANG}" + (f"&f=files/{urllib.parse.quote(hsd_file.name)}" if hsd_file else "")
        if not hsd_file:
            return webbrowser.open(local)

        def go():
            if self.site_ok():
                src = self.server + "files/" + urllib.parse.quote(hsd_file.name)
                webbrowser.open(self.SITE + f"?lang={LANG}&src=" + urllib.parse.quote(src, safe=""))
            else:
                webbrowser.open(local)
                self.say(L(f"사이트에 연결되지 않아 내부 보기 화면으로 엽니다: {hsd_file.name}",
                           f"The site is not reachable: opening in the built-in viewer: {hsd_file.name}"))
        threading.Thread(target=go, daemon=True).start()

    def reveal(self, f):
        """a finished game: opened at once (the site, else the built-in viewer)"""
        self.show(f)

    def pick(self):
        acc = documents() / "Heroes of the Storm" / "Accounts"
        k = self.account_of_selection() or self.acc
        start = acc / k / "Replays" / "Multiplayer" if k else acc     # the chosen account's replays
        f = filedialog.askopenfilename(initialdir=str(start if start.exists() else acc),
                                       filetypes=[("Heroes replay", "*.StormReplay")])
        if f:
            f = pathlib.Path(f)
            if f not in self.picked:
                self.picked.insert(0, f)
            self.fill()
            iid = f"picked/{self.picked.index(f)}"
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)

    # --- auto play: a list of replays, then one after another
    def auto_files(self):
        """the saved auto-play list (files that still exist)"""
        return [pathlib.Path(x) for x in settings().get("auto_list", []) if pathlib.Path(x).exists()]

    def auto_save(self, fs):
        save_settings(auto_list=[str(f) for f in fs])

    def picked_rows(self):
        """the replays chosen on the left: rows, and every replay of a chosen account folder"""
        out = []
        for iid in self.tree.selection():
            if iid in self.paths:
                out.append(self.paths[iid])
            elif iid in dict(self.accs):
                flt = self.filtering()
                out += [p for mt, p in dict(self.accs)[iid] if not flt or self.match(mt, p)]
            elif iid == "picked":
                out += list(self.picked)
        return out

    def filtered_rows(self):
        """every replay the search / filters above let through, in the list's order"""
        flt = self.filtering()
        rows = [(mt, p) for k, items in self.accs for mt, p in items if not flt or self.match(mt, p)]
        rows.sort(key=lambda r: r[0], reverse=self.order() != "old")
        return [p for _, p in rows]

    def auto(self, add=False):
        """the auto-play list window: replays put in from the left (Ctrl / Shift for several), from files, or every
        replay the filters let through; kept between runs; [Start] plays them one after another"""
        w = getattr(self, "auto_win", None)
        if w is not None and w.winfo_exists():
            w.deiconify()
            w.lift()
            if add:
                self.auto_win_add(self.picked_rows())
            return
        w = self.auto_win = tk.Toplevel(self.root)
        w.title(L("연속 재생 목록", "Auto-play list"))
        k = max(1.0, w.winfo_fpixels("1i") / 96)
        w.geometry(f"{int(760 * k)}x{min(int(600 * k), w.winfo_screenheight() - 90)}")
        w.transient(self.root)
        try:
            w.iconbitmap(default=str(pathlib.Path(__file__).with_name("donut.ico")))
        except Exception:
            pass
        ttk.Label(w, text=L("연속 재생 목록", "Auto-play list"), style="H.TLabel").pack(anchor="w", padx=12, pady=(12, 0))
        ttk.Label(w, style="Muted.TLabel", wraplength=int(720 * k), justify="left", text=L(
            "왼쪽 리플레이 목록에서 Ctrl·Shift 로 여러 판을 고르고 [고른 것 넣기] (계정 폴더를 고르면 그 계정 판 전부). "
            "검색·필터로 거른 뒤 [거른 것 모두 넣기]도 되고, 탐색기에서 리플레이나 폴더를 이 창에 끌어다 놓아도 됩니다. 목록은 저장돼서 다음에 열어도 남아 있습니다.",
            "Pick several replays on the left with Ctrl / Shift and press [Add picked] (an account folder adds all its "
            "replays), or filter the list and press [Add all filtered]. You can also drop replays or folders from Explorer on this window. The list is kept for next time.")).pack(anchor="w", padx=12, pady=(4, 8))
        pc = self.auto_panel = ttk.Frame(w, style="Card.TFrame", padding=(14, 10))
        self.auto_pv = {k: tk.StringVar() for k in ("big", "now", "phase", "time", "counts")}
        ph = ttk.Frame(pc, style="Card.TFrame", borderwidth=0)
        ph.pack(fill="x")
        ttk.Label(ph, textvariable=self.auto_pv["big"], style="CardBig.TLabel").pack(side="left")
        self.auto_stop_btn = ttk.Button(ph, text=L("■ 멈추기", "■ Stop"), command=self.cancel)
        self.auto_stop_btn.pack(side="right")
        ttk.Label(pc, textvariable=self.auto_pv["now"], style="Card.TLabel").pack(anchor="w", pady=(6, 0))
        ttk.Label(pc, textvariable=self.auto_pv["phase"], style="CardMuted.TLabel").pack(anchor="w")
        self.auto_pbar = ttk.Progressbar(pc, maximum=100)
        self.auto_pbar.pack(fill="x", pady=(8, 4))
        ttk.Label(pc, textvariable=self.auto_pv["time"], style="Card.TLabel").pack(anchor="w")
        ttk.Label(pc, textvariable=self.auto_pv["counts"], style="Card.TLabel").pack(anchor="w", pady=(2, 0))
        bar = self.auto_addbar = ttk.Frame(w)
        bar.pack(fill="x", padx=12)
        ttk.Button(bar, text=L("＋ 고른 것 넣기", "＋ Add picked"), style="Big.TButton", command=lambda: self.auto_win_add(self.picked_rows())).pack(side="left")
        ttk.Button(bar, text=L("＋ 거른 것 모두 넣기", "＋ Add all filtered"), style="Big.TButton", command=self.auto_win_add_filtered).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text=L("＋ 파일에서 넣기…", "＋ Add files…"), style="Big.TButton", command=self.auto_win_add_files).pack(side="left", padx=(6, 0))
        mid = ttk.Frame(w)
        mid.pack(fill="both", expand=True, padx=12, pady=8)
        lt = self.auto_tree = ttk.Treeview(mid, columns=("info",), selectmode="extended")
        lt.heading("#0", text=L("순서 · 리플레이", "Order · replay"), anchor="w")
        lt.heading("info", text=L("결과", "Result"), anchor="w")
        lt.column("#0", width=500, stretch=True)
        lt.column("info", width=170, stretch=False)
        lt.tag_configure("full", foreground=OK_FG)
        lt.tag_configure("quick", foreground=QUICK_FG)
        lt.tag_configure("done", foreground=MUTED)
        lt.tag_configure("odd", background=ODD_BG)
        lt.tag_configure("cur", foreground=PAL["title"], font=(UI_FONT, 10, "bold"))
        lt.tag_configure("bad", foreground=BAD_FG)
        sb = ttk.Scrollbar(mid, orient="vertical", command=lt.yview)
        lt.configure(yscrollcommand=sb.set)
        side = ttk.Frame(mid)
        side.pack(side="right", fill="y", padx=(8, 0))
        sb.pack(side="right", fill="y")
        lt.pack(side="left", fill="both", expand=True)
        for text, cmd in ((L("▲ 위로", "▲ Up"), lambda: self.auto_win_move(-1)),
                          (L("▼ 아래로", "▼ Down"), lambda: self.auto_win_move(1)),
                          (L("빼기", "Remove"), self.auto_win_remove),
                          (L("된 판 빼기", "Remove done"), self.auto_win_remove_done),
                          (L("모두 비우기", "Clear"), self.auto_win_clear)):
            ttk.Button(side, text=text, width=12, command=cmd).pack(pady=(0, 6))
        lt.bind("<Delete>", lambda e: self.auto_win_remove())
        lt.bind("<Double-Button-1>", lambda e: self.auto_win_show())
        foot = ttk.Frame(w)
        foot.pack(fill="x", padx=12, pady=(0, 12))
        self.auto_count = tk.StringVar()
        ttk.Label(foot, textvariable=self.auto_count, style="Status.TLabel").pack(side="left")
        self.auto_go_btn = ttk.Button(foot, text=L("▶ 연속 재생 시작", "▶ Start auto play"), style="Accent.TButton", command=self.auto_win_start)
        self.auto_go_btn.pack(side="right")
        if getattr(self, "auto_stop", None):
            self.auto_go_btn.configure(state="disabled")
        self.auto_list = self.auto_files()
        self.auto_win_fill()
        self.drop_on(w)
        if getattr(self, "auto_prog", None):
            self.auto_render()
        if add:
            self.auto_win_add(self.picked_rows())

    def auto_done(self, p):
        """already made and matching the real game: auto play skips it"""
        import auto_play
        r = OUT_DIR / f"{p.stem}.hsd"
        try:
            return r.exists() and bool(auto_play.check_of(r)[0])
        except Exception:
            return False

    def auto_win_fill(self, keep=()):
        lt = self.auto_tree
        lt.delete(*lt.get_children())
        done = 0
        for i, p in enumerate(self.auto_list):
            m, tg = self.mark(p)
            if self.auto_done(p):
                done += 1
                m, tg = L("✔ 됨 (건너뜀)", "✔ done (skipped)"), ("done",)
            md = self.idx.get(str(p)) or {}
            me = md.get("hero") or ""
            lt.insert("", "end", iid=str(i), text=f"{i + 1:>3}.  {('[' + me + ']  ') if me else ''}{p.stem}", values=(m,), tags=tg)
        stripe(lt)
        sel = [str(i) for i, p in enumerate(self.auto_list) if p in keep]
        if sel:
            lt.selection_set(sel)
            lt.see(sel[0])
        n = len(self.auto_list)
        eta = sum(self.auto_est(p) for p in self.auto_list if not self.auto_done(p))
        self.auto_count.set(L(f"{n}판 · 돌릴 것 {n - done}판" + (f" (된 판 {done}판은 건너뜀)" if done else "") + (f" · 예상 약 {mins(eta)}" if eta else ""),
                              f"{n} replays · {n - done} to play" + (f" ({done} done, skipped)" if done else "") + (f" · about {mins(eta, True)}" if eta else "")))
        if getattr(self, "auto_prog", None):
            self.auto_rows()
        self.auto_save(self.auto_list)

    def auto_win_add(self, ps):
        ps = [p for p in ps if not any(x in p.stem for x in SKIP)]
        new = [p for p in dict.fromkeys(ps) if p not in self.auto_list]
        if not ps:
            self.status.set(L("왼쪽에서 리플레이를 먼저 고르세요 (Ctrl·Shift 로 여러 개)", "Pick replays on the left first (Ctrl / Shift for several)"))
            return
        self.auto_list += new
        self.auto_win_fill(new)
        self.status.set(L(f"연속 재생 목록에 {len(new)}판 넣음", f"Added {len(new)} to the auto-play list")
                        + (L(f" (이미 있던 {len(ps) - len(new)}판 제외)", f" ({len(ps) - len(new)} already there)") if len(ps) > len(new) else ""))

    def drop_on(self, win):
        try:
            accept_drop(win, self.dropped)
        except Exception:
            traceback.print_exc()          # without it the buttons still do

    def dropped(self, ps):
        """replays, or folders of them, dropped on the main window or the auto-play list: into that list"""
        fs = []
        for p in ps:
            try:
                fs += sorted((f for f in p.rglob("*") if f.suffix.lower() == ".stormreplay"), key=lambda f: f.stat().st_mtime,
                             reverse=True) if p.is_dir() else [p] if p.suffix.lower() == ".stormreplay" else []
            except OSError:
                pass
        fs = [f for f in fs if not any(x in f.stem for x in SKIP)]
        if not fs:
            self.status.set(L("놓은 것에 리플레이(.StormReplay)가 없습니다", "No replay (.StormReplay) in what was dropped"))
            return
        self.auto()
        self.auto_win_add(fs)

    def auto_win_add_filtered(self):
        ps = self.filtered_rows()
        if not self.filtering() and not messagebox.askyesno(L("연속 재생 목록", "Auto-play list"), L(
                f"검색·필터가 없어서 리플레이 {len(ps)}판 전부가 들어갑니다. 넣을까요?",
                f"No search or filter is set, so all {len(ps)} replays go in. Add them?"), parent=self.auto_win):
            return
        self.auto_win_add(ps)

    def auto_win_add_files(self):
        acc = documents() / "Heroes of the Storm" / "Accounts"
        k = self.account_of_selection() or self.acc
        start = acc / k / "Replays" / "Multiplayer" if k else acc
        fs = filedialog.askopenfilenames(parent=self.auto_win, title=L("넣을 리플레이 (Ctrl·Shift 로 여러 개)", "Replays to add (Ctrl / Shift for several)"),
                                         initialdir=str(start if start.exists() else acc),
                                         filetypes=[("Heroes replay", "*.StormReplay")])
        if fs:
            self.auto_win_add([pathlib.Path(f) for f in fs])

    def auto_win_sel(self):
        return sorted(int(i) for i in self.auto_tree.selection())

    def auto_win_move(self, d):
        sel = self.auto_win_sel()
        if not sel:
            return
        lst = self.auto_list
        keep = [lst[i] for i in sel]
        for i in (sel if d < 0 else reversed(sel)):
            j = i + d
            if 0 <= j < len(lst) and lst[j] not in keep:
                lst[i], lst[j] = lst[j], lst[i]
        self.auto_win_fill(keep)

    def auto_win_remove(self):
        sel = set(self.auto_win_sel())
        self.auto_list = [p for i, p in enumerate(self.auto_list) if i not in sel]
        self.auto_win_fill()

    def auto_win_remove_done(self):
        self.auto_list = [p for p in self.auto_list if not self.auto_done(p)]
        self.auto_win_fill()

    def auto_win_clear(self):
        if self.auto_list and messagebox.askyesno(L("연속 재생 목록", "Auto-play list"),
                                                  L("목록을 모두 비울까요? (리플레이 파일은 그대로)", "Clear the list? (the replay files stay)"),
                                                  parent=self.auto_win):
            self.auto_list = []
            self.auto_win_fill()

    def auto_win_show(self):
        """double-click: that replay picked in the main list too"""
        sel = self.auto_win_sel()
        if not sel:
            return
        p = self.auto_list[sel[0]]
        iid = next((i for i, q in self.paths.items() if q == p), None)
        if iid and self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)

    def auto_win_start(self):
        fs = [p for p in self.auto_list if p.exists()]
        if not fs:
            messagebox.showinfo(L("연속 재생", "Auto play"), L("목록이 비어 있습니다.", "The list is empty."), parent=self.auto_win)
            return
        todo = [p for p in fs if not self.auto_done(p)]
        if not todo:
            messagebox.showinfo(L("연속 재생", "Auto play"), L("목록의 판이 모두 이미 됐습니다.", "Every replay in the list is done already."), parent=self.auto_win)
            return
        if self.auto_go(todo):
            self.auto_tree.selection_remove(self.auto_tree.selection())    # each row's state colour in sight
            self.auto_go_btn.configure(state="disabled")

    def auto_go(self, fs):
        """several replays, one after another, with no one at the keyboard (auto_play.py)"""
        if self.job or getattr(self, "auto_stop", None):
            return False
        eta = sum(self.auto_est(p) for p in fs)
        if not messagebox.askyesno(L("연속 재생", "Auto play"), L(
                f"{len(fs)}개를 하나씩 자동으로 재생합니다. 예상 시간: 약 {mins(eta)} (끝: {time.strftime('%H:%M', time.localtime(time.time() + eta))} 쯤)\n\n"
                "· 게임이 꺼져 있으면 배틀넷 앱으로 켭니다 (로그인된 계정으로 바로 들어감). 배틀넷 앱이 로그인돼 있지 않으면 "
                "리플레이로 켜서 판마다 히오스 로그인 화면이 뜹니다 — 그때는 로그인해 주세요.\n"
                "· 판마다 게임 창이 앞에 뜨고 배속 키(숫자패드 +)가 눌리며, 한 판이 끝나면 게임을 끄고 다음 판에서 다시 켭니다.\n"
                "· 도는 동안에는 컴퓨터를 쓰지 마세요. 멈추려면 [그만두기].\n"
                "· 이미 '실제 경기와 같음' 결과가 있는 판은 건너뜁니다.\n\n계속할까요?",
                f"Plays {len(fs)} replays one after another. Estimated time: about {mins(eta, True)} (done around {time.strftime('%H:%M', time.localtime(time.time() + eta))})\n\n"
                "· If the game is not running it is started through the Battle.net app (signed in at once). If the Battle.net app "
                "is not signed in, the replay starts the game and its login screen comes up for each replay: sign in there.\n"
                "· Each time the game window comes to the front and the speed key (numpad +) is pressed; after each replay "
                "the game is closed and started again for the next.\n"
                "· Don't use the computer meanwhile. [Stop] ends it.\n"
                "· Replays that already have a result that matches the real game are skipped.\n\nGo on?"),
                parent=getattr(self, "auto_win", None) or self.root):
            return False
        import auto_play
        self.auto_stop = threading.Event()
        self.auto_prog = {"total": len(fs), "todo": [str(f) for f in fs], "lens": {str(f): self.auto_secs(f) for f in fs},
                          "i": 0, "cur": None, "phase": L("시작하는 중", "Starting"), "loop": 0, "end": 0, "t0": time.time(),
                          "item_t0": None, "results": {}, "durs": [], "done": False, "skipped": 0}
        self.busy(True)
        self.bar.configure(value=0)
        self.auto_tick()
        self.run_win_show(note="")

        def go():
            try:
                auto_play.run(fs, sys.modules[__name__], self.say, self.auto_stop, self.progress, self.auto_prog)
            except Exception:
                traceback.print_exc()
                self.say(L("연속 재생 실패: ", "Auto play failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
            self.auto_stop = None
            self.root.after(0, self.busy, False)
            self.auto_prog["done"] = True
            self.root.after(0, self.refresh)
            self.root.after(0, self.auto_win_after)
        threading.Thread(target=go, daemon=True).start()
        return True

    def auto_win_after(self):
        w = getattr(self, "auto_win", None)
        if w is not None and w.winfo_exists():
            self.auto_go_btn.configure(state="normal")
            self.auto_win_fill()
        self.auto_render()

    # --- auto play: how far, how long
    def auto_secs(self, p):
        """the game's length (s), read once per replay"""
        c = self.__dict__.setdefault("_secs", {})
        if str(p) not in c:
            import auto_play
            c[str(p)] = auto_play.game_secs(p)
        return c[str(p)]

    def auto_est(self, p, factor=1.0):
        import auto_play
        return (auto_play.OVERHEAD + self.auto_secs(p) / auto_play.PLAY_SPEED) * factor

    def auto_left(self, pr):
        """seconds still to go: the replays after this one + what is left of this one, scaled by how long the finished
        ones really took against the estimate"""
        import auto_play
        est = lambda f: auto_play.OVERHEAD + pr["lens"].get(f, 0) / auto_play.PLAY_SPEED
        d = pr.get("durs") or []
        factor = 1.0
        if d:
            factor = min(3.0, max(0.5, sum(t for _, t in d) / max(1, sum(auto_play.OVERHEAD + n / auto_play.PLAY_SPEED for n, _ in d))))
        i = pr.get("i") or 0
        rest = sum(est(f) for f in pr["todo"][i:]) * factor
        cur = pr.get("cur")
        if cur:
            spent = time.time() - (pr.get("item_t0") or time.time())
            left = est(cur) * factor - spent
            if pr.get("end") and pr.get("loop"):            # playing: what is left of the game itself
                left = max(left, (pr["end"] - pr["loop"]) / 16 / auto_play.PLAY_SPEED * factor + 15)
            rest += max(15, left)
        elif not i:
            rest = sum(est(f) for f in pr["todo"]) * factor
        return rest

    def auto_tick(self):
        pr = getattr(self, "auto_prog", None)
        if not pr:
            return
        try:
            self.auto_render()
            self.run_win_update()
        except RuntimeError:            # the run's thread changed a dict meanwhile: next second
            pass
        if not pr.get("done"):
            self.root.after(1000, self.auto_tick)

    def auto_counts(self, pr):
        r = list(pr["results"].values())
        same = sum(1 for st, _ in r if st == "완료")
        diff = sum(1 for st, _ in r if st == "다르게 재생됨")
        fail = len(r) - same - diff
        return same, diff, fail

    def auto_render(self):
        """the progress card in the list window and the main window's title"""
        pr = getattr(self, "auto_prog", None)
        if not pr:
            return
        same, diff, fail = self.auto_counts(pr)
        n, i, done = pr["total"], pr.get("i") or 0, pr.get("done")
        el = (pr.get("t_end") or time.time()) - pr["t0"]
        frac = 0.0
        if pr.get("end") and pr.get("cur"):
            frac = min(1.0, (pr.get("loop") or 0) / pr["end"])
        fin = len(pr["results"])
        whole = 100 * (fin + (frac if pr.get("cur") else 0)) / max(1, n)
        if done:
            self.root.title(title())
        else:
            left = self.auto_left(pr)
            self.root.title(f"{title()}  —  " + (L(f"통계 만들기 · 남은 약 {mins(left)}", f"Making stats · about {mins(left, True)} left")
                                                   if pr.get("single") else
                                                   L(f"연속 재생 {max(i, 1)}/{n} · 남은 약 {mins(left)}",
                                                     f"Auto play {max(i, 1)}/{n} · about {mins(left, True)} left")))
        w = getattr(self, "auto_win", None)
        if w is None or not w.winfo_exists():
            return
        if not self.auto_panel.winfo_ismapped():
            self.auto_panel.pack(fill="x", padx=12, pady=(0, 10), before=self.auto_addbar)
        v = self.auto_pv
        cur = pr.get("cur")
        if done:
            v["big"].set(L(f"끝: {fin}판 돌림", f"Done: {fin} played") + (L(f" (전체 {n}판 중)", f" (of {n})") if fin < n else ""))
            v["now"].set(L(f"걸린 시간 {mins(el)}", f"Took {mins(el, True)}"))
            v["phase"].set(L("자세한 기록: 통계 결과 폴더의 연속재생.log", "Details: 연속재생.log in the results folder"))
            v["time"].set("")
            self.auto_pbar.configure(value=100 if fin >= n else whole)
            self.auto_stop_btn.pack_forget()
        else:
            v["big"].set(L(f"진행 {max(i, 1)} / {n}판", f"Replay {max(i, 1)} of {n}"))
            if cur:
                md = self.idx.get(cur) or {}
                v["now"].set(L("지금: ", "Now: ") + (f"[{md['hero']}]  " if md.get("hero") else "") + pathlib.Path(cur).stem)
            else:
                v["now"].set(L("지금: 준비 중", "Now: getting ready"))
            ph = pr.get("phase") or ""
            if pr.get("end") and (pr.get("loop") or 0) > 0:
                lp, e = pr["loop"] // 16, pr["end"] // 16
                ph += f"  {lp // 60}:{lp % 60:02d} / {e // 60}:{e % 60:02d}"
            v["phase"].set(L("단계: ", "Step: ") + ph)
            left = self.auto_left(pr)
            v["time"].set(L(f"지난 시간 {mins(el)}  ·  남은 예상 약 {mins(left)}  (끝: {time.strftime('%H:%M', time.localtime(time.time() + left))} 쯤)",
                            f"Elapsed {mins(el, True)}  ·  about {mins(left, True)} left  (done around {time.strftime('%H:%M', time.localtime(time.time() + left))})"))
            self.auto_pbar.configure(value=whole)
            if not self.auto_stop_btn.winfo_ismapped():
                self.auto_stop_btn.pack(side="right")
        v["counts"].set(L(f"✔ 같음 {same}   ⚠ 다르게 재생 {diff}   ✖ 실패 {fail}   ·   남음 {max(0, n - fin)}",
                          f"✔ matched {same}   ⚠ differed {diff}   ✖ failed {fail}   ·   left {max(0, n - fin)}"))
        self.auto_rows()

    def auto_rows(self):
        """each row's state in the list while / after a run"""
        pr = getattr(self, "auto_prog", None)
        w = getattr(self, "auto_win", None)
        if not pr or w is None or not w.winfo_exists():
            return
        lt = self.auto_tree
        for k, p in enumerate(self.auto_list):
            iid, f = str(k), str(p)
            if not lt.exists(iid):
                continue
            tg = tuple(x for x in lt.item(iid, "tags") if x == "odd")
            if f == pr.get("cur") and not pr.get("done"):
                lt.item(iid, values=(L("▶ 지금 재생 중", "▶ playing now"),), tags=tg + ("cur",))
            elif f in pr["results"]:
                st = pr["results"][f][0]
                m, t = ((L("✔ 같음", "✔ matched"), "full") if st == "완료" else
                        (L("버그·자료 수집(신고)", "bug / data (report)"), "quick") if st == "다르게 재생됨" else
                        ("✖ " + st, "bad"))
                lt.item(iid, values=(m,), tags=tg + (t,))
            elif f in pr["todo"] and not pr.get("done"):
                lt.item(iid, values=(L("대기", "waiting"),), tags=tg + ("done",))

    # --- one copy at a time · progress window · closing while a run is going
    def running(self):
        return bool(self.job or getattr(self, "auto_stop", None))

    def show_req_poll(self):
        """a second start of the program asked this one to come forward"""
        try:
            if SHOW_REQ.exists():
                SHOW_REQ.unlink()
                r = self.root
                r.deiconify()
                r.lift()
                r.attributes("-topmost", True)
                r.after(400, lambda: r.attributes("-topmost", False))
                r.focus_force()
                if self.running() or getattr(self, "auto_prog", None):
                    self.run_win_show(note=L("프로그램은 하나만 켜집니다 — 이미 켜진 이 창으로 왔습니다",
                                             "Only one copy of the program runs — this is the one already open"))
        except OSError:
            pass
        self.root.after(1000, self.show_req_poll)

    def run_win_show(self, note=""):
        """the progress window: what runs now, each step with its time (starting the game … closing it, tidying),
        elapsed / left and [Stop]. Opened when a run starts; closing it keeps the run going"""
        w = getattr(self, "run_win", None)
        if w is None or not w.winfo_exists():
            w = self.run_win = tk.Toplevel(self.root)
            w.title(L("진행 상황", "Progress") + " · HotS Scrap")
            w.configure(bg=PAL["bg"])
            w.transient(self.root)
            f = ttk.Frame(w, padding=14)
            f.pack(fill="both", expand=True)
            self.rw = {k: tk.StringVar() for k in ("head", "now", "time", "note")}
            ttk.Label(f, textvariable=self.rw["head"], font=(UI_FONT, 12, "bold")).pack(anchor="w")
            ttk.Label(f, textvariable=self.rw["now"], wraplength=520, foreground=MUTED).pack(anchor="w", pady=(2, 8))
            self.rw_steps = tk.Text(f, width=62, height=12, relief="flat", wrap="word", font=(UI_FONT, 10),
                                    bg=PAL["field"], fg=PAL["fg"], highlightthickness=0, padx=8, pady=6, cursor="arrow")
            self.rw_steps.tag_configure("done", foreground=MUTED)
            self.rw_steps.tag_configure("now", foreground=PAL["title"], font=(UI_FONT, 10, "bold"))
            self.rw_steps.tag_configure("bad", foreground=BAD_FG)
            self.rw_steps.pack(fill="both", expand=True)
            self.rw_bar = ttk.Progressbar(f, maximum=100)
            self.rw_bar.pack(fill="x", pady=(8, 2))
            ttk.Label(f, textvariable=self.rw["time"]).pack(anchor="w")
            ttk.Label(f, textvariable=self.rw["note"], wraplength=520, foreground=QUICK_FG).pack(anchor="w", pady=(4, 0))
            row = ttk.Frame(f)
            row.pack(fill="x", pady=(10, 0))
            self.rw_stop = ttk.Button(row, text=L("■ 중단", "■ Stop"), style="Big.TButton", command=self.cancel)
            self.rw_stop.pack(side="left")
            ttk.Button(row, text=L("창 닫기 (하던 일은 계속)", "Close (the run goes on)"), command=w.withdraw).pack(side="right")
            w.protocol("WM_DELETE_WINDOW", w.withdraw)
        if note:
            self.rw["note"].set(note)
        w.deiconify()
        w.lift()
        self.run_win_update()

    def run_win_update(self):
        w = getattr(self, "run_win", None)
        pr = getattr(self, "auto_prog", None)
        if w is None or not w.winfo_exists() or not pr:
            return
        now, done = time.time(), pr.get("done")
        n, i, cur = pr.get("total") or 1, pr.get("i") or 0, pr.get("cur")
        head = (L("통계 만들기", "Make stats") if pr.get("single") else L(f"연속 재생 {max(i, 1)} / {n}판", f"Auto play {max(i, 1)} of {n}"))
        if self.closing:
            head = L("프로그램 끄는 중 — ", "Closing the program — ") + head
        self.rw["head"].set(head + ("  ·  " + L("끝", "done") if done else ""))
        md = self.idx.get(cur) or {} if cur else {}
        self.rw["now"].set((f"[{md['hero']}]  " if md.get("hero") else "") + pathlib.Path(cur).stem if cur else
                           (L("기다리는 중", "Waiting") if not done else ""))
        # the steps of the replay now (or the last one), each with how long it took
        hist = [h for h in pr.get("hist", []) if not cur or h[2] == cur] or pr.get("hist", [])[-12:]
        if hist and hist[0][2] != (cur or hist[-1][2]):
            hist = [h for h in hist if h[2] == hist[-1][2]]
        lines = []
        for k, (t, text, _) in enumerate(hist):
            last = k == len(hist) - 1
            t2 = hist[k + 1][0] if not last else (pr.get("t_end") or now)
            dur = mins(t2 - t) if t2 - t >= 60 else f"{int(t2 - t)}{L('초', 's')}"
            extra = ""
            if last and not done and text in (L("재생 중", "Playing"),) and pr.get("end"):
                lp, e = (pr.get("loop") or 0) // 16, pr["end"] // 16
                extra = f"   {lp // 60}:{lp % 60:02d} / {e // 60}:{e % 60:02d}"
            tag = "now" if last and not done else "done"
            lines.append((("▶ " if tag == "now" else "✔ ") + text + extra + f"   ({dur})", tag))
        if self.closing and self.running():
            lines.append(("… " + L("중단하고 게임을 끈 뒤 임시 파일을 지우면 프로그램이 닫힙니다",
                                   "Stopping, closing the game and removing the temp files, then the program closes"), "now"))
        if done:
            same, diff, fail = self.auto_counts(pr)
            lines.append((L(f"■ 끝 — 같음 {same} · 다르게 재생 {diff} · 실패·중단 {fail}",
                            f"■ Finished — matched {same} · differed {diff} · failed / stopped {fail}"), "bad" if fail else "done"))
        t = self.rw_steps
        t.configure(state="normal")
        t.delete("1.0", "end")
        for text, tag in lines:
            t.insert("end", text + "\n", tag)
        t.configure(state="disabled")
        frac = min(1.0, (pr.get("loop") or 0) / pr["end"]) if pr.get("end") and cur else 0.0
        self.rw_bar.configure(value=100 if done else 100 * (len(pr.get("results", {})) + frac) / max(1, n))
        el = (pr.get("t_end") or now) - pr["t0"]
        self.rw["time"].set(L(f"지난 시간 {mins(el)}", f"Elapsed {mins(el, True)}") + (
            "" if done else L(f"  ·  남은 예상 약 {mins(self.auto_left(pr))}", f"  ·  about {mins(self.auto_left(pr), True)} left")))
        self.rw_stop.configure(state="disabled" if done or not self.running() else "normal")

    def on_close(self):
        """closing the window while a run goes: ask, then stop it, close the game and tidy (shown step by step in the
        progress window) and only then close"""
        if self.closing:
            return
        if not self.running():
            self.root.destroy()
            return
        if not messagebox.askyesno(L("진행 중", "A run is going"), L(
                "통계 만들기가 진행 중입니다.\n중단하고 프로그램을 끌까요?\n\n(게임을 끄고 임시 파일을 지운 뒤 닫힙니다 — 진행 상황 창에 과정이 보입니다)",
                "Stats are being made.\nStop and close the program?\n\n(the game is closed and the temp files removed first — the progress window shows each step)"),
                parent=self.root):
            return
        self.closing = True
        self.cancel()
        self.run_win_show()
        t0 = time.time()

        def wait():
            if self.running() and time.time() - t0 < 90:
                self.run_win_update()
                self.root.after(500, wait)
            else:
                self.root.destroy()
        wait()

    def busy(self, on):
        self.go.configure(state="disabled" if on else "normal")
        self.cancel_btn.configure(state="normal" if on else "disabled")

    def cancel(self):
        if getattr(self, "auto_stop", None):
            pr = getattr(self, "auto_prog", None)
            if pr is not None and not self.auto_stop.is_set():
                pr.setdefault("hist", []).append((time.time(), L("중단 요청 — 지금 단계를 정리하는 중", "Stop asked — tidying the step now"), pr.get("cur")))
                pr["phase"] = pr["hist"][-1][1]
            self.auto_stop.set()
            self.status.set(L("연속 재생을 멈추는 중… (지금 판을 정리하고 끝냄)", "Stopping auto play… (tidying up the current replay)"))
            return
        if self.job:
            job = self.job
            job["collector"].stop.set()
            self.job = None
            drop_run(job["collector"].session, job.get("meta"))
            if job.get("aram"):
                threading.Thread(target=self.cache_back, args=(True,), daemon=True).start()
            threading.Thread(target=self.copy_back, daemon=True).start()
        self.busy(False)
        self.status.set(L("그만뒀습니다 (만든 사본은 게임이 놓아주면 지워집니다)", "Stopped (the copy it made goes once the game lets go of it)"))

    # --- stats run
    def start(self):
        f = self.selected()
        if not f or self.job or str(self.go.cget("state")) == "disabled":
            return
        if self.too_old(f):
            return
        self.solo_go(f)

    def too_old(self, f):
        """a replay whose patch has no stats data: first try to download its pack (old patches are added on the site
        over time; the game itself fetches an old version to play an old replay), else say so in a box and offer
        quick stats. True = stop here (2026-12-09)"""
        try:
            build = build_of(f)
        except Exception:
            return False
        if GD.mode() != "pack" or GD.has(build):
            return False
        bs = GD.builds()
        if bs and build > max(bs):
            return False            # a newer patch: [Make stats] downloads its data on the way
        ver = (self.idx.get(str(f)) or {}).get("ver") or str(build)
        self.status.set(L(f"이 리플레이 패치({ver}) 자료를 받는 중…", f"Downloading the data for this replay's patch ({ver})…"))
        self.root.update_idletasks()
        if GD.fetch(build, timeout=15):
            return False
        msg = L(f"이 리플레이의 패치({ver}, 빌드 {build})용 세부 통계 자료가 아직 없습니다.\n\n"
                f"[간이 통계]로는 점수·레벨·특성·킬/죽음을 볼 수 있습니다. 간이 통계로 만들까요?",
                f"There is no detailed stats data for this replay's patch ({ver}, build {build}) yet.\n\n"
                f"[Quick stats] shows scores, levels, talents and kills / deaths. Make quick stats instead?")
        self.status.set(L(f"패치({ver}) 자료 없음 — 간이 통계만 됩니다", f"No data for patch {ver}: quick stats only"))
        if messagebox.askyesno(L("패치 자료 없음", "No data for this patch"), msg, parent=self.root):
            self.quick()
        return True

    def solo_go(self, f):
        """one replay the same way as auto play: Battle.net start (signed in) or the game's login screen, the game window
        to the front, speed-up key, the end found by itself, the game closed and the temp files tidied (auto_play.py)"""
        if self.job or getattr(self, "auto_stop", None):
            return
        import auto_play
        self.auto_stop = threading.Event()
        self.auto_prog = {"total": 1, "todo": [str(f)], "lens": {str(f): self.auto_secs(f)}, "single": True,
                          "i": 0, "cur": None, "phase": L("시작하는 중", "Starting"), "loop": 0, "end": 0, "t0": time.time(),
                          "item_t0": None, "results": {}, "durs": [], "done": False, "skipped": 0}
        self.busy(True)
        self.bar.configure(value=0)
        self.say(L("통계 만들기: 게임을 켜고(배틀넷 로그인 상태면 바로 들어감) 리플레이를 열어 최고 배속으로 끝까지 재생한 뒤 "
                   "게임을 스스로 끕니다. 도는 동안에는 컴퓨터를 쓰지 마세요 — 멈추려면 [그만두기]",
                   "Make stats: starts the game (signed in at once if the Battle.net app is), opens the replay, plays it to the "
                   "end at top speed and closes the game by itself. Don't use the computer meanwhile — [Stop] ends it"))
        self.auto_tick()
        self.run_win_show(note="")

        def go():
            out = []
            try:
                out = auto_play.run([f], sys.modules[__name__], self.say, self.auto_stop, self.progress, self.auto_prog,
                                    force=True, single=True)
            except Exception:
                traceback.print_exc()
                self.say(L("실패: ", "Failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
            self.auto_stop = None
            self.root.after(0, self.busy, False)
            self.auto_prog["done"] = True
            self.root.after(0, self.refresh)
            st, note = (out[0][1], out[0][2]) if out else ("", "")
            r = OUT_DIR / f"{pathlib.Path(f).stem}.hsd"
            if st in ("완료", "다르게 재생됨") and r.exists():
                self.say(L(f"완료: {r.name} ({r.stat().st_size // 1024} KB) — 게임은 껐습니다. 보기 화면에 열었습니다 "
                           f"(오른쪽 결과 목록에서 언제든 다시 열기)",
                           f"Done: {r.name} ({r.stat().st_size // 1024} KB) — the game is closed. It is open in the viewer "
                           f"(open it again any time from the results list on the right)")
                         + ("" if st == "완료" else chr(10) + L("⚠ 판정: 실제 경기와 다르게 재생됨", "⚠ Check: played differently from the real game")))
                self.root.after(0, self.reveal, r)
            elif st == "그만둠":
                self.say(L("그만뒀습니다 (게임은 껐고 임시 파일은 지웠습니다)", "Stopped (the game is closed and the temp files are gone)"))
            elif st == "건너뜀" and "brawl" in note.lower():
                self.say(L("난투 리플레이는 지원하지 않습니다 ([간이 통계]는 됩니다)", "Brawl replays are not supported ([Quick stats] works)"))
            elif st == "자료없음":
                self.say(L("이 리플레이의 패치용 게임 자료가 아직 올라오지 않았습니다. 올라오면 다시 누르면 받아 옵니다 ([간이 통계]는 지금도 됩니다)",
                           "The game data for this replay's patch is not out yet. Once it is, press again ([Quick stats] works now)"))
            elif st:
                self.say(L("통계 만들기 실패: ", "Make stats failed: ") + note)
        threading.Thread(target=go, daemon=True).start()

    def quick(self):
        """stats from the replay file alone: a few seconds, no game needed"""
        f = self.selected()
        if not f or self.job:
            return
        self.status.set(L("간이 통계 만드는 중: ", "Making quick stats: ") + f.stem)

        def run():
            import hsd
            try:
                out = hsd.save_quick(f, OUT_DIR)
            except Exception as e:
                self.say(L("간이 통계 실패: ", "Quick stats failed: ") + f"{type(e).__name__}: {e}")
                return
            self.say(L(f"간이 통계 완료: {out.name} — 보기 화면에 열었습니다. 자세한 통계는 [통계 만들기]로 재생",
                       f"Quick stats done: {out.name} — opened in the viewer. For detailed stats play it through with [Make stats]"))
            self.root.after(0, self.refresh)
            self.root.after(0, self.reveal, out)
        threading.Thread(target=run, daemon=True).start()

    def make_table(self):
        f = self.selected()
        if not f or self.job:
            return
        if not messagebox.askyesno("번호표 만들기", "고른 리플레이로 allfx 사본을 만들어 엽니다. 게임 시계 1분 10초쯤까지만 "
                                   "재생하면 됩니다(화면 왼쪽 위에 ALLFX DONE). 계속할까요?"):
            return
        self.busy(True)
        threading.Thread(target=self.prepare, args=(f, "allfx"), daemon=True).start()

    def prepare(self, f, variant):
        try:
            import stats_replay
            build = build_of(f)
            nopos = None
            if variant == "full":        # + hero positions every 2 loops when this PC can ("fullpos"; pos_script)
                self.say(L("위치 기록 준비 중… (처음 한 번은 몇 초)", "Getting the position recorder ready… (a few seconds, once)"))
                nopos = PS.ready(build)
                if nopos is None:
                    variant = "fullpos"
            if variant in ("histlimit", "full", "fullpos"):
                if GD.mode() == "pack" and not GD.has(build):
                    self.say(L(f"새 패치(빌드 {build}) 자료를 받는 중…", f"Downloading the data for the new patch (build {build})…"))
                    GD.fetch(build)
                ok, missing = table_ready(build)
                if missing:
                    self.say(L(f"이 리플레이의 패치(빌드 {build})용 게임 자료가 아직 올라오지 않았습니다. 올라오면 프로그램은 그대로 두고 다시 누르면 받아 옵니다 ([간이 통계]는 지금도 됩니다)", f"The game data for this replay's patch (build {build}) is not out yet. Once it is, just press again: the program downloads it by itself ([Quick stats] works now)")
                             if GD.mode() == "pack" else
                             f"이 리플레이의 패치(빌드 {build})용 효과 목록이 없습니다: {', '.join(missing)} — 새 패치는 효과 목록부터 만들어야 합니다")
                    self.root.after(0, self.busy, False)
                    return
                if not ok:
                    self.say(f"빌드 {build}의 효과 번호표가 아직 부족합니다. [번호표 만들기(새 패치)]부터 해 주세요")
                    self.root.after(0, self.busy, False)
                    return
            self.say(L("통계용 사본을 만드는 중… (몇 초)", "Making the stats copy… (a few seconds)"))
            sys.argv = ["donut_app"]
            try:
                copy, meta = stats_replay.main(str(f), False, variant)
            except SystemExit as e:
                msg = str(e)
                self.say(L("난투 리플레이는 지원하지 않습니다 ([간이 통계]는 됩니다)", "Brawl replays are not supported ([Quick stats] works)")
                         if "brawl" in msg.lower() else L("사본 만들기 실패: ", "Could not make the copy: ") + msg)
                self.root.after(0, self.busy, False)
                return
            total = json.loads(pathlib.Path(meta).read_text(encoding="utf-8")).get("total_loops") or 1
            end = 940 if variant == "allfx" else int(total)
            job = {"replay": f, "copy": copy, "meta": meta, "end": end, "variant": variant, "build": build, "nopos": nopos,
                   "aram": stats_replay.is_aram(f)}
            job["collector"] = Collector(lambda loop: self.on_loop(job, loop))
            self.job = job
            made_add(copy)
            import auto_play as AP
            if not AP.game_running() and AP.bnet_ready():     # signed-in Battle.net app: the game starts signed in
                self.say(L("배틀넷 앱으로 게임을 켜는 중… (로그인된 계정으로 바로 들어갑니다, 1~2분)",
                           "Starting the game through the Battle.net app… (signed in already, 1–2 min)"))
                if not AP.launch_game(self.say, L, job["collector"].stop) and not job["collector"].stop.is_set():
                    self.say(L("배틀넷으로 못 켜서 리플레이로 바로 켭니다 (히오스 로그인 화면이 뜨면 로그인)",
                               "Could not start through Battle.net: opening the replay directly (sign in if the game asks)"))
                if job["collector"].stop.is_set():
                    return
            elif not AP.game_running():
                self.say(L("배틀넷 앱이 로그인돼 있지 않아 리플레이로 게임을 켭니다 — 히오스 로그인 화면이 뜨면 로그인해 주세요",
                           "The Battle.net app is not signed in: the replay starts the game — sign in on its login screen"))
            os.startfile(str(copy))
            self.say(L(f"게임에서 사본을 여는 중: {copy.name}", f"Opening the copy in the game: {copy.name}") + chr(10)
                     + ("1분 10초쯤까지 재생해 주세요" if variant == "allfx" else L("배속을 올리고 끝까지 재생해 주세요", "Speed it up and play it to the end"))
                     + (chr(10) + L(f"⚠ 위치정보 추출 불가: {nopos.ko} (나머지 통계는 정상)",
                                    f"⚠ Hero positions unavailable: {nopos.en} (the rest of the stats are fine)") if nopos else ""))
        except Exception:
            traceback.print_exc()
            self.say(L("실패: ", "Failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
            self.root.after(0, self.busy, False)

    def end_watch(self, job):
        """the real game ended (core down) after its last keyframe: no more come before job["end"]. 40 s of quiet in
        the last 50 s of the game = the end (2026-12-08: a Haunted Mines copy stopped at 23:50 of 24:28)"""
        while job is self.job:
            time.sleep(5)
            last = job.get("last")
            if job is self.job and last and last[0] >= job["end"] - 800 and time.time() - last[1] > 40:
                job["collector"].stop.set()
                self.job = None
                threading.Thread(target=self.finish, args=(job,), daemon=True).start()
                return

    def on_loop(self, job, loop):
        if job is not self.job:
            return
        if job.get("last") is None and job["variant"] != "allfx":
            threading.Thread(target=self.end_watch, args=(job,), daemon=True).start()
        job["last"] = (loop, time.time())
        self.progress(min(100, 100 * loop / max(1, job["end"])))
        self.say(L("재생 중… ", "Playing… ") + f"{loop // 16 // 60}:{loop // 16 % 60:02d} / {job['end'] // 16 // 60}:{job['end'] // 16 % 60:02d}"
                 + L(f"   기록 {sum(n for _, n in job['collector'].seen.values())}개", f"   {sum(n for _, n in job['collector'].seen.values())} records"))
        if loop >= job["end"] - 160:
            job["collector"].stop.set()
            self.job = None
            threading.Thread(target=self.finish, args=(job,), daemon=True).start()

    def cache_back(self, after_game):
        """random-hero games: remove the map we put in the Battle.net cache; the game may still hold it -> every 5 s"""
        try:
            import stats_replay
        except Exception:
            return
        for n in range(720):
            res = stats_replay.cleanup_cache()
            if all(ok for _, ok, _ in res):
                return
            if n == 0 and not after_game:
                print("cache map still held by the game, retrying", flush=True)
            time.sleep(5)

    def copy_back(self):
        """the stats copy and its map are no use once the stats are kept: removed when the game lets go of them
        (every 5 s, 1 h; what is still held then goes at the next start)"""
        for _ in range(720):
            busy = bool(self.job or getattr(self, "auto_stop", None))
            left = made_clean(keep=[str(self.job["copy"])] if self.job else ())
            if not busy:
                left += game_maps_clean()
            if not left:
                return
            time.sleep(5)

    def finish(self, job):
        if job.get("aram"):
            threading.Thread(target=self.cache_back, args=(True,), daemon=True).start()
        try:
            job["collector"].save()
            session = job["collector"].session
            if job["variant"] == "allfx":
                import allfx_decode
                self.say("번호표를 채우는 중…")
                new, clash, mixed = allfx_decode.main(job["build"], session)
                self.say(f"번호표 완료: 새 번호 {len(new)}개 (어긋남 {len(clash)}, 애매해서 뺌 {len(mixed)}). 리플레이를 닫고 [통계 만들기]를 하세요")
            else:
                import hsd
                self.say(L("결과를 계산하는 중…", "Computing the result…"))
                f = hsd.save(session, job["meta"], OUT_DIR)
                drop_run(session, job["meta"], kept=f.stem)
                note = job.get("nopos")
                if note is None and job["variant"] == "fullpos" and not job["collector"].loops:
                    note = PS.NoPos("게임에서 위치 기록이 나오지 않음", "the game gave no position records")
                warn = ""
                import stats_replay
                if job["variant"] in stats_replay.OTHERS_LIMIT and not job.get("aram"):
                    try:
                        sus = stats_replay.suspects(job["replay"])
                    except Exception as e:
                        sus = []
                        print("suspects:", e)
                    if sus:
                        warn = chr(10) + L("⚠ 의심 유닛 등장: ", "⚠ Suspect unit types: ") + ", ".join(sus) + L(
                            " — 판정이 '다르게 재생됨'이면 이 유닛의 기록 상한이 원인일 수 있어요",
                            " — if the check says the playback differs, their effect-history limit may be the cause")
                        try:
                            lg = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "suspects.log"
                            with open(lg, "a", encoding="utf-8") as fh:
                                fh.write(chr(9).join((time.strftime("%Y-%m-%d %H:%M"), str(job["variant"]),
                                                      pathlib.Path(job["replay"]).name, ", ".join(sus))) + chr(10))
                        except OSError:
                            pass
                self.say(L(f"완료: {f.name} ({f.stat().st_size // 1024} KB) — 리플레이는 닫아도 됩니다. 보기 화면에 열었습니다 "
                           f"(오른쪽 결과 목록에서 언제든 다시 열기)",
                           f"Done: {f.name} ({f.stat().st_size // 1024} KB) — you can close the replay. It is open in the viewer "
                           f"(open it again any time from the results list on the right)")
                         + (chr(10) + L(f"⚠ 위치정보 추출 불가: {note.ko} — 나머지 통계는 정상입니다",
                                        f"⚠ Hero positions unavailable: {note.en} — the rest of the stats are fine") if note else "") + warn)
                self.root.after(0, self.refresh)
                self.root.after(0, self.reveal, f)
            self.progress(100)
            threading.Thread(target=self.copy_back, daemon=True).start()
        except Exception:
            traceback.print_exc()
            self.say(L("마무리 실패: ", "Finishing failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
        self.root.after(0, self.busy, False)


MADE = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "made_copies.json"   # stats copies to remove


def made_list():
    try:
        return json.loads(MADE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def made_add(path):
    lst = [x for x in made_list() if x != str(path)] + [str(path)]
    MADE.parent.mkdir(parents=True, exist_ok=True)
    MADE.write_text(json.dumps(lst, ensure_ascii=False), encoding="utf-8")


def drop_run(session, meta=None, kept=None):
    """one playback's leftovers once its result is made: the raw keyframe records (kf/<time>), the copy's meta
    (stats/<id>.json) and the built map (work/*_stats.StormMap). kept = the game's name when a result was made: then
    only if its makings are safe in <results>/원본/<game> (hsd.keep), so the result can still be made again."""
    import shutil
    if kept and not (OUT_DIR / "원본" / kept / "records.json.gz").exists():
        return False
    if session:
        shutil.rmtree(session, ignore_errors=True)
    if meta:
        try:
            pathlib.Path(meta).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        import stats_replay; C = stats_replay.C      # via stats_replay: it puts the viewer's convert_replay first on the path
        for q in C.WORK.glob("*_stats.StormMap"):
            q.unlink(missing_ok=True)
    except Exception:
        pass
    return True


def game_maps_clean():
    """the stats maps put in the game folder (Maps\\Heroes\\SinonisReplayMaps\\*_stats_*); one the game holds stays
    -> how many are left. (Only ours: the replay-view program's maps there are left alone.)"""
    left = 0
    try:
        import stats_replay; C = stats_replay.C      # via stats_replay: it puts the viewer's convert_replay first on the path
        for q in (C.GAME / "Maps" / C.MAP_DIR_REL).glob("*_stats_*.StormMap"):
            try:
                q.unlink()
            except OSError:
                left += 1
    except Exception:
        pass
    return left


def leftovers_clean():
    """at start, with nothing playing: every playback's leftovers from before (closed mid-game, crashed, older
    versions): keyframe records, copy metas, built maps -> what was removed"""
    import shutil
    n = 0
    for d in KF.glob("*") if KF.exists() else []:
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
            n += not d.exists()
    try:
        import stats_replay
        for q in stats_replay.META_DIR.glob("*.json"):
            q.unlink(missing_ok=True)
            n += 1
    except Exception:
        pass
    drop_run(None)
    try:          # stats copies an older version (or a run cut off before it listed them) left next to the replays
        import re
        acc = documents() / "Heroes of the Storm" / "Accounts"
        for q in acc.glob("*/*/Replays/Multiplayer/*.StormReplay") if acc.exists() else []:
            if re.search(r" \(통계(-[^)]*)?\)\.StormReplay$", q.name):
                try:
                    q.unlink()
                    n += 1
                except OSError:
                    pass
    except Exception:
        pass
    try:          # the game's own playback snapshots a force-closed game left (GBs)
        import auto_play
        n += bool(auto_play.clean_game_temp())
    except Exception:
        pass
    return n


def made_clean(keep=()):
    """remove the stats copies (\"... (통계-*).StormReplay\" next to the user's replays) this program made; one the
    game still holds open stays listed for the next try -> how many are left"""
    left = []
    for x in made_list():
        q = pathlib.Path(x)
        if x in keep:
            left.append(x)
            continue
        try:
            q.unlink(missing_ok=True)
        except OSError:
            left.append(x)
    try:
        MADE.write_text(json.dumps(left, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return len(left)


def selftest(replay, session, meta, ref=None):
    """--selftest <replay> <kf session> <meta> [<reference .hsd>]: everything but the game itself (the stats copy,
    the result file, the viewer server), logged to selftest.log next to the program"""
    import shutil, urllib.request, hsd
    log = APP_DIR / "selftest.log"
    lines = []

    def say(ok, text):
        lines.append(("OK   " if ok else "FAIL ") + text)
        log.write_text("".join(x + chr(10) for x in lines), encoding="utf-8")

    say(True, f"frozen={FROZEN} mode={GD.mode()} packs={GD.builds()} app={APP_DIR} code={os.environ.get('HOTSDONUT_CODE')} "
             f"from={os.environ.get('HOTSDONUT_CODE_DIR', 'built-in')} exe_new={os.environ.get('HOTSDONUT_EXE_NEW')}")
    try:
        b = build_of(replay)
        say(table_ready(b)[0], f"build {b} ready={table_ready(b)}")
        work = APP_DIR / "_selftest"
        work.mkdir(exist_ok=True)
        copy = work / pathlib.Path(replay).name
        shutil.copyfile(replay, copy)
        import stats_replay
        sys.argv = ["donut_app"]
        out, meta_file = stats_replay.main(str(copy), False, "full")
        say(pathlib.Path(out).exists() and pathlib.Path(meta_file).exists(), f"stats copy {pathlib.Path(out).name}")
        f = hsd.save(session, meta, work)
        say(f.exists(), f"result {f.name} {f.stat().st_size} B")
        if ref:
            strip = lambda o: {k: v for k, v in o.items() if k != "cv"}      # cv: the code that made it
            same = strip(hsd.load(f)) == strip(hsd.load(ref))
            say(same, f"same as reference {pathlib.Path(ref).name}")
        url = hsd.serve(work)
        lst = json.loads(urllib.request.urlopen(url + "list.json", timeout=5).read())
        page = urllib.request.urlopen(url, timeout=5).read()
        say(any(x["name"] == f.name for x in lst) and b"decodeHsd" in page, f"viewer server {url} list={len(lst)}")
    except Exception:
        say(False, traceback.format_exc())
    return log


SHOW_REQ = pathlib.Path(os.environ["LOCALAPPDATA"]) / "SinonisReplay" / "show.req"   # "come forward" from a 2nd start
_MUTEX = None


def single_instance():
    """True when no other copy of the program runs. Otherwise the running one is asked to come forward (it watches
    SHOW_REQ and then also opens its progress window if a run is going) and False is returned: only one copy at a time"""
    global _MUTEX
    import ctypes
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.SetLastError(0)
    _MUTEX = k32.CreateMutexW(None, False, "Local\\SinonisHotSDonutApp")
    if k32.GetLastError() != 183:          # ERROR_ALREADY_EXISTS
        return True
    try:
        SHOW_REQ.parent.mkdir(parents=True, exist_ok=True)
        SHOW_REQ.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass
    heads, found = ("리플레이 세부 통계", "Replay Detailed Stats"), []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(h, _):
        n = u32.GetWindowTextLengthW(h)
        if n and u32.IsWindowVisible(h):
            t, c = ctypes.create_unicode_buffer(n + 1), ctypes.create_unicode_buffer(64)
            u32.GetWindowTextW(h, t, n + 1)
            u32.GetClassNameW(h, c, 64)
            if c.value == "TkTopLevel" and t.value.startswith(heads):
                found.append(h)
        return True
    u32.EnumWindows(each, 0)
    for h in found[:1]:
        u32.ShowWindow(h, 9)               # SW_RESTORE
        u32.SetForegroundWindow(h)
    return False


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        selftest(*sys.argv[i + 1:i + 5])
        return
    if "--quick" in sys.argv:          # HotSDonut.exe --quick <replay> [out dir]: quick stats, result in quick.log
        i = sys.argv.index("--quick")
        import hsd, traceback
        log = APP_DIR / "quick.log"
        try:
            out = hsd.save_quick(pathlib.Path(sys.argv[i + 1]), sys.argv[i + 2] if len(sys.argv) > i + 2 else OUT_DIR)
            log.write_text(f"OK {out} {out.stat().st_size} B mode={GD.mode()}", encoding="utf-8")
        except Exception:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        return
    global LANG
    if not single_instance():              # already running: that window comes forward instead
        return
    dpi_aware()
    root = tk.Tk()
    style_ui(root)
    try:
        root.iconbitmap(default=str(HERE / "donut.ico"))     # the HotS Scrap icon, on every window
    except Exception:
        pass
    s = settings()
    LANG = s.get("lang") or windows_lang()
    if not s.get("fixed"):                 # ask at every start until "always start in this language" is ticked
        root.withdraw()
        LANG, fixed = ask_lang(root, LANG, False)
        save_settings(lang=LANG, fixed=fixed)
        root.deiconify()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
