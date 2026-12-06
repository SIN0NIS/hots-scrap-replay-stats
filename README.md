# HotS Scrap — Replay Stats (HotSDonut)

**English** · [한국어](README.ko.md)

Detailed per-hero stats for **Heroes of the Storm** replays, shown as interactive donut charts:
who dealt how much damage **with which skill, to whom**, healing by skill and target, crowd control dealt,
damage taken, death recaps — by amount, share or **hit count**, for the whole game or any time / level range.

The program (Windows) turns a replay into a small stats file (`.hsd`, about 5–30 KB).
The viewer (one HTML page) opens that file on any PC or phone, in Korean or English.

> Unofficial fan tool. Not affiliated with or endorsed by Blizzard Entertainment.

---

## How it works

```
 Replay (.StormReplay)
      │
      ├─ [Quick stats] ── read the replay file alone ─────────────────┐   ~1 s, no game needed
      │                                                               │
      └─ [Make stats] ── make a stats copy of the replay ──┐          │
                          play it in the game (x8 speed)   │          │
                          read the effect records the game │          │
                          saves while it plays             │          │
                                                           ▼          ▼
                                                  <game>.hsd   <game> (quick).hsd
                                                           │
                                     Viewer page (HTML) ◄──┘  open / drop the file: PC or phone
```

