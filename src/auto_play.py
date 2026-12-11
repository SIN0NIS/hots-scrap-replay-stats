"""연속 재생 / Auto play: 고른 리플레이를 하나씩 자동으로 재생해 세부 통계를 만든다 (donut_app 의 [연속 재생…]).

한 판마다: 통계 사본 -> (게임이 꺼져 있으면) 배틀넷 앱으로 게임 켜기 -> 사본 열기 -> 첫 키프레임이 오면 배속
(숫자패드 + 4번) -> 끝까지 재생 -> 결과 저장 -> 게임 끄기 -> 임시 파일(사본·맵 사본) 지우기 -> 다음.
- 게임을 리플 파일로 직접 켜면 히오스 자체 로그인 화면이 뜬다. 배틀넷 앱(--exec="launch Hero")으로 켜면 배틀넷에
  로그인된 계정으로 바로 들어간다 (어느 계정이든 리플 재생엔 상관없음). 2026-12-08 확인.
- 배틀넷 앱이 꺼져 있거나 로그인 창이 떠 있으면(bnet_ready 거짓) 리플 파일로 바로 켜고(히오스 로그인 화면) 사용자가
  로그인할 때까지 LOGIN_WAIT 기다린다 — 판마다 게임을 끄므로 판마다 로그인해야 한다.
- 리플이 끝난 화면(MVP)에서는 게임이 새 리플 파일을 받지 않아서 판마다 게임을 끈다.
- 실제 경기가 끝나면(코어 파괴) 마지막 키프레임 뒤로는 키프레임이 안 온다: 끝 50초 안에서 40초 조용하면 끝으로 본다.
진행 기록: 통계 결과/연속재생.log (판마다 한 줄). 이미 '실제 경기와 같음' 결과가 있는 판은 건너뛴다.
(시험 사본 세부통계_죽음기록보존 의 batch_play.py 를 프로그램 안으로 옮긴 것)
"""
import os, sys, time, json, ctypes, pathlib, subprocess, traceback
from ctypes import wintypes

GAME_EXE = "HeroesOfTheStorm_x64.exe"
BNET = pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Battle.net" / "Battle.net.exe"
SPEED_TAPS = 4                 # 숫자패드 + 를 몇 번 누를지 (1x -> 최고 배속)
SCAN_NUMPAD_PLUS = 0x4E
MENU_WAIT = 60                 # 배틀넷으로 켠 뒤 메인 화면까지 (초)
REOPEN_AT = 150                # 리플을 열었는데 이만큼 첫 키프레임이 없으면 게임을 다시 켜고 한 번 더 연다 (초)
FIRST_KF_WAIT = 6 * 60         # 그래도 첫 키프레임이 없으면 실패 (초)
STALL = 4 * 60                 # 재생 중 키프레임이 이만큼 안 오면 멈춘 것 (초)
LOGIN_WAIT = 10 * 60           # 히오스 로그인 화면으로 켰을 때 사용자가 로그인하고 재생이 시작되기까지 (초)
NO_GAME = "게임을 못 켬 (배틀넷 앱이 켜져 있고 로그인돼 있는지 확인)"
NO_PLAY = "재생이 시작되지 않음 (게임이 로그인 화면에 있거나 리플레이를 안 받음)"
NO_START = (NO_GAME, NO_PLAY)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def key(scan, up):
    inp = INPUT(type=1, ki=KEYBDINPUT(0, scan, 0x8 | (0x2 if up else 0), 0, 0))     # SCANCODE (+ KEYUP)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def exe_of(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        n = wintypes.DWORD(len(buf))
        return buf.value.lower() if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        kernel32.CloseHandle(h)


def game_window():
    found = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and exe_of(hwnd).endswith(GAME_EXE.lower()):
            found.append(hwnd)
            return False
        return True
    user32.EnumWindows(PROC(cb), 0)
    return found[0] if found else None


def game_in_front():
    return exe_of(user32.GetForegroundWindow()).endswith(GAME_EXE.lower())


def bring_game():
    w = game_window()
    if w and not game_in_front():
        key(0x38, False)                              # Alt 한 번: 다른 창이 앞을 뺏는 것 허용
        key(0x38, True)
        user32.ShowWindow(w, 9)
        user32.SetForegroundWindow(w)
        time.sleep(1.0)
    return game_in_front()


