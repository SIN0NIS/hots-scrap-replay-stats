# Copies what the public repository holds (SIN0NIS/hots-scrap-replay-stats) into its folder, inside this project:
#   python make_repo.py
# src/    the program (the same files make_dist.py packs) + make_pack / make_dist / make_repo
# viewer/ the viewer page (index.html), written fresh by hsd.write_viewer
# Not copied: results (.hsd hold players' names), replays, catalog_cal (calibration data), packs (Blizzard's game
# data: the program downloads them), build folders. README / docs / .gitignore in the repo are kept as they are.
import json, shutil, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_dist as MD      # noqa: E402  (its SOURCES / FROM_VIEWER lists)

REPO = HERE.parent / "hots-scrap-replay-stats"
SITE = HERE.parents[2] / "hots_scrap" / "site" / "donut"     # hotscrap.com/donut/ (the exe downloads packs from /donut/packs/)
TOOLS = ["make_pack.py", "make_dist.py", "make_repo.py"] + MD.EXE_ONLY


def main():
    src = REPO / "src"
    if src.exists():
        shutil.rmtree(src)
    for rel in MD.SOURCES + TOOLS:
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / rel, src / rel)
    for rel in MD.FROM_VIEWER:
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(MD.VIEWER / rel, src / rel)
    for rel in MD.FROM_SITE:
        shutil.copyfile(MD.SITE_TOOLS / rel, src / rel)
    lic = src / "vendor" / "LICENSE-heroprotocol.txt"
    lic.write_text(HEROPROTOCOL_MIT, encoding="utf-8")
    import hsd
    (REPO / "viewer").mkdir(parents=True, exist_ok=True)
    hsd.write_viewer(REPO / "viewer" / "index.html")
    n = sum(1 for f in REPO.rglob("*") if f.is_file() and ".git" not in f.parts)
    print(REPO, n, "files")
    site()


def site():
    """the same viewer as an app of the HotS Scrap site (+ its global bar) and the packs the exe downloads; only the
    working tree is changed (test on 8801, commit there)"""
    import hsd
    SITE.mkdir(parents=True, exist_ok=True)
    page = SITE / "index.html"
    hsd.write_viewer(page)
    t = page.read_text(encoding="utf-8")
    # on the site: below its global bar, its language button (scrap.lang, all apps) instead of ours, no local list
    # ?embed=1: inside the 2D replay's route stats panel (hotscrap.com/replay) — no global bar, no file bar
    head = ("<style>#langb{display:none}html.embed #scrap-bar,html.embed #loadbar,html.embed #scrap-fb,html.embed #scrap-help{display:none!important}"
            "html.embed body{padding-top:0!important}</style><script>window.DONUT_SITE=1;"
            "if(/[?&]embed=1/.test(location.search))document.documentElement.classList.add('embed');"
            "try{localStorage.setItem('donut.lang',localStorage.getItem('scrap.lang')==='en'?'en':'ko')}catch(e){}</script>")
    t = t.replace("</head>", head + "</head>", 1)
    t = t.replace('<body><div class="viz-root">', '<body><div class="viz-root" data-no-i18n>', 1)   # it has its own English
    t = t.replace("</body>", '<script src="../shared/scrap.js" defer></script>\n</body>', 1)
    page.write_text(t, encoding="utf-8")
    fx = HERE.parent / "조사_효과매칭" / "효과통계" / "효과 통계.html"      # hotscrap.com/donut/effects/ (effect records per patch)
    if fx.exists():
        (SITE / "effects").mkdir(exist_ok=True)
        t = fx.read_text(encoding="utf-8")
        t = t.replace("</head>", '<meta name="description" content="히오스 리플레이에 남는 효과를 패치별로 영웅·돌격병·캠프·구조물·전장 목표로 나눠 보는 통계"></head>', 1)
        t = t.replace("<main>", '<main data-no-i18n><p><a href="../" style="color:inherit">‹ 리플레이 세부 통계</a></p>', 1)
        t = t.replace("</body>", '<script src="../../shared/scrap.js" defer></script></body>', 1)
        (SITE / "effects" / "index.html").write_text(t, encoding="utf-8")
    (SITE / "packs").mkdir(exist_ok=True)
    for f in sorted((HERE / "packs").glob("*.pack.gz")):
        shutil.copyfile(f, SITE / "packs" / f.name)
    code = MD.OUT / "code"                    # the signed code pack every exe takes at its next start (launcher.py)
    if (code / "latest.json").exists():
        (SITE / "code").mkdir(exist_ok=True)
        man = json.loads((code / "latest.json").read_text(encoding="utf-8"))
        for old in (SITE / "code").glob("code-*.*"):
            if old.name != man["zip"]:
                old.unlink()
        shutil.copyfile(code / man["zip"], SITE / "code" / man["zip"])
        shutil.copyfile(code / "latest.json", SITE / "code" / "latest.json")
    print(SITE, [f.name for f in (SITE / "packs").glob("*.pack.gz")], [f.name for f in (SITE / "code").glob("*")])


HEROPROTOCOL_MIT = """heroprotocol (vendor/protocol91756.py, vendor/decoders.py) - https://github.com/Blizzard/heroprotocol

The MIT License (MIT)

Copyright (c) 2015-2021 Blizzard Entertainment

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""

if __name__ == "__main__":
    main()
