# Builds the stats page (one self-contained HTML) from replay_analyze.py's result.
#   python make_view.py <analysis.json> [--out page.html]
# Names are the game's own Korean strings (hots_xml kokr gamestrings: Unit/Name/<hero>, Button/Name/<talent>).
# Talent tiers: amounts inside each talent tier window are read off the 10 s keyframe series (linear between
# keyframes, the final scores at the end), using the hero's team level-up loops.
import re, sys, json, pathlib, html

HERE = pathlib.Path(__file__).parent
XML = HERE.resolve().parents[min(2, len(HERE.resolve().parents) - 1)] / "hots_xml"
CACHE = HERE / "names_cache.json"
TIER_LEVELS = (1, 4, 7, 10, 13, 16, 20)
TIER_NAMES = ("1-3", "4-6", "7-9", "10-12", "13-15", "16-19", "20+")
# cumulative values the keyframes give every 10 s (replay_analyze.py): split by talent tier
TIER_KEYS = ("HeroDamage", "SiegeDamage", "Healing", "DamageTaken", "ExperienceContribution")
SCORE_LABELS = [
    ("HeroDamage", "영웅 피해"), ("SiegeDamage", "공성 피해"), ("StructureDamage", "└ 구조물"),
    ("MinionDamage", "└ 돌격병"), ("CreepDamage", "└ 용병·캠프"), ("SummonDamage", "└ 소환수"),
    ("DamageTaken", "받은 피해"), ("DamageSoaked", "받아 낸 피해"), ("Healing", "치유"), ("SelfHealing", "자기 치유"),
    ("ProtectionGivenToAllies", "보호막(아군)"), ("ExperienceContribution", "경험치 기여"),
    ("Takedowns", "관여"), ("SoloKill", "처치"), ("Assists", "도움"), ("Deaths", "죽음"),
    ("TimeSpentDead", "죽어 있던 시간(초)"), ("TimeCCdEnemyHeroes", "적 군중 제어(초)"),
    ("TimeStunningEnemyHeroes", "기절(초)"), ("TimeRootingEnemyHeroes", "이동 불가(초)"), ("TimeSilencingEnemyHeroes", "침묵(초)"),
    ("TeamfightHeroDamage", "한타 영웅 피해"), ("TeamfightDamageTaken", "한타 받은 피해"), ("TeamfightHealingDone", "한타 치유"),
    ("MinionKills", "돌격병 처치"), ("RegenGlobes", "재생의 구슬"), ("MercCampCaptures", "용병 점령"),
    ("EscapesPerformed", "탈출"), ("OutnumberedDeaths", "수적 열세 죽음"), ("HighestKillStreak", "최고 연속 처치"),
]
XP_LABELS = [("MinionXP", "돌격병"), ("CreepXP", "용병·캠프"), ("StructureXP", "구조물"), ("HeroXP", "영웅 처치"), ("TrickleXP", "자동 획득")]


def names(lang="kokr"):
    """Unit/Name, Button/Name strings (kokr / enus) and talent id -> face, cached. Strings from the newest build
    that has them (an XML-only extraction has none)."""
    cache = CACHE if lang == "kokr" else CACHE.with_name(f"names_cache_{lang}.json")
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    builds = sorted((p for p in XML.iterdir() if re.fullmatch(r"\d+(\.\d+){3}", p.name)), key=lambda p: int(p.name.rsplit(".", 1)[1]))
    build = next(b for b in reversed(builds) if any(lang in str(f).lower() for f in (b / "mods").rglob("gamestrings.txt")))
    strings = {}
    for f in (build / "mods").rglob("gamestrings.txt"):
        if lang not in str(f).lower():
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith(("Unit/Name/", "Button/Name/")) and "=" in line:
                k, v = line.split("=", 1)
                strings.setdefault(k, re.sub(r"<[^>]+>", "", v))
    faces = {}
    for f in list((build / "mods" / "heromods").rglob("*.xml")) + list((build / "mods" / "heroesdata.stormmod" / "base.stormdata" / "gamedata").rglob("*.xml")):
        if re.search(r"skin|sound|vodata", str(f), re.I):
            continue
        t = f.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'<CTalent id="([^"]+)"[^>]*>(.*?)</CTalent>', t, re.S):
            fm = re.search(r'<Face value="([^"]+)"', m.group(2))
            if fm:
                faces[m.group(1)] = fm.group(1)
    data = {"strings": strings, "talent_faces": faces}
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def hero_name(N, unit):
    return N["strings"].get(f"Unit/Name/{unit}", unit[4:] if unit.startswith("Hero") else unit)