def speed_up():
    if not bring_game():
        return False
    for _ in range(SPEED_TAPS):
        if not game_in_front():
            return False
        key(SCAN_NUMPAD_PLUS, False)
        time.sleep(0.05)
        key(SCAN_NUMPAD_PLUS, True)
        time.sleep(0.4)
    return True


def game_running():
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    return GAME_EXE.lower() in out.lower()


def kill_game():
    # its launcher too: a HeroesSwitcher left from a start that was cut off blocks the next start (2026-12-08)
    subprocess.run(["taskkill", "/IM", "HeroesSwitcher_x64.exe", "/F"], capture_output=True, creationflags=0x08000000)
    for _ in range(30):
        if not game_running():
            return True
        subprocess.run(["taskkill", "/IM", GAME_EXE, "/F"], capture_output=True, creationflags=0x08000000)
        time.sleep(2)
    return not game_running()


def running(exe):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    return exe.lower() in out.lower()


def bnet_login_window():
    """a visible Battle.net window asking to sign in ("Battle.net 로그인" / "Battle.net Login")"""
    found = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and exe_of(hwnd).endswith("battle.net.exe"):
            t = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, t, 256)
            if any(x in t.value.lower() for x in ("로그인", "login", "log in", "sign in")):
                found.append(t.value)
        return True
    user32.EnumWindows(PROC(cb), 0)
    return bool(found)


def bnet_ready():
    """the Battle.net app is here, running and signed in (no sign-in window): the game can be started through it"""
    try:
        return BNET.exists() and running("Battle.net.exe") and not bnet_login_window()
    except Exception:
        return False


def launch_direct(path, say, L, stop=None):
    """no signed-in Battle.net: the replay file starts the game itself (its own login screen) -> "direct" / False"""
    os.startfile(str(path))
    say(L("배틀넷 앱이 로그인돼 있지 않아 리플레이로 게임을 켭니다 — 히오스 로그인 화면이 뜨면 로그인해 주세요",
          "The Battle.net app is not signed in: the replay starts the game — sign in on the game's login screen"))
    for _ in range(60):
        if game_running() or (stop is not None and stop.is_set()):
            break
        time.sleep(2)
    return "direct" if game_running() else False


def launch_game(say, L, stop=None, direct=None):
    """게임을 배틀넷 앱으로 켠다. 프로세스가 안 뜨면 실행기를 정리하고 한 번 더, 뜨면 창이 보일 때까지 + MENU_WAIT.
    배틀넷이 로그인돼 있지 않고 direct(리플 파일)가 있으면 그 파일로 바로 켠다 -> "direct".
    게임이 히오스 자체 로그인 화면에 머무는 경우는 여기서 알 수 없다: 리플 첫 키프레임이 안 오는 것으로 잡힌다."""
    if game_running():
        return True
    if not bnet_ready():
        if direct is not None:
            return launch_direct(direct, say, L, stop)
        say(L(f"배틀넷 앱이 꺼져 있거나 로그인돼 있지 않음: {BNET}", f"The Battle.net app is not running or not signed in: {BNET}"))
        return False
    for attempt in (1, 2):
        subprocess.Popen([str(BNET), "--exec=launch Hero"], creationflags=0x08000000)
        say(L(f"배틀넷으로 게임을 켜는 중… ({attempt}번째)", f"Starting the game through Battle.net… (try {attempt})"))
        for _ in range(60):                      # 2분: 배틀넷이 막 켜지는 중이면 오래 걸린다
            time.sleep(2)
            if game_running() or (stop is not None and stop.is_set()):
                break
        if game_running():
            break
        kill_game()                              # 남은 실행기(HeroesSwitcher)까지 정리하고 한 번 더
    else:
        return False
    for _ in range(60):                          # 게임 창이 보일 때까지 (최대 2분)
        if game_window() or not game_running():
            break
        time.sleep(2)
    if not game_running():
        return False
    say(L(f"게임이 켜졌습니다 — 메인 화면까지 {MENU_WAIT}초 기다림", f"The game is up — waiting {MENU_WAIT} s for the main menu"))
    time.sleep(MENU_WAIT)
    return game_running()


