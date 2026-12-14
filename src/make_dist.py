# Builds the shipped program: 배포/dist/HotSDonut/HotSDonut.exe (PyInstaller, one folder) + the viewer page, and the
# signed code pack of the same code (배포/code: code-<version>.zip + latest.json, served at hotscrap.com/donut/code/).
#   python make_dist.py            the exe + its code pack       (packs/<build>.pack.gz must exist: make_pack.py)
#   python make_dist.py --code     only a new code pack: every exe out there takes it at its next start (launcher.py)
# The exe starts in launcher.py (with codesign.py the only files a code pack can't replace); bump EXE_VERSION only
# when a new exe is released (a launcher change: also LAUNCHER in launcher.py and MIN_LAUNCHER here).
# Only the files the pack-mode pipeline needs are staged (no game extraction, no calibration tools); the replay
# writer comes from the published camera tool (hots_replay_view/tools: convert_replay, mpqwrite, StormLib.dll).
import sys, re, json, time, shutil, hashlib, zipfile, pathlib, subprocess

HERE = pathlib.Path(__file__).resolve().parent
VIEWER = HERE if (HERE / "mpqwrite.py").exists() else HERE.parents[1] / "hots_replay_view" / "tools"   # repo: alongside
OUT = HERE.parent / "배포"
STAGE = OUT / "stage"
NAME = "HotSDonut"
EXE_VERSION = "1.0.2"      # the newest released exe (a code pack tells older exes about it)
MIN_LAUNCHER = 1           # the loader version this code needs (launcher.LAUNCHER)
EXE_ONLY = ["launcher.py", "codesign.py"]
# modules a later code pack may import: the exe holds only what its own code imports, so the standard library a
# future version might want is built in now
STDLIB = ["csv", "statistics", "decimal", "fractions", "heapq", "bisect", "dataclasses", "typing", "enum", "uuid", "hmac",
          "secrets", "base64", "zlib", "lzma", "bz2", "tarfile", "zipfile", "tempfile", "glob", "fnmatch", "difflib",
          "textwrap", "string", "html", "html.parser", "xml.etree.ElementTree", "xml.dom.minidom", "http.server",
          "http.client", "urllib.request", "urllib.parse", "ssl", "socket", "selectors", "concurrent.futures", "queue",
          "subprocess", "ctypes", "ctypes.wintypes", "winreg", "array", "cmath", "random", "calendar", "locale",
          "unicodedata", "copy", "pprint", "pickle", "logging", "logging.handlers", "inspect", "importlib.util",
          "contextlib", "weakref", "operator", "collections.abc", "argparse", "platform", "getpass", "mimetypes",
          "sqlite3", "struct", "itertools", "functools", "shutil", "webbrowser", "tkinter", "tkinter.ttk",
          "tkinter.filedialog", "tkinter.messagebox", "tkinter.simpledialog", "tkinter.font", "tkinter.scrolledtext",
          "tkinter.colorchooser"]

SOURCES = ["donut_app.py", "gamedata.py", "effect_history.py", "hsd.py", "make_donut.py", "adjust.py", "cc_table.py",
           "replay_analyze.py", "timeline.py", "stats.py", "stats_check.py", "stats_replay.py", "effect_buttons.py",
           "make_view.py", "icons.py", "versioned.py", "kf_pos.py", "kf_score.py", "heal_cands.py", "heal_cut.py", "survive.py", "heal_sources.json", "score_rules.json", "coverage.json", "verified_effects.json", "pos_script.py", "dth_script.py", "auto_play.py", "replay_events.py", "quest_table.py", "quest_extra.py", "quest_rules.json", "minion_stats.py", "minion_track.py",
           "vendor/CascExtractor.exe", "vendor/LICENSE-CascExtractor.txt", "hero_portraits.json", "donut.ico", "vendor/mpyq.py", "vendor/protocol91756.py", "vendor/decoders.py"]
