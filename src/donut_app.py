# 리플레이 세부 통계 (HotSDonut.exe): 히오스를 켜고(로그인) 이 창에서 리플레이를 고르면
#   1) 원본은 그대로 두고 통계용 사본(full: 모든 유닛이 피해 기록을, 영웅은 치유 기록도 끝까지 남김)을 만들고
#   2) 실행 중인 게임에서 그 사본을 열고 (배속은 게임에서 직접)
#   3) 재생하는 동안 게임이 10초마다 쓰는 저장 지점(TempKeyFrameP1)을 모두 읽어 기록을 합치고
#   4) 끝까지 재생되면 경기 파일(<리플레이>.hsd, hsd.py)을 만들고, 보기 사이트(hotscrap.com/donut)와 그 파일을
#      선택한 탐색기를 엽니다(파일을 사이트에 끌어다 놓으면 됨).
# 게임 자료: 개발 PC 는 추출 원본, 배포판은 packs/<빌드>.pack.gz (gamedata.py). 새 패치는 묶음이 있어야 함.
# 개발 PC 에서만: 패치가 바뀌어 효과 번호표가 없으면 [번호표 만들기] (allfx 사본을 1분쯤 재생).
#   pythonw donut_app.py
import os, sys, time, json, ctypes, pickle, pathlib, threading, traceback, datetime, webbrowser, urllib.parse
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import effect_history as EH       # noqa: E402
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
    """the player's name in his own replay (the toon folder's number is his toon id); kept in the settings"""
    names = settings().get("acc_names", {})
    if key in names:
        return names[key]
    name = ""
    try:
        import timeline as T
        reg, _, _, tid = key.split("/")[1].split("-")
        det = T.protocol.decode_replay_details(T.mpyq.MPQArchive(str(replay)).read_file("replay.details"))
        for pl in det["m_playerList"]:
            if pl["m_toon"]["m_id"] == int(tid) and pl["m_toon"]["m_region"] == int(reg):
                name = pl["m_name"].decode("utf-8", "replace")
    except Exception:
        pass
    if name:
        names[key] = name
        save_settings(acc_names=names)
    return name


def account_label(key, items):
    toon = key.split("/")[1]
    reg, tid = toon.split("-")[0], toon.split("-")[-1]
    name = account_name(key, items[0][1]) or "?"
    last = time.strftime("%Y-%m-%d", time.localtime(items[0][0]))
    return L(f"{name}  ({REGION.get(reg, reg)} {tid})  — {len(items)}판, 마지막 {last}",
             f"{name}  ({REGION.get(reg, reg)} {tid})  — {len(items)} games, last {last}")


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
                        EH.merge(self.seen, EH.parse(f.read_bytes()))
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


