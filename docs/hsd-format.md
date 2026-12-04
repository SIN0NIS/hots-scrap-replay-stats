# `.hsd` format (v1)

**English** below · [한국어 요약](#한국어-요약)

A `.hsd` file is **gzip-compressed UTF-8 JSON** holding one game's stats. Writer: `src/hsd.py` (`encode`, `save`,
`save_quick`); readers: `hsd.decode` (Python) and `decodeHsd` in the viewer page.

New fields are only ever **added** (optional); a reader ignores what it does not know and falls back when a field is
missing, so older files open in newer viewers. `v` changes only if an existing field changes meaning.

## Top level

| key | type | meaning |
|---|---|---|
| `v` | int | format version (1) |
| `replay` | str | replay name (file name without extension) |
| `gates` | int | game loop when the gates open (game clock 0:00); 16 loops = 1 s |
| `slot` | int | seconds per time slot of the rows (15) |
| `end` | float | game length in game-clock seconds |
| `teams` | [2] | per team: `level` (final), `kills`, `win` (bool), `at` {level: game-clock second reached} |
| `sk` | list | skills: `[name ko, is talent 0/1, is objective 0/1, estimate code or "", icon index, effect ids, name en]` |
| `who` / `whoE` | [str] | the "other side" labels (heroes, 건물, 돌격병, 용병, 자신…) in Korean / English |
| `whoIcon` | {label: icon index} | icons of the hero labels |
| `icons` | [str] | icon paths (relative to the image library); indexes above point here, -1 = none |
| `heroes` | [10] | see below |
| `check` | [same, text ko, text en] | full stats: how well the playback matched the replay's own score (same = bool); quick: `[null, ko, en]` |
| `quick` | 1 | present only in quick stats (no records: nothing is split by skill) |

## A hero

| key | meaning |
|---|---|
| `p`, `team` | player slot, team 0 (blue) / 1 (red) |
| `name` / `ne` | hero name ko / en |
| `player` | the player's name |
| `icon` | portrait icon index |
| `sc` | scoreboard, in this order: solo kills, assists, deaths, siege dmg, hero dmg, healing, self healing, XP, merc dmg, damage taken, CC dealt (s), time dead (s) |
| `ev` | game-clock seconds: `kill`, `take` (takedowns), `death`, `dead` [[from, to]] — the board under a range |
| `talents` | `[level, loop, id, name ko, icon index, name en]` |
| `m` | metrics: `hero`, `siege`, `merc`, `healed`, `self`, `taken`, `cc` |
| `deaths` | death recaps: `loop`, `killers` / `ke` (ko / en), plus the metric fields below |

### A metric (and a death recap)

| key | meaning |
|---|---|
| `r` | rows, flat, 4 numbers each: **skill index** (`sk`), **other-side index** (`who`), **amount**, **time slot** (-1 = no time: a share filled from the score) |
| `c` | optional: hit count of each row (null = no records), same order as the rows |
| `j` | optional (`hero`, `healed`, `self`): the estimated breakdown of each row (null = none), record sums whose shares split the row's amount. Damage: `[base × level, talents, attacker buffs, target armor / reduction, other, shield eaten, overkill]` (the first five add up to the hits; the last two are parts of it the records state). Healing: `[base × level, healing up / down, other]` |
| `raw` | optional: the plain rows for "estimates off" (`{r, c}` like above): the records as they are, not scaled to the score; score without records is one `(기록 없음)` row; CC as the score's totals by kind |
| `note` / `ne` | how the total was made, ko / en |
| `est` | optional estimate code (`scaled`, `cc`…): the viewer explains it |
| `unit` | optional unit (`초` = seconds, for CC) |

A row's game-clock time is `(slot + 0.5) × slot seconds`; a time or level range keeps the rows inside it.

## Example (Python)

```python
import gzip, json
o = json.loads(gzip.decompress(open("game.hsd", "rb").read()))
h = o["heroes"][0]
r = h["m"]["hero"]["r"]
for i in range(0, len(r), 4):
    skill, other, amount, slot = r[i:i + 4]
    print(o["sk"][skill][6], "→", o["whoE"][other], amount)
```

---

## 한국어 요약

- `.hsd` = gzip 으로 압축한 UTF-8 JSON, 경기 하나의 통계.
- 칸은 **더하기만** 함(선택 칸). 읽는 쪽은 모르는 칸은 무시하고 없는 칸은 대신할 값을 씀 → 새 보기 화면으로 옛 파일도 열림.
  `v` 는 기존 칸의 뜻이 바뀔 때만 올림.
- `heroes[].m` 의 각 항목(영웅 피해·공성·용병·치유·자가 치유·받은 피해·CC)은 `r` 에 4개씩 이어 붙인 행:
  **기술 번호**(`sk`), **상대 번호**(`who`), **양**, **시간 칸**(-1 = 시간 없음, 점수로 채운 몫).
- `c` 는 각 행의 적중 횟수(없으면 null), `note`/`ne` 는 합계를 어떻게 냈는지(한/영).
- 이름은 한국어·영어가 함께 들어 있음: `sk` 의 1·7번째, `name`/`ne`, `who`/`whoE`, 특성의 4·6번째.
- `quick` 이 있으면 간이 통계(리플레이 파일만 읽음, 기술별로 나누지 않음).