def preflight(say, L):
    """시작 전 확인: 배틀넷 앱이 로그인돼 있으면 그걸로 켜고, 아니면 판마다 히오스 로그인 화면으로 켠다고 알린다"""
    if game_running() or bnet_ready():
        return True
    say(L("배틀넷 앱이 로그인돼 있지 않아 히오스 로그인으로 진행합니다: 판마다 게임이 로그인 화면으로 켜지니 로그인해 주세요 "
          "(배틀넷 앱에 로그인해 두면 자동으로 넘어갑니다)",
          "The Battle.net app is not signed in, so each replay starts at the game's own login screen: sign in each time "
          "(sign in to the Battle.net app to make it hands-free)"))
    time.sleep(4)
    return True


def clean_game_temp():
    """the game's own playback files in %TEMP%/Heroes of the Storm (TempKeyFrameP1 = a ~15 MB snapshot every 10 s,
    1.5 GB for a 12 min game): the game clears them when it quits by itself, not after taskkill -> bytes removed.
    Only with the game closed: it writes there while playing"""
    if game_running():
        return 0
    n = 0
    base = pathlib.Path(os.environ.get("TEMP", "")) / "Heroes of the Storm"
    if not os.environ.get("TEMP") or not base.is_dir():
        return 0
    for d in list(base.glob("TempKeyFrame*")) + list(base.glob("TempReadReplay*")):
        for q in d.glob("*") if d.is_dir() else []:
            try:
                if q.is_file():
                    s = q.stat().st_size
                    q.unlink()
                    n += s
            except OSError:
                pass
    return n