class App:
    def __init__(self, root):
        self.root, self.job = root, None
        self.server = None
        root.geometry("840x640")
        self.status = tk.StringVar()
        self.accs = accounts()
        self.picked = []                  # files from [Pick a file…], on top of the list
        s = settings()
        keys = [k for k, _ in self.accs]
        # the account last chosen, else the one played last; "" = every account
        self.acc = s.get("account") if s.get("account") in keys + [""] else (keys[0] if keys else "")
        self.done_only = tk.BooleanVar(value=bool(s.get("done_only")))
        self.items = []
        self.ui()
        threading.Thread(target=self.renew, daemon=True).start()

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
        if done and not self.job:
            self.say(L(f"새 계산 방식으로 지난 경기 {done}개를 다시 만들었습니다 (통계 결과 폴더)",
                       f"Remade {done} past game(s) with the new calculation (results folder)"))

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
        ttk.Label(head, wraplength=640, text=L(
            "히오스를 켜고 로그인한 상태에서 리플레이를 고르고 [통계 만들기]를 누르세요. 게임에서 통계용 사본이 열리면 "
            "배속(x8)을 올리고 끝까지 재생하면 됩니다. 끝나면 보기 사이트와 결과 파일을 고른 탐색기가 열립니다(파일을 사이트에 끌어다 놓기). "
            "원본은 건드리지 않습니다." + chr(10) +
            "[간이 통계]는 게임 없이 리플레이 파일만 읽어 몇 초 만에 점수·레벨·특성·킬/죽음을 보여 줍니다(기술별 나눔 없음).",
            "With Heroes of the Storm running and logged in, pick a replay and press [Make stats]. When the game opens the "
            "stats copy, speed it up (x8) and play it to the end; the viewer site and Explorer with the result file open "
            "(drop the file on the site). The original replay is "
            "not touched." + chr(10) +
            "[Quick stats] reads the replay file alone, without the game, in seconds: scores, levels, talents, kills / deaths "
            "(no split by skill).")).pack(side="left", anchor="w")
        ar = ttk.Frame(top)
        ar.pack(fill="x", pady=(8, 0))
        ttk.Label(ar, text=L("계정", "Account")).pack(side="left")
        total = sum(len(v) for _, v in self.accs)
        self.acc_keys = [""] + [k for k, _ in self.accs]
        labels = [L(f"모든 계정 ({len(self.accs)}개, {total}판)", f"All accounts ({len(self.accs)}, {total} games)")] + \
                 [account_label(k, v) for k, v in self.accs]
        self.acc_box = ttk.Combobox(ar, state="readonly", values=labels, width=58)
        self.acc_box.current(self.acc_keys.index(self.acc) if self.acc in self.acc_keys else 0)
        self.acc_box.pack(side="left", padx=6)
        self.acc_box.bind("<<ComboboxSelected>>", lambda e: self.pick_account())
        ttk.Checkbutton(ar, text=L("결과 있는 경기만", "Only games with results"), variable=self.done_only,
                        command=lambda: (save_settings(done_only=self.done_only.get()), self.fill())).pack(side="left", padx=6)
        self.lst = tk.Listbox(top, height=16, activestyle="none")
        self.lst.bind("<Double-Button-1>", lambda e: self.view())
        b = GD.builds() if GD.mode() == "pack" else []
        if b:
            ttk.Label(top, foreground="#777", text=L(f"받아 둔 패치(빌드): {', '.join(map(str, b))} — 새 패치는 [통계 만들기]를 누를 때 자료를 저절로 받아 옵니다",
                                                     f"Patches on this PC (build): {', '.join(map(str, b))} — a new patch's data is downloaded by itself when you press [Make stats]")).pack(anchor="w")
        self.lst.pack(fill="both", expand=True, pady=8)
        self.fill()
        row = ttk.Frame(top)
        row.pack(fill="x")
        self.go = ttk.Button(row, text=L("통계 만들기", "Make stats"), command=self.start)
        self.go.pack(side="left")
        ttk.Button(row, text=L("간이 통계 (재생 없이)", "Quick stats (no playback)"), command=self.quick).pack(side="left", padx=6)
        ttk.Button(row, text=L("결과 보기", "View result"), command=self.view).pack(side="left", padx=6)
        ttk.Button(row, text=L("파일 고르기…", "Pick a file…"), command=self.pick).pack(side="left")
        self.cancel_btn = ttk.Button(row, text=L("그만두기", "Stop"), command=self.cancel, state="normal" if self.job else "disabled")
        self.cancel_btn.pack(side="left")
        if self.job:
            self.go.configure(state="disabled")
        if GD.mode() == "dev":
            ttk.Button(row, text="번호표 만들기(새 패치)", command=self.make_table).pack(side="left", padx=6)
        ttk.Button(row, text=L("결과 폴더", "Results folder"), command=lambda: os.startfile(OUT_DIR) if OUT_DIR.exists() else None).pack(side="right")
        ttk.Button(row, text=L("결과 목록", "All results"), command=lambda: self.show(None)).pack(side="right", padx=6)
        ttk.Label(top, textvariable=self.status, wraplength=770, foreground="#444").pack(anchor="w", pady=(8, 0))
        self.bar = ttk.Progressbar(top, maximum=100)
        self.bar.pack(fill="x", pady=4)
        ttk.Label(top, wraplength=770, foreground="#777", text=L(
            "칼바람 나락·난투 리플레이는 [통계 만들기]를 지원하지 않습니다(간이 통계는 됨). "
            "결과 페이지 맨 위에 실제 경기와 같은지(리플레이에 저장된 점수와 비교)가 표시됩니다.",
            "ARAM / brawl replays can't use [Make stats] (quick stats work). The top of the result page tells whether the "
            "playback matched the real game (compared with the scores saved in the replay).")).pack(anchor="w")
        site = ttk.Label(top, wraplength=770, foreground="#1a5fb4", cursor="hand2", text=L(
            f".hsd 결과는 [결과 보기], exe 옆 '{VIEWER}', 또는 사이트 hotscrap.com/donut 에서 열립니다(폰 포함) — 누르면 사이트 열기",
            f"Open .hsd results with [View result], '{VIEWER}' next to the exe, or on the site hotscrap.com/donut (phones too) — click to open"))
        site.pack(anchor="w", pady=(4, 0))
        site.bind("<Button-1>", lambda e: webbrowser.open("https://hotscrap.com/donut/"))
        new = os.environ.get("HOTSDONUT_EXE_NEW")
        if new:            # only a change the downloaded code can't make needs a new exe (launcher.py)
            up = ttk.Label(top, wraplength=770, foreground="#c01c28", cursor="hand2", text=L(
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
        sel = self.lst.curselection()
        return self.items[sel[0]] if sel else None

    def pick_account(self):
        self.acc = self.acc_keys[self.acc_box.current()]
        save_settings(account=self.acc)
        self.fill()

    def fill(self, limit=300):
        """the replay list of the chosen account; a game with a result is marked (✔ full stats, ○ quick stats)"""
        keep = self.selected()
        if self.acc:
            rows = dict(self.accs).get(self.acc, [])
        else:                             # every account: newest first, a game kept by two accounts once
            seen, rows = set(), []
            for t in sorted((t for _, v in self.accs for t in v), key=lambda t: -t[0]):
                if t[1].name not in seen:
                    seen.add(t[1].name)
                    rows.append(t)
        rows = [(None, p) for p in self.picked] + rows
        if self.done_only.get():
            rows = [t for t in rows if result_of(t[1])]
        rows = rows[:limit]
        self.items = [p for _, p in rows]
        self.lst.delete(0, "end")
        for i, (mt, p) in enumerate(rows):
            r = result_of(p)
            mark = "" if not r else L("   ✔ 세부 통계", "   ✔ full stats") if not r.stem.endswith("(간이)") else L("   ○ 간이 통계", "   ○ quick stats")
            when = L("(선택)", "(picked)") if mt is None else time.strftime("%m-%d %H:%M", time.localtime(mt))
            self.lst.insert("end", f"{when}   {p.stem}{mark}")
            if r:
                self.lst.itemconfig(i, foreground="#1a7f37" if not r.stem.endswith("(간이)") else "#8a6d00")
        if not rows:
            self.lst.insert("end", L("  (결과 있는 경기가 없습니다)", "  (no games with results)") if self.done_only.get()
                            else L("  (리플레이가 없습니다)", "  (no replays)"))
        at = self.items.index(keep) if keep in self.items else 0 if self.items else None
        if at is not None:
            self.lst.selection_set(at)
            self.lst.see(at)

    def view(self):
        """the chosen game's result in the viewer (made before: full stats, else quick stats)"""
        f = self.selected()
        if not f:
            return
        r = result_of(f)
        if r:
            self.show(r)
            self.status.set(L(f"결과 여는 중: {r.name}", f"Opening the result: {r.name}"))
        else:
            self.status.set(L("이 경기는 아직 결과가 없습니다 — [통계 만들기] 또는 [간이 통계]를 먼저 하세요",
                              "No result for this game yet — use [Make stats] or [Quick stats] first"))

    def show(self, hsd_file):
        """open the viewer (local server on 127.0.0.1) at one game, or at the list of past games"""
        import hsd
        if not self.server:
            self.server = hsd.serve(OUT_DIR)
        url = self.server + f"?lang={LANG}" + (f"&f=files/{urllib.parse.quote(hsd_file.name)}" if hsd_file else "")
        webbrowser.open(url)

    def reveal(self, f):
        """a finished game: the viewer site, and the file selected in Explorer to drop on it"""
        webbrowser.open("https://hotscrap.com/donut/")
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(f)])
        except Exception:
            pass

    def pick(self):
        acc = documents() / "Heroes of the Storm" / "Accounts"
        start = acc / self.acc / "Replays" / "Multiplayer" if self.acc else acc     # the chosen account's replays
        f = filedialog.askopenfilename(initialdir=str(start if start.exists() else acc),
                                       filetypes=[("Heroes replay", "*.StormReplay")])
        if f:
            f = pathlib.Path(f)
            if f not in self.picked:
                self.picked.insert(0, f)
            self.lst.selection_clear(0, "end")
            self.fill()
            self.lst.selection_clear(0, "end")
            if f in self.items:
                self.lst.selection_set(self.items.index(f))

    def busy(self, on):
        self.go.configure(state="disabled" if on else "normal")
        self.cancel_btn.configure(state="normal" if on else "disabled")

    def cancel(self):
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
            self.say(L(f"간이 통계 완료: {out.name} — 열린 사이트에 이 파일을 끌어다 놓거나 [경기 파일 열기]로 여세요. 자세한 통계는 [통계 만들기]로 재생",
                       f"Quick stats done: {out.name} — drop this file on the site that opened or press [Open game file] there. For detailed stats play it through with [Make stats]"))
            self.root.after(0, self.fill)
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
            if variant in ("histlimit", "full"):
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
                self.say(L("칼바람 나락·난투 리플레이는 지원하지 않습니다 ([간이 통계]는 됩니다)", "ARAM / brawl replays are not supported ([Quick stats] works)")
                         if "brawl" in msg.lower() else L("사본 만들기 실패: ", "Could not make the copy: ") + msg)
                self.root.after(0, self.busy, False)
                return
            total = json.loads(pathlib.Path(meta).read_text(encoding="utf-8")).get("total_loops") or 1
            end = 940 if variant == "allfx" else int(total)
            job = {"replay": f, "copy": copy, "meta": meta, "end": end, "variant": variant, "build": build}
            job["collector"] = Collector(lambda loop: self.on_loop(job, loop))
            self.job = job
            os.startfile(str(copy))
            self.say(L(f"게임에서 사본을 여는 중: {copy.name}", f"Opening the copy in the game: {copy.name}") + chr(10)
                     + ("1분 10초쯤까지 재생해 주세요" if variant == "allfx" else L("배속을 올리고 끝까지 재생해 주세요", "Speed it up and play it to the end")))
        except Exception:
            traceback.print_exc()
            self.say(L("실패: ", "Failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
            self.root.after(0, self.busy, False)

    def on_loop(self, job, loop):
        if job is not self.job:
            return
        self.progress(min(100, 100 * loop / max(1, job["end"])))
        self.say(L("재생 중… ", "Playing… ") + f"{loop // 16 // 60}:{loop // 16 % 60:02d} / {job['end'] // 16 // 60}:{job['end'] // 16 % 60:02d}"
                 + L(f"   기록 {sum(n for _, n in job['collector'].seen.values())}개", f"   {sum(n for _, n in job['collector'].seen.values())} records"))
        if loop >= job["end"] - 160:
            job["collector"].stop.set()
            self.job = None
            threading.Thread(target=self.finish, args=(job,), daemon=True).start()

    def finish(self, job):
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
                self.say(L(f"완료: {f.name} ({f.stat().st_size // 1024} KB) — 리플레이는 닫아도 됩니다. 열린 사이트(hotscrap.com/donut)에 "
                           f"이 파일을 끌어다 놓거나 [경기 파일 열기]로 여세요 (파일은 탐색기에 선택해 둠)",
                           f"Done: {f.name} ({f.stat().st_size // 1024} KB) — you can close the replay. Drop this file on the site "
                           f"that opened (hotscrap.com/donut) or press [Open game file] there (the file is selected in Explorer)"))
                self.root.after(0, self.fill)
                self.root.after(0, self.reveal, f)
            self.progress(100)
        except Exception:
            traceback.print_exc()
            self.say(L("마무리 실패: ", "Finishing failed: ") + traceback.format_exc(limit=2).splitlines()[-1])
        self.root.after(0, self.busy, False)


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