# the 2D replay page's own parser (hotscrap.com/replay), kept in the site repo: the .hsd's "rv" (hsd._add_rv)
SITE_TOOLS = HERE.parents[2] / "hots_scrap" / "tools"
FROM_SITE = ["make_rv.py"]
FROM_VIEWER = ["convert_replay.py", "mpqwrite.py", "vendor/StormLib.dll", "vendor/LICENSE-StormLib.txt",
               "vendor/LICENSE-mpyq.txt"]
README = """리플레이 세부 통계 (HotSDonut)

1. 히오스를 켜고 로그인합니다.
2. HotSDonut.exe 를 실행해 리플레이를 고르고 [통계 만들기]를 누릅니다.
3. 게임에서 통계용 사본이 열리면 배속(x8)을 올려 끝까지 재생합니다.
4. 끝나면 "통계 결과" 폴더에 <경기>.hsd 파일이 생기고, 보기 사이트(https://hotscrap.com/donut/)와 그 파일을 선택한
   탐색기가 열립니다. 파일을 사이트에 끌어다 놓거나 [경기 파일 열기]로 여세요.

- 원본 리플레이는 건드리지 않습니다(옆에 "(통계-full)" 사본이 생김). 게임의 Maps 폴더에 통계용 맵 사본이 생깁니다.
- [간이 통계 (재생 없이)]: 게임 없이 리플레이 파일만 읽어 몇 초 만에 점수·레벨·특성·킬/죽음(기술별 나눔 없음).
- 언어: 시작할 때 고름("다음부터 이 언어로만 시작" 을 체크하면 묻지 않음). [언어 / Language] 버튼으로 언제든 바꿈.
- .hsd 파일은 경기당 수십 KB 입니다. 보기 화면(세부 통계 보기.html)에 끌어다 놓으면 다른 PC 에서도 열립니다.
  설치 없이 사이트에서도 열 수 있습니다(폰 포함): https://hotscrap.com/donut/
- 새 판은 https://github.com/SIN0NIS/hots-scrap-replay-stats/releases 에서 받습니다.
- 새 패치: 프로그램을 새로 받을 필요 없음. [통계 만들기]를 누르면 그 패치 자료(약 0.8MB)를 hotscrap.com 에서 저절로 받아 옵니다
  (%LOCALAPPDATA%\\SinonisReplay\\packs 에 저장). 자료가 아직 안 올라왔으면 [간이 통계]만 됩니다. 인터넷이 안 되면 받은 <빌드>.pack.gz 를
  exe 옆 packs 폴더에 넣어도 됩니다.
- [통계 만들기]는 일반 전장과 무작위 경기를 지원합니다. 난투 리플레이는 간이 통계만 됩니다.
- 통계에는 오차가 있을 수 있습니다. 결과 페이지 맨 위 판정이 ✔ 인 경기는 영웅 피해가 리플레이에 저장된 점수와 대개 ±3% 안에서 맞습니다.
  ⚠(다르게 재생됨) 경기는 재생된 경기 기준 값이라 실제와 다를 수 있습니다.
- 비공식 도구입니다. 게임 메모리는 건드리지 않고, 리플레이 사본과 게임이 스스로 쓰는 임시 저장 파일만 읽습니다.
  무작위 경기는 고친 맵을 Battle.net 캐시 폴더에 새 파일로 잠깐 넣었다가 결과가 나오면 지웁니다(원래 파일은 그대로).
"""
README_EN = """Replay Detailed Stats (HotSDonut)

1. Start Heroes of the Storm and log in.
2. Run HotSDonut.exe, pick a replay and press [Make stats].
3. When the game opens the stats copy, speed it up (x8) and play it to the end.
4. A <game>.hsd file is made in the "통계 결과" (results) folder; the viewer site (https://hotscrap.com/donut/) and
   Explorer with that file selected open: drop the file on the site or press [Open game file] there.

[Quick stats (no playback)] reads the replay file alone, in seconds and without the game: scores, levels,
talents, kills / deaths (no split by skill or target).

- The original replay is not touched (a "(통계-full)" copy appears next to it); a stats copy of the map is put in
  the game's Maps folder.
- A .hsd file is a few tens of KB. Drop it on the viewer page (세부 통계 보기.html) to open it on another PC.
  Or open it on the site, nothing to install (phones too): https://hotscrap.com/donut/
- New versions: https://github.com/SIN0NIS/hots-scrap-replay-stats/releases
- Language: chosen at start ("Always start in this language" skips the question); change it any time with the
  [언어 / Language] button. The viewer page has its own 한국어 / English button.
- New patch: no new program needed. [Make stats] downloads that patch's data (about 0.8 MB) from hotscrap.com by
  itself (saved in %LOCALAPPDATA%\\SinonisReplay\\packs). Until it is out, only quick stats work. Offline, a
  <build>.pack.gz can be put in a "packs" folder next to the exe. Quick stats work for any patch.
- [Make stats] supports normal maps and random-hero (ARAM) games; brawl replays get quick stats only.
- The stats can be off a little. When the check at the top of the result page is ✔, hero damage matches the score saved in
  the replay, mostly within ±3%. A ⚠ (played differently) game shows the replayed game, which may differ from the real one.
- Unofficial tool. It does not touch game memory; it reads only the replay copy and the save files the game writes by
  itself. For a random-hero game it puts the edited map into the Battle.net cache folder as a new file for a while and
  removes it once the result is made (the original files stay as they are).
"""