def clean_agents():
    """Battle.net's update helper (C:/ProgramData/Battle.net/Agent/Agent.exe): one more is left running each time
    Battle.net starts the game and none of them quits (147 piled up over 5 days, ~26 MB each, and Battle.net then
    stopped starting the game, 2026-12-10). Keeps the newest one (Battle.net starts another when it needs it),
    stops the rest -> how many. Only with the game closed."""
    if game_running():
        return 0
    ps = ("Get-CimInstance Win32_Process -Filter \"name='Agent.exe'\" | "
          "Where-Object { $_.ExecutablePath -like '*\\Battle.net\\Agent\\*' } | Sort-Object CreationDate | "
          "Select-Object -SkipLast 1 | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "
          "$_.ProcessId }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                             text=True, timeout=60, creationflags=0x08000000).stdout
        return sum(1 for x in out.split() if x.isdigit())
    except Exception:
        return 0


def clean_maps():
    """Maps\\Heroes\\SinonisReplayMaps 의 맵 사본 (게임이 꺼진 뒤라야 지워짐)"""
    try:
        import stats_replay; C = stats_replay.C      # via stats_replay: it puts the viewer's convert_replay first on the path
        for q in (C.GAME / "Maps" / C.MAP_DIR_REL).glob("*_stats_*.StormMap"):
            try:
                q.unlink()
            except OSError:
                pass
    except Exception:
        pass


def check_of(path):
    try:
        import hsd
        c = hsd.load(path).get("check") or [None, ""]
        return c[0], (c[1] if len(c) > 1 else "")
    except Exception:
        return None, ""


def game_secs(f):
    """the game's length in seconds (replay header), 0 when unreadable"""
    try:
        import timeline as T
        arc = T.mpyq.MPQArchive(str(f))
        return T.protocol.decode_replay_header(arc.header["user_data_header"]["content"])["m_elapsedGameLoops"] / 16
    except Exception:
        return 0


# a replay's wall time ~ OVERHEAD + its length / PLAY_SPEED (2026-12-08 runs: a 12-min game took ~3 min at x8);
# the window then scales it by how long the finished ones really took
OVERHEAD, PLAY_SPEED = 95, 8


def run(files, A, say, stop, on_progress=None, prog=None, force=False, single=False):
    """files: replay paths; A: the donut_app module; say(text); stop: threading.Event; prog: a dict the window reads
    (total / todo / lens / i / cur / phase / loop / end / t0 / item_t0 / results / durs / done) -> [(name, state, note)]
    force: also replays that already have a matching result; single: one replay from [통계 만들기] (no summary here)"""
    L = A.L
    prog = {} if prog is None else prog
    log_file = A.OUT_DIR / "연속재생.log"

    def log(*cols):
        line = "\t".join([time.strftime("%Y-%m-%d %H:%M")] + [str(c) for c in cols])
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(log_file, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    todo = [pathlib.Path(f) for f in files
            if force or not ((r := A.OUT_DIR / f"{pathlib.Path(f).stem}.hsd").exists() and check_of(r)[0])]
    skipped = len(files) - len(todo)
    out = []
    prog.update(total=len(todo), todo=[str(f) for f in todo], skipped=skipped, i=0, cur=None, phase="", loop=0, end=0,
                lens={str(f): game_secs(f) for f in todo}, t0=time.time(), item_t0=None, results={}, durs=[], done=False)
    if todo and not preflight(say, L):
        prog["done"] = True
        return out
    no_start = 0              # 게임/리플이 연달아 안 켜진 판 수: 2판이면 로그인 문제로 보고 멈춘다
    kernel32.SetThreadExecutionState(0x80000000 | 0x1)      # 돌리는 동안 절전 막기
    try:
        for i, f in enumerate(todo, 1):
            if stop.is_set():
                break
            if no_start >= 2:
                say(L("두 판 연속으로 게임이 켜지지 않거나 리플레이가 시작되지 않아 멈췄습니다.\n"
                      "배틀넷 앱에 로그인돼 있는지, 게임이 로그인 화면에서 멈춰 있지 않은지 확인한 뒤 다시 [연속 재생…]을 눌러 주세요 "
                      "(끝난 판은 건너뜁니다)",
                      "Stopped: the game did not start, or the replay did not begin, twice in a row.\n"
                      "Check that the Battle.net app is signed in and the game is not stuck on its login screen, then press "
                      "[Auto play…] again (finished replays are skipped)"))
                kill_game()
                break
            head = f.stem if single else f"[{i}/{len(todo)}] {f.stem}"
            prog.update(i=i, cur=str(f), item_t0=time.time(), loop=0, end=0)
            phase(prog, L("준비", "Preparing"))
            try:
                st, note = one(f, A, lambda t: say(head + "\n" + t), stop, on_progress, prog)
            except Exception as e:
                traceback.print_exc()
                kill_game()
                st, note = "실패", f"{type(e).__name__}: {e}"
            phase(prog, L("임시 파일 정리 중", "Tidying the temp files"))
            A.made_clean()
            clean_maps()
            clean_game_temp()
            clean_agents()
            log(st, f.name, note)
            out.append((f.name, st, note))
            prog["results"][str(f)] = (st, note)
            phase(prog, L("이 판 끝", "This replay done"))
            if st != "그만둠":
                prog["durs"].append((prog["lens"].get(str(f), 0), time.time() - prog["item_t0"]))
            no_start = no_start + 1 if note in NO_START else 0
    finally:
        kernel32.SetThreadExecutionState(0x80000000)
        prog.update(done=True, cur=None, t_end=time.time())
    if single:
        return out
    ok = sum(1 for _, s, _ in out if s == "완료")
    say(L(f"연속 재생 끝: {len(out)}판 중 실제 경기와 같음 {ok}판", f"Auto play done: {ok} of {len(out)} played as the real game")
        + (L(f" (이미 결과가 있어 건너뜀 {skipped}판)", f" ({skipped} skipped: already done)") if skipped else "")
        + "\n" + "\n".join(f"  {'✔' if s == '완료' else '⚠'} {n} — {s}" for n, s, _ in out)
        + "\n" + L(f"자세한 기록: {log_file}", f"Details: {log_file}"))
    return out


def phase(prog, text):
    """the step now (shown in the program's progress window); every change is kept in prog["hist"] with its time
    and replay, so a short step (closing the game, tidying) is listed even if the window looked away meanwhile"""
    if prog.get("phase") != text:
        prog.setdefault("hist", []).append((time.time(), text, prog.get("cur")))
    prog["phase"] = text


def one(f, A, say, stop, on_progress, prog=None):
    import stats_replay, hsd
    L = A.L
    prog = {} if prog is None else prog
    run = {"session": None, "meta": None, "kept": None}      # what to tidy away after this replay
    build = A.build_of(f)
    if A.GD.mode() == "pack" and not A.GD.has(build):
        say(L(f"새 패치(빌드 {build}) 자료를 받는 중…", f"Downloading the data for build {build}…"))
        A.GD.fetch(build)
    ok, missing = A.table_ready(build)
    if missing or not ok:
        return "자료없음", f"빌드 {build} 자료 없음"
    variant = "fullpos" if A.PS.ready(build) is None else "full"
    phase(prog, L("통계용 사본 만드는 중", "Making the stats copy"))
    say(L("통계용 사본을 만드는 중…", "Making the stats copy…"))
    sys.argv = ["donut_app"]
    try:
        copy, meta = stats_replay.main(str(f), False, variant)
    except SystemExit as e:
        return "건너뜀", f"사본 못 만듦: {e}"
    A.made_add(copy)
    run["meta"] = meta
    end = int(json.loads(pathlib.Path(meta).read_text(encoding="utf-8")).get("total_loops") or 1)
    aram = stats_replay.is_aram(f)
    st = {"loop": -1, "at": time.time()}
    prog["end"] = end

    def on_loop(loop):
        if loop > st["loop"]:
            st["loop"], st["at"] = loop, time.time()
            prog["loop"] = loop
            phase(prog, L("재생 중", "Playing"))

    try:
        col = A.Collector(on_loop)
        run["session"] = col.session
        bnet = game_running() or bnet_ready()
        phase(prog, L("게임 켜는 중 (배틀넷)", "Starting the game (Battle.net)") if bnet else
              L("게임 켜는 중 — 히오스 로그인 화면에서 로그인해 주세요", "Starting the game — sign in on its login screen"))
        mode = launch_game(say, L, stop, direct=copy)
        if not mode:
            col.stop.set()
            return "실패", NO_GAME
        if mode != "direct":
            phase(prog, L("게임에서 리플레이 여는 중", "Opening the replay in the game"))
            os.startfile(str(copy))
        say(L("게임에서 사본을 여는 중…", "Opening the copy in the game…"))
        # signed in by hand on the game's login screen: no restarting it meanwhile, and longer to wait
        t0, sped, result, reopened = time.time(), False, None, mode == "direct"
        first_wait = LOGIN_WAIT if mode == "direct" else FIRST_KF_WAIT + REOPEN_AT + MENU_WAIT
        try:
            while True:
                time.sleep(3)
                if stop.is_set():
                    result = ("그만둠", "사용자가 멈춤")
                    break
                if st["loop"] >= end - 160:
                    break
                if st["loop"] < 0:
                    if not reopened and time.time() - t0 > REOPEN_AT:     # 게임이 다른 화면이라 안 받음
                        say(L("리플레이가 안 열려서 게임을 다시 켭니다", "The replay did not open: restarting the game"))
                        kill_game()
                        reopened = True
                        if launch_game(say, L, stop):
                            os.startfile(str(copy))
                        continue
                    if time.time() - t0 > first_wait:
                        result = ("실패", NO_PLAY)
                        break
                    continue
                if not sped:
                    sped = speed_up()
                if st["loop"] >= end - 800 and time.time() - st["at"] > 40:
                    break           # 실제 경기가 끝남 (코어 파괴): 더 오지 않음
                if time.time() - st["at"] > STALL:
                    result = ("실패", f"재생 멈춤 ({st['loop'] // 16 // 60}분 {st['loop'] // 16 % 60}초에서)")
                    break
                if on_progress:
                    on_progress(min(100, 100 * st["loop"] / max(1, end)))
                say(L("재생 중… ", "Playing… ") + f"{st['loop'] // 16 // 60}:{st['loop'] // 16 % 60:02d} / {end // 16 // 60}:{end // 16 % 60:02d}")
        finally:
            col.stop.set()
        if result:
            return result
        col.save()
        phase(prog, L("결과 계산 중", "Computing the result"))
        say(L("결과를 계산하는 중…", "Computing the result…"))
        out = hsd.save(col.session, meta, A.OUT_DIR)
        run["kept"] = out.stem
        same, text = check_of(out)
        return ("완료" if same else "다르게 재생됨"), f"{out.name} | {str(text)[:160]}"
    finally:
        phase(prog, L("게임 끄는 중", "Closing the game"))
        kill_game()
        try:
            A.drop_run(run["session"], run["meta"], kept=run["kept"])    # records / meta / built map of this replay
        except Exception:
            pass
        if aram:
            try:
                stats_replay.cleanup_cache()
            except Exception:
                pass
