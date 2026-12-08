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
    ttk.Label(f, foreground="#777", text="나중에 [언어 / Language] 버튼으로 바꿀 수 있습니다  /  Change it later with the [언어 / Language] button").pack(pady=(4, 0))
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
        except Exception:
            traceback.print_exc()


class App:
    def __init__(self, root):
        self.root, self.job = root, None
        self.server = None
        root.geometry("1120x700")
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
        self.ui()
        threading.Thread(target=self.renew, daemon=True).start()
        threading.Thread(target=self.index_all, daemon=True).start()
        threading.Thread(target=self.cache_back, args=(False,), daemon=True).start()   # a random-hero map left in the cache
        threading.Thread(target=self.copy_back, daemon=True).start()   # stats copies left from before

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
        if n == total:
            self.fill()
            if not self.job:
                self.status.set(L(f"리플레이 {total}개 정보를 읽었습니다 (맵·영웅 거르기 준비됨)",
                                  f"Read {total} replays (map / hero filters ready)"))
        elif not self.job:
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
        if not self.job:
            self.status.set(L("대기 중", "Ready"))
        top = ttk.Frame(root, padding=10)
        top.pack(fill="both", expand=True)
        head = ttk.Frame(top)
        head.pack(fill="x")
        ttk.Button(head, text="언어 / Language", command=self.change_lang).pack(side="right", anchor="n")
        ttk.Label(head, wraplength=960, text=L(
            "히오스를 켜고 로그인한 상태에서 리플레이를 고르고 [통계 만들기]를 누르세요. 게임에서 통계용 사본이 열리면 "
            "배속(x8)을 올리고 끝까지 재생하면 됩니다. 끝나면 결과가 보기 화면(hotscrap.com, 안 되면 내부 화면)에 바로 열립니다. "
            "원본은 건드리지 않습니다." + chr(10) +
            "[간이 통계]는 게임 없이 리플레이 파일만 읽어 몇 초 만에 점수·레벨·특성·킬/죽음을 보여 줍니다(기술별 나눔 없음).",
            "With Heroes of the Storm running and logged in, pick a replay and press [Make stats]. When the game opens the "
            "stats copy, speed it up (x8) and play it to the end; the result opens in the viewer (hotscrap.com, else the "
            "built-in one). The original replay is "
            "not touched." + chr(10) +
            "[Quick stats] reads the replay file alone, without the game, in seconds: scores, levels, talents, kills / deaths "
            "(no split by skill).")).pack(side="left", anchor="w")
        b = GD.builds() if GD.mode() == "pack" else []
        if b:
            ttk.Label(top, foreground="#777", text=L(f"받아 둔 패치(빌드): {', '.join(map(str, b))} — 새 패치는 [통계 만들기]를 누를 때 자료를 저절로 받아 옵니다",
                                                     f"Patches on this PC (build): {', '.join(map(str, b))} — a new patch's data is downloaded by itself when you press [Make stats]")).pack(anchor="w")
        pw = ttk.PanedWindow(top, orient="horizontal")
        pw.pack(fill="both", expand=True, pady=8)
        # left: the replay folders, one per account (click to open), and their replays
        lf = ttk.Frame(pw)
        lh = ttk.Frame(lf)
        lh.pack(fill="x")
        ttk.Label(lh, text=L("리플레이", "Replays"), font=("", 10, "bold")).pack(side="left")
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
        fb = ttk.Frame(lf)
        fb.pack(fill="x", pady=(4, 4))
        ttk.Label(fb, text=L("검색", "Search")).pack(side="left")
        se = ttk.Entry(fb, textvariable=self.q, width=24)
        se.pack(side="left", padx=(4, 8))
        ttk.Combobox(fb, textvariable=self.f_kind, state="readonly", width=14,
                     values=[L(ko, en) for ko, en, _ in self.KIND]).pack(side="left", padx=(0, 4))
        self.cb_map = ttk.Combobox(fb, textvariable=self.f_map, state="readonly", width=14)
        self.cb_map.pack(side="left", padx=(0, 4))
        fb = ttk.Frame(lf)                 # second row: who / hero / when / patch, then [검색]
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
        ttk.Label(lf, foreground="#777", text=L("조건을 모두 고른 뒤 [검색] (또는 Enter)  ·  글자: 리플레이 이름·맵·영웅·선수 이름 (띄어 쓰면 모두 맞는 것)  ·  영웅: 내가 한 / 우리 팀 / 상대 팀 / 아무나",
                                               "Set every condition, then [Search] (or Enter)  ·  Text: replay name, map, hero, player name (words: all must match)  ·  Hero: played by me / my team / enemy team / anyone")).pack(anchor="w")
        self.tree = ttk.Treeview(lf, columns=("info",), selectmode="browse")
        self.tree.heading("#0", text=L("계정 / 리플레이", "Account / replay"), anchor="w")
        self.tree.heading("info", text=L("정보 · 결과", "Info · result"), anchor="w")
        self.tree.column("#0", width=330, stretch=True)
        self.tree.column("info", width=290, stretch=False)
        self.tree.tag_configure("acc", font=("", 9, "bold"))
        self.tree.tag_configure("full", foreground="#1a7f37")
        self.tree.tag_configure("quick", foreground="#8a6d00")
        ys = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewOpen>>", lambda e: self.opened())
        self.tree.bind("<Double-Button-1>", self.double)
        self.tree.bind("<F2>", lambda e: self.rename())
        menu = tk.Menu(self.tree, tearoff=0)
        menu.add_command(label=L("계정 이름 바꾸기…", "Rename account…"), command=self.rename)
        menu.add_command(label=L("이 계정 폴더 열기", "Open this account's folder"), command=self.open_acc_folder)

        def popup(e):
            row = self.tree.identify_row(e.y)
            if row:
                self.tree.selection_set(row)
                self.tree.focus(row)
                menu.tk_popup(e.x_root, e.y_root)
        self.tree.bind("<Button-3>", popup)
        pw.add(lf, weight=3)
        # right: the results folder (.hsd)
        rf = ttk.Frame(pw)
        rh = ttk.Frame(rf)
        rh.pack(fill="x")
        ttk.Label(rh, text=L("처리된 결과 (.hsd)", "Results (.hsd)"), font=("", 10, "bold")).pack(side="left")
        ttk.Button(rh, text=L("폴더", "Folder"), command=lambda: os.startfile(OUT_DIR) if OUT_DIR.exists() else None).pack(side="right")
        ttk.Button(rh, text=L("열기", "Open"), command=self.open_result).pack(side="right", padx=4)
        self.res = ttk.Treeview(rf, columns=("kind", "when"), selectmode="browse")
        self.res.heading("#0", text=L("경기", "Game"), anchor="w")
        self.res.heading("kind", text=L("종류", "Kind"), anchor="w")
        self.res.heading("when", text=L("만든 때", "Made"), anchor="w")
        self.res.column("#0", width=260, stretch=True)
        self.res.column("kind", width=60, stretch=False)
        self.res.column("when", width=90, stretch=False)
        self.res.tag_configure("full", foreground="#1a7f37")
        self.res.tag_configure("quick", foreground="#8a6d00")
        rs = ttk.Scrollbar(rf, orient="vertical", command=self.res.yview)
        self.res.configure(yscrollcommand=rs.set)
        rs.pack(side="right", fill="y")
        self.res.pack(fill="both", expand=True)
        self.res.bind("<Double-Button-1>", lambda e: self.open_result())
        self.res.bind("<Return>", lambda e: self.open_result())
        pw.add(rf, weight=2)
        self.fill()
        self.fill_results()
        row = ttk.Frame(top)
        row.pack(fill="x")
        self.go = ttk.Button(row, text=L("통계 만들기", "Make stats"), command=self.start)
        self.go.pack(side="left")
        ttk.Button(row, text=L("간이 통계 (재생 없이)", "Quick stats (no playback)"), command=self.quick).pack(side="left", padx=6)
        ttk.Button(row, text=L("결과 보기", "View result"), command=self.view).pack(side="left", padx=6)
        ttk.Button(row, text=L("파일 고르기…", "Pick a file…"), command=self.pick).pack(side="left")
        self.auto_btn = ttk.Button(row, text=L("연속 재생…", "Auto play…"), command=self.auto)
        self.auto_btn.pack(side="left", padx=6)
        self.cancel_btn = ttk.Button(row, text=L("그만두기", "Stop"), command=self.cancel, state="normal" if self.job else "disabled")
        self.cancel_btn.pack(side="left")
        if self.job:
            self.go.configure(state="disabled")
        if GD.mode() == "dev":
            ttk.Button(row, text="번호표 만들기(새 패치)", command=self.make_table).pack(side="left", padx=6)
        ttk.Button(row, text=L("결과 목록 (웹)", "All results (web)"), command=lambda: self.show(None)).pack(side="right")
        ttk.Label(top, textvariable=self.status, wraplength=1080, foreground="#444").pack(anchor="w", pady=(8, 0))
        self.bar = ttk.Progressbar(top, maximum=100)
        self.bar.pack(fill="x", pady=4)
        ttk.Label(top, wraplength=1080, foreground="#777", text=L(
            "[통계 만들기]는 일반 전장과 무작위 경기를 지원합니다. 난투 리플레이는 간이 통계만 됩니다. "
            "결과 페이지 맨 위에 실제 경기와 같은지(리플레이에 저장된 점수와 비교)가 표시됩니다.",
            "[Make stats] supports normal maps and random-hero (ARAM) games; brawl replays get quick stats only. The top of "
            "the result page tells whether the playback matched the real game (compared with the scores saved in the replay).")).pack(anchor="w")
        site = ttk.Label(top, wraplength=1080, foreground="#1a5fb4", cursor="hand2", text=L(
            f".hsd 결과는 [결과 보기], exe 옆 '{VIEWER}', 또는 사이트 hotscrap.com/donut 에서 열립니다(폰 포함) — 누르면 사이트 열기",
            f"Open .hsd results with [View result], '{VIEWER}' next to the exe, or on the site hotscrap.com/donut (phones too) — click to open"))
        site.pack(anchor="w", pady=(4, 0))
        site.bind("<Button-1>", lambda e: webbrowser.open("https://hotscrap.com/donut/"))
        new = os.environ.get("HOTSDONUT_EXE_NEW")
        if new:            # only a change the downloaded code can't make needs a new exe (launcher.py)
            up = ttk.Label(top, wraplength=1080, foreground="#c01c28", cursor="hand2", text=L(
                f"새 프로그램 v{new} 이 나왔습니다 (지금 v{os.environ.get('HOTSDONUT_EXE')}) — 누르면 받는 페이지(Releases) 열기",
                f"A new program v{new} is out (this is v{os.environ.get('HOTSDONUT_EXE')}) — click to open the download page (Releases)"))
            up.pack(anchor="w", pady=(4, 0))
            up.bind("<Button-1>", lambda e: webbrowser.open("https://github.com/SIN0NIS/hots-scrap-replay-stats/releases/latest"))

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
        for f in files:
            k = kind_of(f)
            name = f.stem[:-4].rstrip() if k == "quick" else f.stem
            t.insert("", "end", iid=f.name, text=name, tags=(k,),
                     values=(L("세부", "full") if k == "full" else L("간이", "quick"),
                             time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime))))
        if not files:
            t.insert("", "end", iid="-", text=L("(아직 없습니다)", "(none yet)"))

    def refresh(self):
        """after a result was written: the marks on the left and the list on the right"""
        for iid, p in self.paths.items():
            m, tg = self.mark(p)
            if self.tree.parent(iid) != "picked":
                k = iid.rsplit("/", 1)[0]
                _, (m,), tg = self.row(k, 0, p, self.tree.parent(iid) == "")
            self.tree.item(iid, values=(m,), tags=tg)
        self.fill_results()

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

    def auto(self):
        """several replays, one after another, with no one at the keyboard (auto_play.py)"""
        if self.job or getattr(self, "auto_stop", None):
            return
        acc = documents() / "Heroes of the Storm" / "Accounts"
        k = self.account_of_selection() or self.acc
        start = acc / k / "Replays" / "Multiplayer" if k else acc
        fs = filedialog.askopenfilenames(title=L("연속 재생할 리플레이 고르기 (Ctrl·Shift 로 여러 개)",
                                                 "Replays to auto play (Ctrl / Shift for several)"),
                                         initialdir=str(start if start.exists() else acc),
                                         filetypes=[("Heroes replay", "*.StormReplay")])
        fs = [pathlib.Path(f) for f in fs if not any(s in pathlib.Path(f).stem for s in SKIP)]
        if not fs:
            return
        if not messagebox.askyesno(L("연속 재생", "Auto play"), L(
                f"{len(fs)}개를 하나씩 자동으로 재생합니다.\n\n"
                "· 게임이 꺼져 있으면 배틀넷 앱으로 켭니다 (배틀넷 앱이 켜져 있고 로그인돼 있어야 함).\n"
                "· 판마다 게임 창이 앞에 뜨고 배속 키(숫자패드 +)가 눌리며, 한 판이 끝나면 게임을 끄고 다음 판에서 다시 켭니다.\n"
                "· 도는 동안에는 컴퓨터를 쓰지 마세요. 멈추려면 [그만두기].\n"
                "· 이미 '실제 경기와 같음' 결과가 있는 판은 건너뜁니다.\n\n계속할까요?",
                f"Plays {len(fs)} replays one after another.\n\n"
                "· If the game is not running it is started through the Battle.net app (which must be running and signed in).\n"
                "· Each time the game window comes to the front and the speed key (numpad +) is pressed; after each replay "
                "the game is closed and started again for the next.\n"
                "· Don't use the computer meanwhile. [Stop] ends it.\n"
                "· Replays that already have a result that matches the real game are skipped.\n\nGo on?")):
            return
        import auto_play
        self.auto_stop = threading.Event()
        self.busy(True)
        self.auto_btn.configure(state="disabled")
        self.bar.configure(value=0)

        def go():
            try:
                auto_play.run(fs, sys.modules[__name__], self.say, self.auto_stop, self.progress)
            except Exception:
                traceback.print_exc()
                self.say(L("연속 재생 실패: ", "Auto play failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
            self.auto_stop = None
            self.root.after(0, self.busy, False)
            self.root.after(0, lambda: self.auto_btn.configure(state="normal"))
            self.root.after(0, self.refresh)
        threading.Thread(target=go, daemon=True).start()

    def busy(self, on):
        self.go.configure(state="disabled" if on else "normal")
        self.cancel_btn.configure(state="normal" if on else "disabled")

    def cancel(self):
        if getattr(self, "auto_stop", None):
            self.auto_stop.set()
            self.status.set(L("연속 재생을 멈추는 중… (지금 판을 정리하고 끝냄)", "Stopping auto play… (tidying up the current replay)"))
            return
        if self.job:
            self.job["collector"].stop.set()
            self.job = None
        self.busy(False)
        self.status.set(L("그만뒀습니다", "Stopped"))

    # --- stats run
    def start(self):
        f = self.selected()
        if not f or self.job:
            return
        self.busy(True)
        self.bar.configure(value=0)
        threading.Thread(target=self.prepare, args=(f, "full"), daemon=True).start()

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
        """the stats copy is no use once its stats are kept: removed when the game lets go of it (every 5 s, 1 h)"""
        for _ in range(720):
            if not made_clean(keep=[str(self.job["copy"])] if self.job else ()):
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
    root = tk.Tk()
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