| | Quick stats | Full stats |
|---|---|---|
| Needs the game | no | yes (logged in; the replay plays through once) |
| Time | ~1 second | the game's length ÷ 8 |
| Scoreboard, levels, talents, kills / deaths | ✔ | ✔ |
| Damage / healing / CC **by skill and by target** | – (end-of-game totals only) | ✔ |
| Hit counts, death recaps | – | ✔ |
| Patches | any | patches with a game-data pack (downloaded automatically) |
| Random-hero (ARAM) games | ✔ | ✔ (minion / structure damage not split by skill) |
| Brawls | ✔ | – |
| Reliability | the scores as they are | shown at the top of each result (hero damage and damage taken vs the replay's scores, a normal game mostly 96-99%) |

## Using it

1. Download `HotSDonut.zip` from [Releases](../../releases), unzip anywhere, run `HotSDonut.exe`.
2. Pick a language at the first start (tick *Always start in this language* to skip the question; the
   **[언어 / Language]** button changes it later).
3. Pick a replay from the list:
   - **[Quick stats]** — done in a second.
   - **[Make stats]** — start Heroes of the Storm and log in first. The game opens the stats copy: speed it up
     (x8) and let it play to the end. When it finishes, the viewer site (hotscrap.com/donut) and Explorer with the result
     file selected open: drop the file on the site.
4. Results are saved as `.hsd` files in the **통계 결과** (results) folder next to the exe.

The original replay is never changed: a `(통계-full)` copy is made next to it, and a stats copy of the map goes into
the game's `Maps` folder.

### Viewing on another PC or a phone

Send the `.hsd` file (messenger, mail, cloud drive…), open the viewer — online at
**[hotscrap.com/donut](https://hotscrap.com/donut/)** (part of the HotS Scrap site), or offline with
`세부 통계 보기.html` next to the exe (older zips: `도넛 통계 보기.html`) / [`viewer/index.html`](viewer/index.html) — and press **Open game file**. The file already holds everything — numbers,
Korean and English names — so nothing is computed on the phone. Hero and skill icons load from the internet.

### The viewer

- **Scoreboard** like the game's, with the talent and death tabs and a level timeline.
- **Detail panel** for a hero: two linked donuts (skill ↔ target) and a bar list. Click a slice to split it the
  other way.
- **Compare**: pick 0–5 heroes per team and see Blue vs Red side by side — split by hero, skill or target, then
  click a slice for its own breakdown (e.g. one hero's skills, or who a skill hit).
- **Value**: Amount · Share (%) · Count (hits).
- **Range**: whole game, a time span (drag on the timeline) or a level span — all values follow it.
- **Estimates on / off**: *on* adds the estimates — score-scaled shares, CC by skill, and a thin strip under each
  hero-damage / healing bar splitting it into the skill's XML base × level, picked talents, attacker buffs and the
  target's armor / reduction (shield eaten and overkill come straight from the records); estimated slices are
  hatched, click them for how. *Off* shows only what the game recorded.
- Text size (A− / A+), Korean / English, desktop and phone layouts. The open panel and choices are remembered.

## New patches without a new program

Everything that changes with a patch lives in one **game-data pack** per game build (`<build>.pack.gz`, ~0.8 MB):
effect numbers → skill names, unit ids, talents, crowd-control durations, names in both languages.
The program looks for the pack of a replay's build in this order:

1. `%LOCALAPPDATA%\SinonisReplay\packs` (packs it downloaded before)
2. a `packs` folder next to `HotSDonut.exe` (put a pack there by hand to work offline)
3. the packs built into the exe

If none is found, **[Make stats]** downloads it from `hotscrap.com`. So after a patch only the new pack has to be
published — the exe stays the same. Until it is out, quick stats still work (they borrow the nearest pack for
names and icons).

The program itself would need an update only if Blizzard changed the replay file format or the way the game saves
its records during playback.

## The program renews itself

From v1.0.2 the exe checks hotscrap.com at start for **new calculation code** (~0.5 MB) and uses it, so better
calculations and new features need no new exe.

- Only code **signed** with the maintainer's key runs (the public key is in the exe; a bad signature or a changed
  file is thrown away).
- Offline, the code it got before or the code built into the exe runs. If new code fails to start, the built-in
  code runs.
- Making stats also keeps the game's **source records** (effect records and a copy of the replay, ~0.3 MB a game)
  in `통계 결과/원본/`. When new code arrives, past games' `.hsd` files are made again from them, no replay needed.
- In the rare case the exe itself must change (the loader or Python itself), the window shows a red notice with
  a link to the Releases page.

## The `.hsd` file

A `.hsd` is gzip-compressed JSON — one game's stats in a few tens of KB, separate from the viewer, so a newer viewer
still opens older files. See [docs/hsd-format.md](docs/hsd-format.md).

## For developers

```
src/
  donut_app.py       the program (tkinter window, playback watcher, language choice)
  stats_replay.py    makes the stats copy of a replay
  effect_history.py  reads the effect records from the game's playback saves
  make_donut.py      turns the records into per-hero stats (and the viewer page's HTML/JS)
  hsd.py             .hsd encode / decode, viewer page writer, local viewer server
  gamedata.py        game data: this PC's extraction (dev) or a pack (shipped); downloads missing packs
  make_pack.py       writes packs/<build>.pack.gz (maintainer: needs the extracted game data)
  make_dist.py       builds the exe with PyInstaller + the signed code pack (--code: only the code pack)
  launcher.py        the exe's entry: fetches / verifies / loads the newest code pack (codesign.py: RSA signatures)
  adjust.py          the estimated damage / healing breakdown
  vendor/            mpyq, Blizzard heroprotocol, StormLib (each under its own license)
viewer/index.html    the viewer page
```

Run from source (Python 3.12+, Windows): `python src/donut_app.py`.
Build the exe: `pip install pyinstaller` then `python src/make_dist.py`.
A pack for the replay's build is needed for full stats; the program downloads it, or put one in `src/packs/`.

## Third-party components

- [mpyq](https://github.com/eagleflo/mpyq) — BSD-2-Clause (`src/vendor/LICENSE-mpyq.txt`)
- [heroprotocol](https://github.com/Blizzard/heroprotocol) — MIT, © Blizzard Entertainment (`src/vendor/LICENSE-heroprotocol.txt`)
- [StormLib](https://github.com/ladislav-zezula/StormLib) — MIT (`src/vendor/LICENSE-StormLib.txt`)

Heroes of the Storm and its names, icons and game data are © Blizzard Entertainment. The game-data packs are not
stored in this repository.