def stage():
    if STAGE.exists():                            # empty it (the folder itself may be some shell's cwd)
        for x in STAGE.iterdir():
            shutil.rmtree(x) if x.is_dir() else x.unlink()
    for rel in SOURCES:
        (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / rel, STAGE / rel)
    # the newest game-data pack of each build (its "made"): the viewer marks a .hsd made with an older pack (2026-12-11)
    import gzip as _gz
    made = {}
    for f in sorted((HERE / "packs").glob("*.pack.gz")):
        with _gz.open(f) as g:
            m = re.search(rb'"made":\s*"([^"]+)"', g.read(4000))
        if m:
            made[f.name.split(".")[0]] = m.group(1).decode()
    (STAGE / "packs_made.json").write_text(json.dumps(made), encoding="utf-8")
    for rel in FROM_VIEWER:                       # the viewer's versions win (stats_replay imports these)
        (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(VIEWER / rel, STAGE / rel)
    for rel in FROM_SITE:
        shutil.copyfile(SITE_TOOLS / rel, STAGE / rel)
    (STAGE / "packs").mkdir(parents=True)
    packs = sorted((HERE / "packs").glob("*.pack.gz"))
    if not packs:          # still works: the program downloads the pack of each patch it meets (gamedata.fetch)
        print("note: no packs built in (python make_pack.py <build>); the exe will download them")
    for p in packs:
        shutil.copyfile(p, STAGE / "packs" / p.name)
    for rel in EXE_ONLY:
        shutil.copyfile(HERE / rel, STAGE / rel)
    return packs


KEEP = {"통계 결과"}                                # the user's results live next to the exe: never touched


def running():
    """a HotSDonut.exe started from this build folder (it locks the files); copies elsewhere (a user's download) don't"""
    ps = (f"Get-CimInstance Win32_Process -Filter \"Name='{NAME}.exe'\" | ForEach-Object {{ $_.ExecutablePath }}")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, errors="ignore").stdout
    root = str(OUT.resolve()).lower()
    return any(line.strip().lower().startswith(root) for line in out.splitlines())


def version_file(code):
    (STAGE / "code_version.json").write_text(json.dumps({"code": code, "exe": EXE_VERSION}), encoding="utf-8")