def talent_name(N, tid):
    s = N["strings"]
    return s.get(f"Button/Name/{tid}") or s.get(f"Button/Name/{N['talent_faces'].get(tid, '')}") or tid


def value_at(series, p, key, loop, final, total):
    """Interpolated cumulative value of player p's key at loop (final score at the end)."""
    pts = [(r["loop"], r[str(p)][key]) for r in series if key in r[str(p)]] + [(total, final)]
    if loop <= pts[0][0]:
        return pts[0][1] * (loop / pts[0][0]) if pts[0][0] else pts[0][1]
    for (l0, v0), (l1, v1) in zip(pts, pts[1:]):
        if l0 <= loop <= l1:
            return v0 + (v1 - v0) * ((loop - l0) / (l1 - l0) if l1 > l0 else 0)
    return final


def build(A):
    A = json.loads(json.dumps(A, default=str))      # same shape whether it comes from the file or from memory
    N = names()
    total = A["total_loops"]
    series = (A.get("keyframes") or {}).get("series", [])
    heroes_seen = [A["players"][str(p)]["hero"] for p in range(1, 11)]

    def who(p):
        """Hero name, plus the player's name when the same hero is in the game twice (mirror ARAM)."""
        info = A["players"][str(p)]
        n = hero_name(N, info["hero"])
        return f"{n}({info['name']})" if heroes_seen.count(info["hero"]) > 1 else n

    players = {}
    for p in range(1, 11):
        info = A["players"][str(p)]
        team = info["team"]
        lv = {int(k): v for k, v in A["team_level"][str(team)].items()}
        bounds = [lv.get(L) for L in TIER_LEVELS] + [total]
        tiers = []
        for i, name in enumerate(TIER_NAMES):
            start, end = bounds[i], next((b for b in bounds[i + 1:] if b is not None), total)
            if start is None:
                tiers.append({"name": name, "reached": False})
                continue
            row = {"name": name, "reached": True, "start": start, "end": end}
            for key in TIER_KEYS:
                fin = (A["scores"].get(key) or [0] * 10)[p - 1] or 0
                has = any(key in r[str(p)] for r in series)       # no 10 s record of it: no split (an even spread would mislead)
                row[key] = round(value_at(series, p, key, end, fin, total) - value_at(series, p, key, start, fin, total)) if has else None
            tiers.append(row)
        players[p] = {
            "hero": info["hero"], "hero_ko": hero_name(N, info["hero"]), "name": info["name"], "team": team,
            "win": info["result"] == 1,
            "scores": {k: (A["scores"].get(k) or [None] * 10)[p - 1] for k, _ in SCORE_LABELS},
            "tiers": tiers,
            "series": [{"t": round(r["loop"] / 16), **{k: r[str(p)][k] for k in TIER_KEYS if k in r[str(p)]}} for r in series],
            "talents": [{"t": round(t["loop"] / 16), "name": talent_name(N, t["talent"])} for t in A.get("talents", []) if t["player"] == p],
            "deaths": [{"t": round(d["loop"] / 16), "killers": [who(k) for k in d.get("killers", []) if str(k) in A["players"]]}
                       for d in A.get("player_deaths", []) if d["player"] == p],
            "kills": [{"t": round(d["loop"] / 16), "victim": who(d["player"])}
                      for d in A.get("player_deaths", []) if p in d.get("killers", []) and str(d["player"]) in A["players"]],
        }
    xp_team = {}
    for t in (0, 1):
        rows = [x for x in A.get("xp_team", []) if x["team"] == t]
        last = max(rows, key=lambda x: x["loop"]) if rows else {}
        mates = [p for p in range(1, 11) if A["players"][str(p)]["team"] == t]
        endxp = A.get("xp_player", {}).get(str(mates[0]), {}) if mates else {}
        xp_team[t] = {k: round(endxp.get(k, last.get(k, 0))) for k, _ in XP_LABELS}
    return {"title": pathlib.Path(A["replay"]).stem, "total_sec": round(total / 16), "players": players,
            "xp_team": xp_team, "score_labels": SCORE_LABELS, "xp_labels": XP_LABELS,
            "team_level": {t: {int(k): round(v / 16) for k, v in A["team_level"][str(t)].items()} for t in (0, 1)}}


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>리플레이 통계</title>
<style>
:root{color-scheme:light;--page:#f9f9f9;--surface:#ffffff;--ink:#191919;--ink2:#666666;--grid:#e7e7e7;--axis:#c2c2c2;--ring:rgba(11,11,11,.10);
--s1:#257de0;--s2:#f47230;--s3:#00b894;--blue:#257de0;--red:#ec4647}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--ring:rgba(255,255,255,.10);
--s1:#338ced;--s2:#e76624;--s3:#00a888;--blue:#338ced;--red:#eb6263}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--ring:rgba(255,255,255,.10);
--s1:#338ced;--s2:#e76624;--s3:#00a888;--blue:#338ced;--red:#eb6263}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:14px/1.5 system-ui,-apple-system,"Segoe UI","Malgun Gothic",sans-serif}
main{max-width:1100px;margin:0 auto;padding:16px}
h1{font-size:18px;margin:4px 0 2px}h2{font-size:15px;margin:0 0 10px}.sub{color:var(--ink2);font-size:13px}
.heroes{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin:14px 0}
.heroes button{all:unset;cursor:pointer;background:var(--surface);border:1px solid var(--ring);border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;gap:2px;border-left:4px solid var(--c)}
.heroes button[aria-pressed=true]{outline:2px solid var(--ink)}
.heroes b{font-size:14px}.heroes span{font-size:12px;color:var(--ink2)}
.card{background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:14px 16px;margin:12px 0}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px}.grid2 .card{margin:0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;text-align:right;border-bottom:1px solid var(--grid)}
th:first-child,td:first-child{text-align:left}th{color:var(--ink2);font-weight:500;font-size:12px}
.bar{display:inline-block;height:8px;border-radius:0 4px 4px 0;vertical-align:middle;margin-right:6px}
.rank{color:var(--ink2);font-size:12px}.muted{color:var(--ink2)}
.legend{display:flex;gap:14px;font-size:12px;color:var(--ink2);margin:0 0 6px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
svg text{fill:var(--ink2);font-size:11px}.tip{position:fixed;pointer-events:none;background:var(--surface);border:1px solid var(--ring);border-radius:6px;padding:6px 8px;font-size:12px;display:none;box-shadow:0 2px 8px rgba(0,0,0,.15)}
.note{font-size:12px;color:var(--ink2);margin-top:6px}
@media (max-width:720px){.heroes{grid-template-columns:repeat(2,1fr)}.grid2{grid-template-columns:1fr}}
</style></head><body><main>
<h1 id="title"></h1><div class="sub" id="sub"></div>
<div class="heroes" id="heroes"></div>
<div id="view"></div>
<div class="tip" id="tip"></div>
</main>
<script>
const D = __DATA__;
const fmt = v => v == null ? "–" : Math.round(v).toLocaleString("ko-KR");
const mmss = s => `${Math.floor(s/60)}:${String(s%60).padStart(2,"0")}`;
const teamName = t => t === 0 ? "파랑팀" : "빨강팀";
const teamVar = t => t === 0 ? "var(--blue)" : "var(--red)";
const SER = [["HeroDamage","영웅 피해","var(--s1)"],["SiegeDamage","공성 피해","var(--s2)"],["Healing","치유","var(--s3)"]];
const TAKEN = [["DamageTaken","받은 피해","var(--ink2)"]];
const TCOLS = [...SER, ["DamageTaken","받은 피해","var(--ink2)"], ["ExperienceContribution","경험치 기여","var(--ink2)"]];
let cur = 1;
document.getElementById("title").textContent = D.title;
document.getElementById("sub").textContent = `경기 시간 ${mmss(D.total_sec)} · 원본 리플레이 재생 기록(10초 간격) + 리플레이 파일 최종 점수`;
function heroes(){
  const el = document.getElementById("heroes"); el.innerHTML = "";
  for (const [p, h] of Object.entries(D.players)) {
    const b = document.createElement("button"); b.style.setProperty("--c", teamVar(h.team));
    b.setAttribute("aria-pressed", String(+p === cur));
    b.innerHTML = `<b>${h.hero_ko}</b><span>${h.name} · ${teamName(h.team)}${h.win ? " · 승" : ""}</span>`;
    b.onclick = () => { cur = +p; render(); }; el.appendChild(b);
  }
}
function rankOf(key, p){
  const v = D.players[p].scores[key]; if (v == null || v === 0) return "";
  const all = Object.values(D.players).map(h => h.scores[key] ?? 0).sort((a,b)=>b-a);
  return `${all.indexOf(v)+1}위`;
}
function scores(p){
  const h = D.players[p];
  const max = {}; for (const [k] of D.score_labels) max[k] = Math.max(1, ...Object.values(D.players).map(x => x.scores[k] ?? 0));
  let rows = "";
  for (const [k, label] of D.score_labels) {
    const v = h.scores[k]; if (v == null) continue;
    const w = Math.round(120 * (v / max[k]));
    rows += `<tr><td>${label}</td><td><span class="bar" style="width:${w}px;background:var(--ink2);opacity:.35"></span>${fmt(v)}</td><td class="rank">${rankOf(k,p)}</td></tr>`;
  }
  return `<div class="card"><h2>최종 점수 <span class="sub">(10명 중 순위, 막대 = 이 항목 1위 대비)</span></h2><table><thead><tr><th>항목</th><th>값</th><th>순위</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function tiers(p){
  const h = D.players[p]; let rows = "";
  const tot = {}; for (const [k] of TCOLS) tot[k] = h.tiers.reduce((s,t) => s + (t[k] || 0), 0) || 1;
  for (const t of h.tiers) {
    if (!t.reached) { rows += `<tr><td>${t.name}</td><td colspan="${TCOLS.length}" class="muted">도달 못 함</td></tr>`; continue; }
    rows += `<tr><td>${t.name}<div class="rank">${mmss(Math.round(t.start/16))} ~ ${mmss(Math.round(t.end/16))}</div></td>` +
      TCOLS.map(([k,,c]) => `<td><span class="bar" style="width:${Math.round(56*(t[k]||0)/tot[k])}px;background:${c}"></span>${fmt(t[k])}<div class="rank">${Math.round(100*(t[k]||0)/tot[k])}%</div></td>`).join("") + `</tr>`;
  }
  return `<div class="card" style="overflow-x:auto"><h2>레벨 구간별 <span class="sub">(팀 레벨 기준 특성 단계)</span></h2><table><thead><tr><th>구간</th>${TCOLS.map(([,l])=>`<th>${l}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
  <div class="note">10초 간격 기록 사이는 비례해서 나눴습니다(구간 경계 오차 최대 10초분).</div></div>`;
}
function chart(p, id = "chart", SER_ = SER, title = "누적 그래프", H = 260){
  const SER = SER_;
  const h = D.players[p], W = 1000, L = 56, R = 16, T = 12, B = 28;
  const maxT = D.total_sec;
  const maxV = Math.max(1, ...h.series.flatMap(r => SER.map(([k]) => r[k] ?? 0)), ...SER.map(([k]) => h.scores[k] || 0));
  const x = t => L + (W-L-R) * t / maxT, y = v => T + (H-T-B) * (1 - v / maxV);
  let g = "";
  for (let i = 0; i <= 4; i++) { const v = maxV*i/4; g += `<line x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${L-6}" y="${y(v)+4}" text-anchor="end">${fmt(v)}</text>`; }
  for (let m = 0; m <= maxT; m += 120) g += `<text x="${x(m)}" y="${H-8}" text-anchor="middle">${m/60}분</text>`;
  const lv = D.team_level[h.team];
  for (const L2 of [4,7,10,13,16,20]) if (lv[L2] != null) g += `<line x1="${x(lv[L2])}" x2="${x(lv[L2])}" y1="${T}" y2="${H-B}" stroke="var(--axis)" stroke-dasharray="3 3"/><text x="${x(lv[L2])+3}" y="${T+10}">${L2}</text>`;
  g += `<line x1="${L}" x2="${W-R}" y1="${H-B}" y2="${H-B}" stroke="var(--axis)"/>`;
  for (const [k,,c] of SER) {
    const pts = h.series.filter(r => r[k] != null).map(r => `${x(r.t)},${y(r[k])}`); if (h.scores[k] != null) pts.push(`${x(maxT)},${y(h.scores[k])}`);
    g += `<polyline fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round" points="${pts.join(" ")}"/>`;
  }
  g += `<line class="cross" x1="0" x2="0" y1="${T}" y2="${H-B}" stroke="var(--ink2)" visibility="hidden"/><rect class="hit" x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}" fill="transparent"/>`;
  const legend = SER.length > 1 ? `<div class="legend">${SER.map(([,l,c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}</div>` : "";
  return `<div class="card"><h2>${title} <span class="sub">(점선 = 팀 레벨 4·7·10·13·16·20 도달)</span></h2>${legend}
  <svg id="${id}" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${title}: ${SER.map(([,l]) => l).join(", ")}">${g}</svg></div>`;
}
function hookChart(p, id = "chart", SER_ = SER){
  const SER = SER_;
  const h = D.players[p], svg = document.getElementById(id), tip = document.getElementById("tip");
  const W = 1000, L = 56, R = 16, maxT = D.total_sec;
  const hit = svg.querySelector(".hit"), cross = svg.querySelector(".cross");
  hit.onmousemove = ev => {
    const pt = svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
    const sp = pt.matrixTransform(svg.getScreenCTM().inverse());
    const t = (sp.x - L) / (W-L-R) * maxT;
    const rows = h.series.filter(r => SER.every(([k]) => r[k] != null));
    let best = rows[0]; for (const r of rows) if (Math.abs(r.t - t) < Math.abs(best.t - t)) best = r;
    if (!best) return;
    const cx = L + (W-L-R) * best.t / maxT; cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
    tip.style.display = "block"; tip.style.left = (ev.clientX + 14) + "px"; tip.style.top = (ev.clientY + 10) + "px";
    tip.innerHTML = `<b>${mmss(best.t)}</b><br>` + SER.map(([k,l,c]) => `<span style="color:${c}">■</span> ${l} ${fmt(best[k])}`).join("<br>");
  };
  hit.onmouseleave = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); };
}
function xp(p){
  const h = D.players[p], x = D.xp_team[h.team], tot = Object.values(x).reduce((a,b)=>a+b,0) || 1;
  const rows = D.xp_labels.map(([k,l]) => `<tr><td>${l}</td><td><span class="bar" style="width:${Math.round(100*x[k]/tot)}px;background:var(--ink2);opacity:.35"></span>${fmt(x[k])}</td><td class="rank">${Math.round(100*x[k]/tot)}%</td></tr>`).join("");
  return `<div class="card"><h2>${teamName(h.team)} 경험치 출처</h2><table><tbody>${rows}</tbody></table>
  <div class="note">리플레이 파일에는 경험치 출처가 팀 단위로만 있습니다. 이 영웅의 경험치 기여: <b>${fmt(h.scores.ExperienceContribution)}</b> (${rankOf("ExperienceContribution", p)})</div></div>`;
}
function events(p){
  const h = D.players[p];
  const k = h.kills.map(e => `<tr><td>${mmss(e.t)}</td><td>${e.victim}</td></tr>`).join("") || `<tr><td colspan="2" class="muted">없음</td></tr>`;
  const d = h.deaths.map(e => `<tr><td>${mmss(e.t)}</td><td>${e.killers.join(", ") || "–"}</td></tr>`).join("") || `<tr><td colspan="2" class="muted">없음</td></tr>`;
  const t = h.talents.map(e => `<tr><td>${mmss(e.t)}</td><td>${e.name}</td></tr>`).join("");
  return `<div class="grid2"><div class="card"><h2>처치에 관여한 상대</h2><table><thead><tr><th>시각</th><th>죽은 영웅</th></tr></thead><tbody>${k}</tbody></table></div>
  <div class="card"><h2>죽음</h2><table><thead><tr><th>시각</th><th>처치한 영웅</th></tr></thead><tbody>${d}</tbody></table></div></div>
  <div class="card"><h2>특성</h2><table><thead><tr><th>시각</th><th>특성</th></tr></thead><tbody>${t}</tbody></table></div>`;
}
function render(){
  heroes();
  const h = D.players[cur];
  document.getElementById("view").innerHTML =
    `<div class="card"><h2 style="margin:0">${h.hero_ko} <span class="sub">${h.name} · ${teamName(h.team)}${h.win ? " · 승리" : " · 패배"}</span></h2></div>` +
    chart(cur) + chart(cur, "chart2", TAKEN, "받은 피해 누적", 180) + tiers(cur) + `<div class="grid2">${scores(cur)}${xp(cur)}</div>` + events(cur);
  hookChart(cur); hookChart(cur, "chart2", TAKEN);
}
render();
</script></body></html>
"""


def main():
    A = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    data = build(A)
    out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else pathlib.Path(sys.argv[1]).with_suffix(".html")
    out.write_text(PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False)), encoding="utf-8")
    print("->", out)


if __name__ == "__main__":
    main()