def codepack(code):
    """the staged code as a signed code pack: 배포/code/code-<code>.zip + latest.json (codesign.KEYFILE needed)"""
    sys.path.insert(0, str(HERE))
    import codesign
    key = codesign.load_key()
    out = OUT / "code"
    out.mkdir(parents=True, exist_ok=True)
    z = out / f"code-{code}.cpk"            # a zip (*.zip files are kept out of the site repo)
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in sorted(STAGE.rglob("*")):
            rel = f.relative_to(STAGE).as_posix()
            if f.is_file() and not rel.startswith("packs/") and rel not in EXE_ONLY and "__pycache__" not in rel:
                zf.write(f, rel)
    man = {"code": code, "zip": z.name, "sha256": hashlib.sha256(z.read_bytes()).hexdigest(),
           "min_launcher": MIN_LAUNCHER, "exe": EXE_VERSION, "made": time.strftime("%Y-%m-%d %H:%M")}
    man["sig"] = codesign.sign(codesign.canonical(man), key)
    import launcher
    assert codesign.verify(codesign.canonical(man), man["sig"], launcher.PUBKEY), "the key is not the exe's key"
    (out / "latest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    for old in out.glob("code-*.*"):
        if old != z:
            old.unlink()
    print(z, f"{z.stat().st_size // 1024} KB", "code", code)
    return z


def code_only():
    """a new code pack for the exes out there (no new exe)"""
    stage()
    code = int(time.strftime("%Y%m%d%H%M"))
    version_file(code)
    return codepack(code)


def build():
    if running():
        raise SystemExit(f"{NAME}.exe 가 실행 중: 닫고 다시 (실행 중엔 파일이 잠겨 반쯤 지워짐)")
    packs = stage()
    code = int(time.strftime("%Y%m%d%H%M"))
    version_file(code)
    mods = sorted({pathlib.Path(r).stem for r in SOURCES + FROM_VIEWER + FROM_SITE if r.endswith(".py")})
    sep = ";"
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir", "--name", NAME,
            "--icon", str(STAGE / "donut.ico"),
            "--distpath", str(OUT / "build_dist"), "--workpath", str(OUT / "build"), "--specpath", str(OUT),
            "--paths", str(STAGE), "--paths", str(STAGE / "vendor"),
            *(["--add-data", f"{STAGE / 'packs'}{sep}packs"] if packs else []),
            "--add-data", f"{STAGE / 'hero_portraits.json'}{sep}.",
            "--add-data", f"{STAGE / 'donut.ico'}{sep}.",
            "--add-data", f"{STAGE / 'code_version.json'}{sep}.",
            "--add-data", f"{STAGE / 'vendor' / 'StormLib.dll'}{sep}vendor",
            "--add-data", f"{STAGE / 'vendor' / 'LICENSE-StormLib.txt'}{sep}vendor",
            "--add-data", f"{STAGE / 'vendor' / 'LICENSE-mpyq.txt'}{sep}vendor",
            "--exclude-module", "numpy", "--exclude-module", "PIL", "--exclude-module", "calib",
            "--exclude-module", "catalog_order", "--exclude-module", "allfx_decode",
            *[x for m in mods + STDLIB for x in ("--hidden-import", m)],
            str(STAGE / "launcher.py")]
    subprocess.run(args, check=True, cwd=str(STAGE))
    new, app = OUT / "build_dist" / NAME, OUT / "dist" / NAME       # built aside, then swapped in keeping KEEP
    app.mkdir(parents=True, exist_ok=True)
    for x in app.iterdir():
        if x.name not in KEEP:
            shutil.rmtree(x) if x.is_dir() else x.unlink()
    for x in new.iterdir():
        shutil.move(str(x), str(app / x.name))
    new.rmdir()
    sys.path.insert(0, str(HERE))
    import hsd
    hsd.write_viewer(app / "세부 통계 보기.html")
    (app / "읽어보기.txt").write_text(README, encoding="utf-8-sig")
    (app / "README (English).txt").write_text(README_EN, encoding="utf-8-sig")
    size = sum(f.stat().st_size for f in app.rglob("*") if f.is_file())
    print(app, f"{size // 1024 // 1024} MB", "packs:", [p.name for p in packs])
    codepack(code)
    return app


if __name__ == "__main__":
    code_only() if "--code" in sys.argv else build()
