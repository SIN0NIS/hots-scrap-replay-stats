# One page per replay: pick a hero, then a measure (damage dealt / healing / damage taken); a donut splits it by
# the other side (target or attacker) and clicking a slice lists the skills behind it. Data: the engine's effect
# history from a histlimit keyframe (effect_history.py), skill names from effect_buttons.py + the game's Korean
# strings (make_view.names).
#   python make_donut.py <keyframe Sync> <meta json> [out.html]
import re, sys, json, html, pathlib, collections

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import effect_history as EH      # noqa: E402
import effect_buttons as EB      # noqa: E402
import make_view as MV           # noqa: E402
import icons as IC               # noqa: E402
import gamedata as GD            # noqa: E402  (game data: this PC's extraction, or the build's pack)
import adjust as AJ              # noqa: E402  (estimated breakdown of hero damage / healing)
import kf_score as KS            # noqa: E402  (the game's own scores every keyframe: exact 10 s window totals)
import bisect                    # noqa: E402
import heal_cands as HC          # noqa: E402  (likely sources of the healing no record shows)
import heal_cut as HCUT          # noqa: E402  (healing prevented by healing-reduction debuffs)
import survive                   # noqa: E402  (fights a hero nearly died in, where life was read once a second)
_COV = None


def coverage(hero):
    """[kind a/t, button, id, icon, group or level, ok/est/none/na, why] of a hero (coverage.json, make_coverage.py)"""
    global _COV
    if _COV is None:
        try:
            _COV = json.loads((pathlib.Path(__file__).parent / "coverage.json").read_text(encoding="utf-8"))["heroes"]
        except (OSError, ValueError, KeyError):
            _COV = {}
    return _COV.get(hero, [])


_VER = None
VLOG = []


def verified(hero, eff):
    """[skill button or "@AA" or None, talent button or None, verdict] of a recorded effect whose skill / talent was
    checked three ways: the game's XML (the ability / talent it can't be reached without), the ability number the
    records carry, the talent picks (picked in every game it shows in, before its first record). Built by
    조사_효과매칭/검증_스크립트 (4_세방향_검증.py) from the kept games; only the confirmed ones are in it."""
    global _VER
    if _VER is None:
        try:
            _VER = json.loads((pathlib.Path(__file__).parent / "verified_effects.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _VER = {}
    return (_VER.get(hero) or {}).get(eff or "")
KS_FIELD = {"HeroDamage": "hero", "StructureDamage": "struct", "SiegeDamage": "siege", "MinionDamage": "minion",
            "CreepDamage": "creep", "SummonDamage": "summon", "DamageTaken": "taken", "SelfHealing": "self",
            "Healing": "heal", "ExperienceContribution": "xp"}

OUT_DIR = HERE.parent / "통계 결과"
OTHER = {11: "돌격병·구조물", 12: "돌격병·구조물", 15: "용병·중립"}
AA_BASE = "일반 공격"
AA_PLUS = "일반 공격 추가분 (추정)"
BOARD = ["SoloKill", "Assists", "Deaths", "SiegeDamage", "HeroDamage", "Healing", "SelfHealing", "ExperienceContribution",
         "CreepDamage", "DamageTaken", "TimeCCdEnemyHeroes", "TimeSpentDead"]   # from CreepDamage on: extra columns, not on the game's board
OBJ = "전장 목표 (탑승 등)"
UNIT = "영웅이 아닌 유닛의 공격"     # a battleground's own monsters / machines: their effects have no name in the list
# Self healing that leaves no record (2026-12-14). The game scores what an evasion / a parry kept away, and healing spread
# over time, as self healing (XML: StormEvasion / StormProtect ModifyScoreArray, StormSelfOnlyHealingSpell). Regeneration
# globes and fountains are NOT scored (no AmountScoreArray; warriors with neither have 0 % unexplained).
# SURE: the 10 s windows with unexplained self healing are those with the ability's casts in every kept game (Evasion 100 %
# of it, Parry 93-100, Mend Pet 99, Bone Armor 100), or what the allies' shields soaked in them (Anduin 98-100). Guitar
# Solo is on nearly all the time, so that test says little: it is the only such source ETC has.
# Chen: 2,747 - 25,619 with Elusive Brawler, 0 - 151 without (5 games); Kihira: 863 - 6,004 with Upstage, 0 - 571 without.
# (kind, [(button, talent or None)], the talent it takes): several buttons are named together
SELF_SURE = {"HeroIllidan": ("guard", [("IllidanEvasion", None)], None), "HeroVarian": ("guard", [("VarianParry", None)], None),
             "HeroNecromancer": ("guard", [("NecromancerBoneArmorShade", "NecromancerTalentBoneArmorShade")], "NecromancerTalentBoneArmorShade"),
             "HeroChen": ("guard", [("ChenElusiveBrawler", "ChenElusiveBrawler"), ("ChenStormEarthFire", "ChenHeroicAbilityStormEarthFire")], "ChenElusiveBrawler"),
             "HeroNexusHunter": ("guard", [("NexusHunterUpstage", "NexusHunterUpstage"), ("NexusHunterRevolvingSweep", None)], None),
             "HeroGenji": ("guard", [("GenjiCyberAgilityCyberShield", "GenjiCyberAgilityCyberShield")], "GenjiCyberAgilityCyberShield"),
             "HeroAnduin": ("given", [("AnduinDivineStarPowerWordShield", "AnduinDivineStarPowerWordShield")], "AnduinDivineStarPowerWordShield"),
             "HeroRexxar": ("regen", [("RexxarMendPet", None)], None), "HeroL90ETC": ("regen", [("L90ETCGuitarSolo", None)], None)}
# the candidates of the rest, where the tooltip table (heal_sources.json) was wrong: Genji without Cyber Shield has none. Abathur: see LOCUST_LEECH
SELF_MAYBE = {"HeroAbathur": [("AbathurLocustStrain", None), ("AbathurUltimateEvolution", "AbathurHeroicAbilityUltimateEvolution")], "HeroGenji": []}
# Abathur's unexplained self healing = the life his Locusts leech (CEffectDamage AbathurLocustWeaponDamage, LeechFraction
# Life 0.2) + what shields soaked on his Ultimate Evolution clone (2026-12-14, builds 97039 - 97771 played back: 3,762 of
# 3,743, r 0.999; 8,498 of 8,416, r 0.98; 2,686 of 2,440; 9,602 of 7,942: a full Locust leeches nothing). From 98304 on the
# score no longer holds it, so it is only given out up to what each 10 s window leaves unexplained
LOCUST_LEECH = 0.2
KILLWIN = 10 * 16     # damage that led to a kill: what the victim took in its last 10 s (game loops)
RECAP = 15 * 16       # death recap window: the last 15 s before a death (game loops)
XP_WHO = {"lh": "돌격병", "globe": "돌격병", "camp": "용병", "obj": "기타 (전장 목표 등)", "struct": "구조물", "hero": "적 영웅",
          "time": "시간", "team": "팀"}     # experience: where it came from (the donut's second split)
SLOT = 5               # seconds per time slot of the rows (the page's time / level range filter; 15 before 2026-12-10)
# what is not read straight off the game's records: shown hatched (slice) or flagged (whole measure), with why and how
WHY = {
    "aa": ("일반 공격 추가분 (추정)",
           "게임 기록에는 일반 공격 한 방의 최종 피해만 남고, 기본 공격력과 특성·버프·치명타로 늘어난 몫이 나뉘어 있지 않음.",
           "영웅 기본 공격력(영웅 데이터의 무기 피해) × (1 + 레벨당 성장률)^(그 순간 팀 레벨 − 1) 을 기본 몫으로 두고, "
           "실제 한 방 피해에서 그걸 넘은 만큼을 추가분으로 셈. 상대 방어력·피해 감소가 있으면 추가분이 실제보다 작게 잡힘."),
    "other": ("이름 확인 안 됨",
              "기록의 효과 번호를 이름으로 바꿀 때 게임에서 직접 확인한 기준 번호 사이를 추정하는데, 이 번호는 이 경기의 "
              "다른 영웅 효과로 풀림 → 번호가 몇 칸 어긋난 것으로 보고 이름을 붙이지 않음.",
              "피해·치유량과 대상은 기록 그대로(정확). 어떤 기술인지만 모름."),
    "raw": ("기술 이름 못 찾음",
            "효과 id 는 알지만 그 효과를 쓰는 기술·특성 버튼을 찾지 못함(영문 id 그대로 표시).",
            "양과 대상은 기록 그대로(정확). 이름은 게임 내부 id."),
    "pre": ("기술 이름 유추",
            "효과 id 가 영웅 기술 표에 바로 없어서, id 앞부분이 가장 길게 같은 다른 효과의 기술 이름을 붙임.",
            "양과 대상은 기록 그대로(정확). 이름만 앞부분 일치로 유추."),
    "nm": ("효과 번호 유추",
           "이 효과 번호는 게임에서 직접 확인한 기준 번호가 아니어서, 가까운 기준 번호 사이 위치로 이름을 추정함"
           "(1~3칸 어긋날 수 있음).",
           "후보 중 기록 종류(피해/치유)와 맞고, 이 영웅 이름이 들어가고, 가장 가까운 것. 양과 대상은 기록 그대로(정확)."),
    "none": ("기록 없음 (점수 나머지)",
             "리플레이 점수에는 있지만 그 몫에 해당하는 효과 기록이 하나도 잡히지 않음. 치유·자신 치유에서는 주로 버프로 "
             "계속 차는 지속 회복, 회피·보호로 막은 피해, 돌격병을 때려 얻은 흡혈(돌격병이 저장 전에 죽으면 기록이 사라짐).",
             "이 조각 = 점수 − 기록으로 나눈 몫. 기술·대상은 알 수 없음."),
    "scaled": ("합계는 정확, 비율은 추정",
               "돌격병·용병·소환수는 게임이 10초마다 저장하기 전에 죽으면 그 기록이 사라져 일부만 잡힘.",
               "합계 = 리플레이에 저장된 점수(정확). 기술·대상 비율 = 잡힌 기록의 비율로 나눔. 범위를 지정하면 경기 전체의 "
               "배율을 그대로 씀."),
    "lust": ("남에게 준 흡혈 (추정)",
             "이 기술은 아군에게 일반 공격 흡혈 버프를 걸고 그 회복을 시전자의 치유 점수로 치지만, 버프가 붙여 준 흡혈은 게임 기록에 "
             "남지 않음.",
             "리플레이 명령 기록에서 시전 시점을 찾고(특성을 고른 뒤 처음 쓴 기술, 재사용 대기시간 간격), 그 뒤 지속시간 동안 "
             "아군 일반 공격 피해 기록 × 흡혈 비율. '기록 없음' 몫을 넘지 않게 자름. 시전 범위 밖 아군도 넣고, 죽은 돌격병에게 준 "
             "일반 공격은 기록이 빠져 조금 적게 잡힐 수 있음."),
    "lustrec": ("남에게 준 흡혈",
                "이 기술은 아군에게 일반 공격 흡혈 버프를 걸고, 게임은 그 흡혈을 시전자의 치유 점수로 침(흡혈한 아군의 자신 치유가 "
                "아님: 12-08 용의 둥지 그레이메인 자신 치유 0, 11-28 블랙하트 항만 레가르 치유 점수 − 기록 = 아군·자신 흡혈 합과 같음).",
                "회복량은 흡혈 기록 그대로(정확). 리플레이 명령 기록에서 시전 시각을 찾고 지속시간 안에 아군 일반 공격으로 생긴 회복 기록을 "
                "시전자 쪽으로 옮김, 대상 = 흡혈한 아군. 그 시간에 아군이 원래 가진 흡혈(특성 등)도 같이 옮겨질 수 있음."),
    "leechfit": ("남에게 준 흡혈 (XML 규칙)",
                 "게임 데이터(XML)가 이 버프의 흡혈을 거는 사람의 치유 점수로 정해 둠(VitalDamageLeechScoreArray = Healing: 아나 "
                 "나노 강화제, 말가니스 흡혈 오라). 흡혈 기록은 흡혈한 아군 이름으로 남음.",
                 "10초 칸마다, 아군의 일반 공격 흡혈 기록 중 그 아군의 자신 치유 점수를 넘는 몫이면서 거는 사람의 치유 점수에 빈자리가 "
                 "있는 만큼만 옮김. 대상 = 흡혈한 아군."),
    "ashield": ("아군에게 건 보호막",
                "게임 데이터(XML)가 이 보호막이 막은 피해를 거는 사람의 치유 점수로 정해 둠(ModifyScoreArray = Healing). 자기에게 "
                "써도 치유 점수. 보호막은 기록을 남기지 않고, 맞은 기록에 막힌 양만 남음.",
                "팀원이 맞을 때 보호막에 막힌 양을 10초 칸마다 더해, 그 칸의 치유 점수 중 기록으로 설명 안 되는 몫까지만 넣음. "
                "누구의 보호막인지는 기록에 없어서, 같은 팀에 보호막 주는 영웅이 둘이면 서로 섞일 수 있음."),
    "shield": ("자기 보호막 (막은 피해)",
               "게임은 자기 보호막이 막은 피해를 자신 치유 점수에 넣지만, 보호막은 치유 기록을 남기지 않음. 아군이 걸어 준 보호막은 "
               "받은 쪽 자신 치유에 들어가지 않음(받기만 한 영웅은 자신 치유 0).",
               "맞은 기록의 '보호막에 막힘' 양을 10초 칸마다 더해, 그 칸의 자신 치유 점수 중 기록으로 설명 안 되는 몫까지만 넣음. "
               "기록으로는 누가 건 보호막인지 몰라서, 같은 칸에 아군 보호막 등이 겹치면 조금 섞일 수 있음."),
    "guard": ("회피·막기로 막은 피해",
              "게임은 회피나 막기로 막은 피해를 자신 치유 점수에 넣지만(게임 데이터의 StormEvasion·StormProtect), 막은 공격은 피해 0 인 기록으로만 남음.",
              "자신 치유 점수 − 기록으로 나눈 몫. 보관 경기를 10초 칸마다 맞춰 보니 이 몫은 이 기술을 쓴 칸에서만 생기거나(일리단·바리안·줄 93~100%), 이 특성을 고른 경기에서만 생김(첸·키히라). "
              "대상 = 막은 공격을 한 쪽(막힌 기록 그대로, 10초 칸마다 점수에 맞춤). 기록이 사라진 몫은 '전체'로 둠."),
    "given": ("아군에게 준 보호막 (막은 피해)",
              "게임이 이 보호막이 막은 피해를 준 사람의 자신 치유 점수에 넣음. 보호막은 치유 기록을 남기지 않음.",
              "자신 치유 점수 − 기록으로 나눈 몫. 보관 2경기에서 아군이 보호막으로 막은 양이 10초 칸마다 이 몫의 98~100%를 설명함."),
    "regen": ("지속 회복 (기록 없음)",
              "이 기술의 회복은 시간에 걸쳐 차서 효과 기록을 남기지 않음.",
              "자신 치유 점수 − 기록으로 나눈 몫. 게임 데이터에서 이 영웅의 자신 치유 점수를 올리면서 기록이 없는 회복은 이 기술뿐이라 이 이름을 붙임. "
              "렉사르는 미샤가 회복한 양(게임이 렉사르의 자신 치유로 셈)."),
    "leech": ("식충이 흡혈한 양",
              "옛 빌드(97771 까지 확인)는 식충 공격의 흡혈(피해의 20%, 게임 데이터 LeechFraction)을 아바투르의 자신 치유 점수에 넣음. 치유 기록은 사라진 식충에 있어 남지 않음.",
              "식충이 준 피해 × 20% 를 10초 칸마다 더해, 그 칸의 자신 치유 점수 중 기록으로 설명 안 되는 몫까지만 넣음. 체력이 가득한 식충은 흡혈이 없어 실제보다 조금 크게 잡힐 수 있음."),
    "clone": ("복제체의 보호막 (막은 피해)",
              "게임은 최종 진화물 복제체의 보호막이 막은 피해를 아바투르의 자신 치유 점수에 넣음.",
              "복제체가 맞은 기록의 '보호막에 막힘' 양을 10초 칸마다 더해, 그 칸의 점수 중 기록으로 설명 안 되는 몫까지만 넣음."),
    "cc": ("군중 제어 전체가 추정",
           "게임은 군중 제어 시간을 종류별(기절·이동 불가·침묵·나머지) 합계로만 저장하고, 어떤 기술로 누구에게 걸었는지는 남기지 않음.",
           "적 영웅을 맞힌 기록마다 그 기술의 효과 트리(게임 XML)에서 찾은 군중 제어 지속시간을 더해 기술·대상 비율을 내고, "
           "종류별 점수에 맞춤. 피해가 없어 맞힌 기록이 없는 기술(변이 폭탄·수면총·도발 등)은 그 종류의 남는 시간을 그 기술 몫으로 두고, "
           "적이 걸려 있던 시간으로 확인될 때만 대상을 나눔. «후보»는 확인이 안 된 것. 같은 군중 제어는 앞의 것이 끝난 뒤에만 다시 셈. 정화·군중 제어 감소·특성의 지속시간 변화는 반영 안 됨."),
    "blind": ("실명으로 막은 피해 (치유 점수)",
              "게임은 적을 실명시켜 막은 평타 피해를 실명 건 영웅의 치유 점수에 넣음. 하지만 어떤 평타가 얼마였는지는 저장하지 않음.",
              "실명 중에 친 평타는 피해가 빈 기록으로 남음. 그 평타의 평소 피해를 더하되, 10초 칸마다 치유 점수 중 다른 기록으로 설명 안 되는 몫까지만 넣음. "
              "아군을 치유하지 않는 영웅은 치유 점수가 거의 다 이 값이라 점수와 견줘 확인함."),
    "hcut": ("막은 치유 전체가 추정",
             "게임은 치유 감소로 막은 양을 화면에 잠깐 띄우기만 하고, 점수에도 리플레이에도 남기지 않음. 남는 것은 줄어든 뒤의 치유뿐.",
             "치유 감소를 거는 공격이 맞은 순간부터 지속시간(게임 XML) 동안 그 적이 받은 치유를 거꾸로 셈: 막은 양 = 받은 치유 × 감소율 ÷ (1 − 감소율). "
             "아나의 생체 수류탄처럼 100% 막는 것은 같은 치유의 평소 양으로 셈. 자연 재생이 줄어든 몫은 기록이 없어 빠짐. "
             "실제 경기에서 치유가 정확히 그 비율로 줄어든 것을 확인한 영웅만 셈: 바리안, 누더기, 요한나, 루시우, 줄, 아나."),
}
# heroics / talents whose healing the game credits to the caster but leaves no record (a buff gives allies life steal)
LEECH_GIVERS = {"RehgarBloodlust": ("RehgarBloodlust", 6, 0.3, 90)}
CC_KINDS = [("TimeStunningEnemyHeroes", "기절"), ("TimeRootingEnemyHeroes", "이동 불가"), ("TimeSilencingEnemyHeroes", "침묵")]
CCLOG = []
CC_WORD = re.compile(r"Launch|Stun|Slow(ing|Move)?|Root|Silence|Sleep|Stasis|TimeStop|Blind|Polymorph|Taunt(ed)?|Target|Enemy|Behavior|De?buff|Daze|Final|"
                     r"Initial|Primary|Secondary|Channel(ed)?|Controller|Timer|Knockback|Interruption|Arrival|Post|Pull|Landing|Talent|Stopped|Missile|"
                     r"\d+PercentCCReduction|V$|s$")
# crowd control the table leaves out: area slows with no length of their own, and being thrown into the air (2026-12-15)
CC_EXTRA = [("WhitemaneInquisitionSlow", "둔화", 0.5), ("JunkratConcussionMineLaunchTarget", "기타", 1.25),
            ("LucioReverseAmpSlow", "둔화", 0.5), ("XalatathVoidConvergencePortalSlow", "둔화", 0.5)]
# the page splits CC by the kind word at a name's end: hard (can break a channel) / soft (2026-12-14). Sleep is a stun in the
# XML, polymorph / fear / taunt are silences, so the stun and silence scores are the hard part
def cc_word(b, k):
    if k == "기타":
        return "실명" if re.search("Blind|ShieldGlare", b) else "밀치기"
    return {"둔화": "감속", "속박": "이동 불가"}.get(k, k)          # the packs keep the old kind words
CC_REST = ("감속", "실명", "밀치기")
CC_NOT_HERO = re.compile(r"Merc|Minion|Structure|NonHero")        # stuns that take only those (Sylvanas' Black Arrows)
# English: the .hsd carries both languages (the viewer switches); game names come from the enus strings, the tool's
# own labels from here
TERM_EN = {"돌격병 처치": "Minion last hits", "경험치 구슬": "XP globes", "용병 캠프": "Merc camps", "전장 목표": "Objectives",
           "영웅 처치": "Hero kills", "시간 경과 (팀 공통)": "Over time (whole team)", "팀 몫 (아무도 없음)": "Team share (nobody there)",
           "시간": "Time", "팀": "Team", "자신": "Self", "돌격병·구조물": "Minions·Structures", "용병·중립": "Mercs·Neutral", "기타": "Other",
           "적 영웅": "Enemy heroes", "구조물": "Structures", "돌격병": "Minions", "공격로 용병": "Lane mercs",
           "용병": "Mercenaries", "기타 유닛": "Other units", "소환수": "Summons", "기타 (전장 목표 등)": "Other (objectives etc.)",
           "전체": "All", AA_BASE: "Basic attack", AA_PLUS: "Basic attack bonus (est.)", OBJ: "Battleground objective (mounts etc.)", UNIT: "Attack by a non-hero unit",
           "(기록 없음)": "(no record)", "(점수 합계)": "(score total)", "(기술 미확인)": "(skill unknown)",
           "(확인 안 된 효과)": "(unconfirmed effect)", "(알 수 없음)": "(unknown)",
           "기절": "Stun", "이동 불가": "Root", "침묵": "Silence", "감속 등 기타": "Slow etc.", "감속": "Slow", "실명": "Blind", "밀치기": "Knockback"}
WHY_EN = {
    "aa": ("Basic attack bonus (estimate)",
           "The game records only the final damage of each basic attack; the base attack damage and what talents, buffs "
           "and crits added are not split.",
           "Base share = the hero's weapon damage (hero data) × (1 + growth per level)^(team level at that moment − 1); "
           "whatever the hit did beyond that counts as the bonus. Enemy armor / damage reduction makes the bonus look smaller."),
    "other": ("Name not confirmed",
              "Effect numbers are turned into names by estimating between numbers confirmed in the game; this one "
              "resolved to another hero's effect in this game, so the number is taken as shifted and left unnamed.",
              "Amount and target are exact (straight from the record). Only the skill is unknown."),
    "raw": ("Skill name not found",
            "The effect id is known but no skill / talent button using it was found (shown as the raw id).",
            "Amount and target are exact. The name is the game's internal id."),
    "pre": ("Skill name guessed",
            "The effect id is not in the hero's skill table, so it gets the skill name of the effect sharing the longest prefix.",
            "Amount and target are exact. Only the name is guessed from the prefix."),
    "nm": ("Effect number guessed",
           "This effect number is not one confirmed in the game; its name is estimated from its place between the nearest "
           "confirmed numbers (may be off by 1-3).",
           "The closest candidate matching the record kind (damage / healing) and this hero's name. Amount and target are exact."),
    "none": ("No record (rest of the score)",
             "The replay score has this amount but no effect record for it was caught. For healing / self healing this is "
             "mostly regeneration from buffs, damage kept away by evasion or protection, and life steal off minions (lost when the "
             "minion dies before the save).",
             "This slice = score − what the records split. Skill and target unknown."),
    "scaled": ("Total exact, split estimated",
               "Minions, mercenaries and summons that die before the game's 10-second save lose their records, so only "
               "part is caught.",
               "Total = the score saved in the replay (exact). Skill / target split = the share of the records caught. "
               "With a range, the whole-game scale is used."),
    "lust": ("Life steal given to allies (estimate)",
             "This skill gives allies basic-attack life steal and the healing counts as the caster's healing score, but life "
             "steal from a buff leaves no game record.",
             "Cast times from the replay's commands (the skill first used after the talent, its cooldown apart), then allied "
             "basic-attack damage records over the buff's duration × the life steal share, cut to the '(no record)' rest. "
             "Allies out of range count too; hits on minions that died lose their records, so it can come out a little low."),
    "lustrec": ("Life steal given to allies",
                "This skill gives allies basic-attack life steal, and the game counts that healing as the caster's healing "
                "score, not the ally's self healing.",
                "Amounts are the life steal records as they are (exact). Cast times from the replay's commands; heal records "
                "from allied basic attacks during the buff are moved to the caster, target = the ally who stole. An ally's "
                "own life steal (talents) in that time moves too."),
    "leechfit": ("Life steal given to allies (XML rule)",
                 "The game data (XML) scores this buff's life steal as the caster's healing (VitalDamageLeechScoreArray = "
                 "Healing: Ana's Nano Boost, Mal'Ganis's Vampiric Aura). The life steal records carry the ally's name.",
                 "Per 10 s window: the ally's basic attack life steal past his self healing score, as far as the caster's "
                 "healing score has room. Target = the ally who stole."),
    "ashield": ("Shields on allies",
                "The game data (XML) scores the damage this shield absorbs as the caster's healing (ModifyScoreArray = "
                "Healing), also on himself. Shields leave no record; the hits keep the amount they absorbed.",
                "What the team's shields absorbed, per 10 s window, up to the healing the records leave unexplained there. "
                "Whose shield it was is not recorded: two shield givers on a team can mix."),
    "shield": ("Own shields (damage absorbed)",
               "The game counts damage absorbed by the hero's own shields as self healing, but shields leave no heal "
               "record. Shields from allies do not count for the one who got them.",
               "The 'blocked by shields' part of the hits taken, per 10 s window, up to the self healing score the records "
               "leave unexplained in that window. Records don't say whose shield it was, so allied shields "
               "in the same window can mix in a little."),
    "guard": ("Damage kept away by evasion / parry",
              "The game scores damage evaded or parried as self healing (StormEvasion / StormProtect in the game data), and the attack is recorded with no damage.",
              "Self healing score − what the records split. In the kept games this part appears only in the 10 s windows where this ability was used "
              "(Illidan, Varian, Zul: 93-100%) or only in games with this talent (Chen, Kihira). Target = whose attack it was (the blocked hits as recorded, fitted to the score per 10 s window); hits whose record was lost are under 'all'."),
    "given": ("Shields given to allies (damage absorbed)",
              "The game puts what this shield absorbs into the giver's self healing score. Shields leave no heal record.",
              "Self healing score − what the records split. In 2 kept games the allies' absorbed damage explains 98-100% of it, window by window."),
    "regen": ("Healing over time (no record)",
              "This ability heals over time, which leaves no effect record.",
              "Self healing score − what the records split. It is this hero's only unrecorded heal the game data scores as self healing. "
              "For Rexxar it is what Misha healed (the game counts it as Rexxar's self healing)."),
    "leech": ("Life the Locusts leeched",
              "Older builds (checked up to 97771) put the Locusts' life steal (20 % of their damage, LeechFraction in the game data) into Abathur's self healing score. The heal records are on Locusts that are gone.",
              "Locust damage × 20 % per 10 s window, up to the self healing score the records leave unexplained there. A Locust at full life leeches nothing, so this can be a little high."),
    "clone": ("The clone's shields (damage absorbed)",
              "The game puts what shields absorb on the Ultimate Evolution clone into Abathur's self healing score.",
              "The 'blocked by shields' part of the hits the clone took, per 10 s window, up to the self healing score the records leave unexplained there."),
    "cc": ("All of the CC dealt is an estimate",
           "The game keeps CC time only as totals per kind (stun / root / silence / the rest), not which skill hit whom.",
           "Every enemy-hero hit adds the CC duration found in that skill's effect tree (game XML), giving the skill / "
           "target split, scaled to the per-kind score. Abilities that deal no damage and so leave no hit (Poly Bomb, "
           "Sleep Dart, taunts) take the time of their kind that is left; targets are shown only when the enemies' own "
           "states confirm them. Likely = not confirmed. The same CC counts again only after it ran out. Cleanse, CC "
           "reduction and talent duration changes are not included."),
    "blind": ("Damage blocked by blinding (healing score)",
              "The game scores basic attack damage blocked by a blind as the blinder's healing, but not which attack or how much each.",
              "A basic attack made blind is recorded with nothing in it. Its usual damage is added up, per 10 s window only up to the "
              "healing score nothing else explains. Checked on heroes who heal no allies, whose healing score is almost all this."),
    "hcut": ("All of the healing prevented is an estimate",
             "The game only flashes the prevented amount on screen; neither the score nor the replay keeps it. What is left is the healing after the cut.",
             "The heals an enemy got from the moment a healing-reduction hit landed until it ran out (game XML) are worked back: prevented = healed x cut / (1 - cut). "
             "A 100% cut (Ana's Biotic Grenade) uses the usual amount of the same heal. Natural regeneration lost has no record and is left out. "
             "Only heroes whose heals were seen to drop by exactly that share in real games are counted: Varian, Stitches, Johanna, Lucio, Xul, Ana."),
}


def term_en(s):
    """English for one of the tool's own Korean labels ("<label> (<CC kind>)" too); other text unchanged"""
    if s in TERM_EN:
        return TERM_EN[s]
    m = re.fullmatch(r"(.*) \((기절|이동 불가|침묵|감속 등 기타|감속|기타)\)", s or "")
    return f"{term_en(m.group(1))} ({TERM_EN[m.group(2)]})" if m else s


def _dmg(a):
    """damage a hit really did: life lost (+32 Damaged) + shield eaten (+92); +96 (attempted) also holds a kill blow's
    overkill. Records without either (old/odd) keep +96"""
    return a.get(32, 0) + a.get(92, 0) if (32 in a or 92 in a) else a.get(96, 0)


def _blocked(a):
    """a hit an evasion / a parry / a protection kept away whole: attempted (+96, +100) but no life lost and no shield
    eaten. Checked on 45 games (2026-12-14): per 10 s window their sums are the self healing Evasion, Parry ... score
    (97-100 %). The victim's DamageTaken score counts them (Varian off by 0-1 % with, 5-20 % without), the attacker's
    HeroDamage does not (its error over all games 1.99 % -> 1.53 %)"""
    return a.get(96, 0) > 0.5 and 100 in a and 32 not in a and 92 not in a


def _dealt(a):
    """the damage a hit counts for its attacker: 0 when it was blocked whole"""
    return 0 if _blocked(a) else _dmg(a)


def _rag_core(recs, HU, heroes, team):
    """Ragnaros's Molten Core is a hero (hits on it count as hero damage dealt): the other unit of a
    Ragnaros player that enemy players damage"""
    out = set()
    for p, h in heroes.items():
        if h != "HeroRagnaros":
            continue
        for r in recs:
            u = r["tgt"]
            if r["kind"] == 0 and u[1] == p and u not in HU and r["src"][1] in team and team[r["src"][1]] != team[p]:
                out.add(u)
    return out


def _with_dth(recs, sync, build):
    """the keyframe records + the death history entries no keyframe caught (dth_script)"""
    import dth_script as DS
    DS.UTYPE.clear()
    DS.HEROIC.clear()
    DS.LIFE.clear()
    try:
        d = pathlib.Path(sync)
        store = DS.load(d if d.is_dir() else d.parent)
        if not store:   # a result kept before the death reader: only the leech copies (they are in the keyframes)
            return _leech_copies(recs)[0], None
        out, rep = DS.merge(recs, store, build)
        out, n = _leech_copies(out)
        rep["leech_copies"] = n
        print("death history:", rep)
        return out, rep
    except Exception:
        import traceback
        traceback.print_exc()
        return recs, None


def _leech_copies(recs):
    """a hit that leeches (Kerrigan's basic attack: shields) is also kept as a healing entry (kind 2, the
    damage amounts in it) in the attacker's own history. When the target was a non-player unit that died, its own
    damage entry is gone but that copy lives on: a kind 0 record is made from each copy with no kind 0 twin.
    (2026-12-08 brax 14.08.38: 53 copies, Kerrigan's siege records 51% -> 91%, all 97% -> 99%.)"""
    have = {(r["loop"], r["src"][1], r["tgt"], r["effect"]) for r in recs if r["kind"] == 0}
    add, seen = [], set()
    for r in recs:
        k = (r["loop"], r["src"][1], r["tgt"], r["effect"])
        if (r["kind"] == 2 and r["amt"].get(96, 0) > 0 and not 1 <= r["tgt"][1] <= 10 and 1 <= r["src"][1] <= 10
                and k not in have and k not in seen):
            seen.add(k)
            add.append(dict(r, kind=0, amt={f: v for f, v in r["amt"].items() if f not in (44, 68)}))
    return (sorted(recs + add, key=lambda r: r["loop"]) if add else recs), len(add)


def _not_heroes():
    """units the last _with_dth saw die as a non-hero type (dth_script.not_heroes)"""
    import dth_script as DS
    return DS.not_heroes()


NO_SIEGE = ("Zerg",)    # team-owned unit types whose damage the game's siege score leaves out (Braxis Holdout's
                        # Zerg wave: 2026-12-08 brax 14.08.38, siege records 103% -> about 100% without them)


def _no_siege(r):
    """a record on a team-owned unit the every-unit reader saw die as a NO_SIEGE type"""
    import dth_script as DS
    t = DS.type_at(r["tgt"], r["loop"])
    return bool(t) and t.startswith(NO_SIEGE)


def skill_label(eff, face, N, talents):
    """(label, is_talent, icon face) for one effect id."""
    if eff is None:
        return "(알 수 없음)", False, None
    if eff.startswith("#"):          # past the end of the effect list: the battleground's own (Volskaya's Triglav)
        return OBJ, False, None
    if eff.startswith("?"):          # a number the effect list can't name (effect_history.Names)
        return "(확인 안 된 효과)", False, None
    # TracerHeroWeaponDamageHero = Tracer's basic attack on heroes; the button table ties it to her W (Melee), which
    # put 61% of her damage under Melee (2026-12-09)
    if face == "@AA" or (re.search(r"Weapon\w*Damage(Hero)?$", eff) or eff.startswith("RangedAttack")) and "Talent" not in eff:
        return AA_BASE, False, "@AA"
    if face:
        name = N["strings"].get(f"Button/Name/{face}")
        if name:
            return name, face in talents, face
    return eff, False, None


def hero_keys(h):
    """[(key, button, is talent)] naming one hero's effects by their own ids, longest key first; talents first.
    Talent keys: the button id without the ability it upgrades, the hero's name, "Talent" and Passive/Dummy
    (KaelthasFlamestrikeBurnedFleshTalent -> BurnedFlesh): a talent that adds damage of its own has an effect named
    after it (KaelthasFlamestrikeBurnedFleshTalentDamage), the same split the game's death recap shows.
    Ability keys (Q/W/E/R/trait): button and ability ids without the hero's name (HanzoStormBow -> StormBow).
    Heroics (level 10) count as abilities, not talents."""
    hero = (h.get("unitId") or "")[4:]
    strip = lambda k: k[len(hero):] if hero and k.startswith(hero) else k
    tal, abil = [], []
    for lv, lst in (h.get("talents") or {}).items():
        for t in lst if isinstance(lst, list) else []:
            b = t.get("buttonId") or ""
            if lv == "Level10":
                continue
            k, ab = b, t.get("abilityId") or ""
            if ab and k.startswith(ab) and len(k) > len(ab):
                k = k[len(ab):]
            else:
                k = strip(k)
            k = re.sub(r"(Passive|Active|Dummy)$", "", k.replace("Talent", ""))
            if len(k) >= 5:
                tal.append((k, b, True))
    groups = list((h.get("abilities") or {}).values())
    for sub in (h.get("subAbilities") or {}).values():
        groups += list(sub.values())
    for lst in groups:
        for x in lst if isinstance(lst, list) else []:
            b = x.get("buttonId") or ""
            if x.get("abilityType") in ("Z", "B", "Spray", "Voice") or not b:
                continue
            for k in {strip(b), strip(x.get("abilityId") or "")}:
                k = re.sub(r"(Button|FireTargetPoint|Targeted|Passive|Dummy)$", "", k)
                if len(k) >= 4 and ":" not in k:
                    abil.append((k, b, False))
    names = {k for k, _, _ in abil}
    keep = []
    for k, b, t in tal:
        for n in names:            # JunkratTasteForExplosionsFragLauncher: the ability's name at the end too
            if k.endswith(n) and len(k) - len(n) >= 6:
                keep.append((k[:-len(n)], b, t))
        keep.append((k, b, t))
    # a talent key that is only an ability's name (JunkratSpreadVolleyFragLauncherTalent -> FragLauncher) would
    # take over the ability's own effects
    tal = [(k, b, t) for k, b, t in keep if not any(k in n for n in names)]
    return sorted(tal, key=lambda t: -len(t[0])) + sorted(abil, key=lambda t: -len(t[0]))


# effects named like a basic attack that carry an ability / talent of their own in the id: the bonus hit is its own
# row, as Tychus's Minigun already was (VarianHeroWeaponHeroicStrikeDamage was counted as Varian's basic attack,
# OrpheaWeaponOverflowingChaosDamage as Orphea's; 2026-12-10). Fenix's weapon modes are his basic attacks.
AA_NAMED_KEEP = {"FenixPhaseBomb"}


def aa_bonus_face(eff, keys, strings):
    """(button, is talent) when a weapon-named effect names one of the hero's own abilities / talents"""
    if not eff or not keys or not re.search(r"Weapon\w*Damage(Hero)?$", eff):
        return None
    core = re.sub(r"(Hero)?Weapon|Damage(Hero)?$", "", eff)
    for k, b, t in keys:
        if len(k) >= 5 and k in core and b not in AA_NAMED_KEEP and strings.get(f"Button/Name/{b}"):
            return b, t
    return None


def named_in(btn, eff, hero):
    """where (end of the match, 0 = not) the effect id names that button (its id without the hero's name, any run of its words:
    SylvanasBlackArrowsUnstablePoisonTalent -> UnstablePoison in SylvanasBlackArrowUnstablePoisonTalentDamage);
    "@AA" when the id is a weapon / attack one that names no other ability"""
    if not btn or not eff:
        return 0
    if btn == "@AA":
        m = re.search(r"Weapon|Attack", eff)
        return m.end() if m else 0
    h = (hero or "")[4:]
    core = btn[len(h):] if h and btn.startswith(h) else btn
    core = re.sub(r"(Talent|Hotbar|Active|Passive|Button|Mastery|QuestToken)+$", "", core)
    words = re.findall(r"[A-Z][a-z0-9]*|[a-z0-9]+", core)
    best, el = 0, eff.lower()
    for i in range(len(words)):            # any run of its words (AurielSearingLightRayOfHeavenTalent: SearingLight)
        for j in range(i + 1, len(words) + 1):
            k = "".join(words[i:j]).lower()
            if (len(k) >= 7 or j - i >= 2 and len(k) >= 6) and k in el:
                best = max(best, el.rindex(k) + len(k))
    return best


def own_face(eff, keys):
    """(button, is talent) when the effect id names one of the hero's own talents or abilities."""
    if not eff or not keys:
        return None
    for k, b, t in keys:
        if k in eff:
            return b, t
    # effects not named with the talent's whole id: BlessedChampionCreateHealer <- UtherEternalDevotionBlessedChampion
    core = re.sub(r"(Hero)?(Primary|Secondary)?(Damage|CreateHealer|Healer|Heal|HealTarget|ModifyUnit|DoT)+$", "", eff)
    if len(core) >= 8:
        for k, b, t in keys:
            if t and core in k:
                return b, t
    return None


def user_casts(replay, player):
    """{ability link: [game loops]} of one player's ability commands (replay.game.events; player = 1-based details order)"""
    import replay_events as RE
    arc = RE.mpyq.MPQArchive(str(replay))
    det = RE.protocol.decode_replay_details(arc.read_file("replay.details"))
    init = RE.protocol.decode_replay_initdata(arc.read_file("replay.initData"))
    ws = det["m_playerList"][player - 1]["m_workingSetSlotId"]
    uid = next((sl["m_userId"] for sl in init["m_syncLobbyState"]["m_lobbyState"]["m_slots"]
                if sl.get("m_workingSetSlotId") == ws), None)
    out = collections.defaultdict(list)
    if uid is None:
        return out
    for e in RE.protocol.decode_replay_game_events(arc.read_file("replay.game.events")):
        if e["_event"] == "NNet.Game.SCmdEvent" and e.get("m_abil") and e["_userid"]["m_userId"] == uid:
            out[e["m_abil"]["m_abilLink"]].append(e["_gameloop"])
    return out


def cast_loops(casts, picked, cooldown):
    """the casts of a talent-granted ability: the link first used after the talent was picked (never before), its uses at
    least 80% of the cooldown apart; the earliest such link"""
    best = None
    for link, loops in casts.items():
        loops = sorted(loops)
        if loops[0] < picked or loops[0] > picked + 16 * 600:
            continue
        keep = [loops[0]]
        for x in loops[1:]:
            if x - keep[-1] >= 0.8 * cooldown * 16:
                keep.append(x)
        if any(b - a < 0.8 * cooldown * 16 for a, b in zip(loops, loops[1:])) and len(keep) < 0.5 * len(loops):
            continue            # used far more often than the cooldown allows: not this ability
        if best is None or loops[0] < best[0][0]:
            best = (keep, link)
    return best[0] if best else []


def game_version(replay):
    """the replay's game version "2.55.10.94387" (the header), "" when the file is gone"""
    try:
        import timeline as T
        v = T.protocol.decode_replay_header(T.mpyq.MPQArchive(str(replay)).header["user_data_header"]["content"])["m_version"]
        return f"{v['m_major']}.{v['m_minor']}.{v['m_revision']}.{v['m_build']}"
    except Exception:
        return ""


def build(sync, meta_path):
    """Per hero five measures, each a list of rows [skill, other side, amount]; the page groups them either way.
      hero   damage to enemy heroes          (records, exact)
      siege  structures / minions / mercs    (totals: the replay's own score; skill split: the records caught,
                                              minions die before the next keyframe so only part of them is caught)
      healed healing given                   (records)
      taken  damage taken, by attacker       (records)
      cc     crowd control time by kind      (the replay's score: stun / root / silence / the rest)
    Basic attacks are split into the weapon's base damage at the hero's level (herodata weapon damage, +scale per
    level, team level from the tracker) and what went past it (talents, buffs, crits: an estimate)."""
    import replay_analyze as RA
    quick = not sync          # quick: the replay file alone (scores, levels, talents, deaths), no effect records
    meta = meta_path if isinstance(meta_path, dict) else json.loads(pathlib.Path(meta_path).read_text(encoding="utf-8"))
    players = {int(k): v for k, v in meta["players"].items()}
    build_no = int(str(meta["build"]).rsplit(".", 1)[-1])
    name_of = None if quick else EH.Names(build_no, [v["hero"] for v in players.values() if v["hero"]])
    RULES = EH.score_rules()
    N = GD.strings(build_no)
    NE = GD.strings(build_no, "en")["strings"]
    talents = set(N["talent_faces"].values())
    faces = {} if quick else GD.effect_faces([v["hero"] for v in players.values() if v["hero"]], build_no)[0]
    NOREC = "(점수 합계)" if quick else "(기록 없음)"
    trk = RA.from_tracker(meta["replay"])
    score = trk["scores"]
    levels = {t: sorted((loop, lv) for lv, loop in d.items()) for t, d in trk["team_level"].items()}
    weapon, tal_keys, tal_by_id, own_w = {}, {}, {}, {}
    for h in GD.herodata(build_no).values():
        for lv, lst in (h.get("talents") or {}).items():
            for t in lst if isinstance(lst, list) else []:
                if t.get("talentId"):
                    tal_by_id[t["talentId"]] = {"lv": int(lv[5:]), "buttonId": t.get("buttonId"), "icon": t.get("icon")}
        w = (h.get("weapons") or [{}])[0]
        if h.get("unitId") and w.get("damage"):
            weapon[h["unitId"]] = (w["damage"], w.get("damageScale") or 0)
        if h.get("unitId") in {v["hero"] for v in players.values()}:
            tal_keys[h["unitId"]] = hero_keys(h)
            hn = h["unitId"][4:]
            own_w[h["unitId"]] = ({re.sub(r"^(Hero)?(%s)?(Hero)?|Weapon$" % hn, "", w.get("nameId") or "")
                                   for w in h.get("weapons") or []} - {""},
                                  [x[4:] for x in h.get("heroUnits") or {}], h.get("hyperlinkId") or hn)

    def level(team, loop):
        lv = 1
        for at, n in levels.get(team, []):
            if at <= loop:
                lv = max(lv, n)
        return lv

    def face_by_name(eff):
        if not eff or eff.startswith(("#", "?")):
            return None
        if re.match(r"Hero[A-Z][a-z]", eff):     # HeroMuradinSkullcrackerDamage: named like MuradinSkullcracker
            eff = eff[4:]
        w = re.findall(r"[A-Z0-9][a-z0-9]*", eff)
        for n in range(len(w) - 1, 1, -1):
            pre = "".join(w[:n])
            got = collections.Counter(f for e, f in faces.items() if e.startswith(pre) and f != "@AA")
            if got:
                return got.most_common(1)[0][0]
        return None

    def who(p, me):
        if p == me:
            return "자신"
        if p in players and players[p]["hero"]:
            return MV.hero_name(N, players[p]["hero"])
        return OTHER.get(p, "기타")

    cache = {}

    ucode = {}

    # effects of talents a player did not pick can't be his: the effect-number guess avoids them (score audit
    # 2026-12-10: Ana with Nano Boost had "Eye of Horus" hero damage, Deckard without it "Rejuvenation Potion")
    abil_faces = {}
    for h in GD.herodata(build_no).values():
        if h.get("unitId") in {x["hero"] for x in players.values()}:
            abil_faces[h["unitId"]] = {a.get("buttonId") for g, lst in (h.get("abilities") or {}).items()
                                       if isinstance(lst, list) and g != "Heroic" for a in lst}
    cast_ids = {h["unitId"]: {x for g, lst in (h.get("abilities") or {}).items() if isinstance(lst, list) and g in ("Basic", "Heroic")
                              for a in lst for x in (a.get("abilityId") or a.get("nameId"), a.get("buttonId")) if x}
                for h in GD.herodata(build_no).values() if h.get("unitId")}
    cast_btn = {h["unitId"]: {a["buttonId"]: g == "Heroic" for g, lst in (h.get("abilities") or {}).items() if isinstance(lst, list)
                              and g in ("Basic", "Heroic", "Trait") for a in lst if a.get("buttonId")}
                for h in GD.herodata(build_no).values() if h.get("unitId")}
    picked_faces = collections.defaultdict(set)
    for t in trk.get("talents", []):
        info = tal_by_id.get(t["talent"]) or {}
        picked_faces[t["player"]].add(info.get("buttonId") or t["talent"])
    avoid_of = {}

    def avoid(p):
        if p not in avoid_of:
            hero = (players.get(p) or {}).get("hero")
            mine, base = picked_faces.get(p, set()), abil_faces.get(hero, set())
            keys = tal_keys.get(hero)
            hn = hero[4:] if hero else ""
            st = lambda x: re.sub(r"(Talent|Passive|Active|Hotbar)$", "", x[len(hn):] if x.startswith(hn) else x)
            took = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
            okst = {st(x) for t in took for x in (t, (tal_by_id.get(t) or {}).get("buttonId") or "")} | \
                {st(b) for b in base if b}
            notst = set()
            for h_ in GD.herodata(build_no).values():
                if h_.get("unitId") == hero:
                    for lst in (h_.get("talents") or {}).values():
                        for t in lst if isinstance(lst, list) else []:
                            if t.get("talentId") not in took:
                                notst |= {st(x) for x in (t.get("talentId") or "", t.get("buttonId") or "")}
            notst = {x for x in notst if len(x) >= 7 and not any(x in y for y in okst)}
            basest = {st(b) for b in base if b and len(st(b)) >= 5}

            def bad(n):
                f = faces.get(n)
                bs = [y for y in basest if y in n]
                if f in talents and f not in mine and f not in base:
                    # the face guess says an unpicked talent - but a name that is plainly his own ability's
                    # (ThrallFrostwolfResilienceCreateHealer, faced as a talent upgrading it) stays
                    sf = st(f)
                    if not bs or (sf in n and not any(sf in y for y in bs)):
                        return True
                # named after a talent of his he did not take (MonkComboWeaponTranscendence...: Kharazim with Iron
                # Fists) - unless that name is just his own ability's (ThrallFrostwolfResilience, a trait several
                # talents upgrade under the same name)
                hit = [k for k, b, t in keys or () if t and k in n and b not in mine] + [x for x in notst if x in n]
                return any(not any(x in y for y in bs) for x in hit)
            avoid_of[p] = bad if hero and p in picked_faces else None
        return avoid_of[p]

    SUMMON_HIT = re.compile(r"(Weapon\w*|Attack)Damage\d?$")
    SUMMON_HINT = {"AnubarakCarrionBeetle": "ScarabHostTrait", "AnubarakPassiveCarrionBeetle": "ScarabHostTrait"}

    def summon_label(eff, u):
        """a summon's (or a form's) attack the effect list calls a weapon (AbathurLocustWeaponDamage,
        JainaWaterElementalWeaponDamage, TychusOdinWeaponDamage, LaserDrillWeaponDamage, ZagaraRoachAttackDamage):
        the ability or talent that makes it, not "basic attack" (2026-12-09: Abathur's locusts were 100% basic
        attack). Only for effects that would be basic attack or a raw id; the hero's own weapons and its other hero
        units (Lost Vikings, D.Va's pilot) stay basic attack. Named by: the words of the effect id in the hero's
        ability/talent ids (abilities first, Summon/Spawn first), else the button most effects of that summon
        belong to, else SUMMON_HINT. None when nothing fits."""
        if not SUMMON_HIT.search(eff):
            return None
        hn = u[4:]
        weps, units, folder = own_w.get(u, (set(), [], hn))
        base = SUMMON_HIT.sub("", eff)
        rest = base[len(hn):] if base.startswith(hn) else base
        if not base.startswith(hn) and ((getattr(name_of, "owner", None) or {}).get(eff) or "").lower() not in (hn.lower(), folder.lower()):
            return None                                   # not this hero's effect
        if re.match(r"(Hero)?(%s)?(Hero)?Weapon" % hn, eff) or eff.startswith("RangedAttack") or not rest or \
                any(eff.startswith(x) for x in units) or any(w.startswith(rest) or rest.startswith(w) for w in weps):
            return None                                   # the hero's own attack
        keys = tal_keys.get(u) or []
        nm = lambda b: N["strings"].get(f"Button/Name/{b}")
        words = re.findall(r"[A-Z][a-z0-9]*", rest)
        for n in range(len(words), 0, -1):
            tok = "".join(words[:n])
            if len(tok) < 4:
                continue
            if nm(hn + tok):                              # a button of that very name (ChromieSandEcho = 모래 환영)
                return nm(hn + tok), hn + tok in talents, hn + tok
            cand = [c for c in keys if tok in c[0] and nm(c[1])]
            if cand:
                k, bt, tl = min(cand, key=lambda c: (c[2], not c[0].startswith(("Summon", "Spawn")), len(c[0])))
                return nm(bt), tl, bt
        got = collections.Counter(f for e2, f in faces.items() if e2.startswith(base) and e2 != eff and f != "@AA" and nm(f))
        if got:
            f = got.most_common(1)[0][0]
            return nm(f), f in talents, f
        for pre, key in SUMMON_HINT.items():
            if eff.startswith(pre):
                c = next((c for c in keys if c[0] == key), None)
                if c and nm(c[1]):
                    return nm(c[1]), c[2], c[1]
        return None

    VCHG = collections.Counter()      # labels the checked table changed (a count for the log)
    mapu = collections.Counter()      # (effect, player): +1 a hit by the hero itself, -1 by another unit of his

    def skill(num, p, kind):
        if (num, p, kind) not in cache:
            ucode[num, p, kind] = None if num in name_of.exact else "nm"
            u = players.get(p, {}).get("hero") or ""
            eff = name_of(num, u[4:] if u.startswith("Hero") else None, kind, avoid(p) if kind in (2, 3) else None)
            if eff and eff[0] == "?" and mapu[num, p] < 0:
                eff = "#" + eff[1:]    # an unknown number used by a unit of his that isn't his hero: a battleground
                # unit he holds (97771 Volskaya's Triglav, where the list has Xal'atath's effects the build hadn't)
            u = players.get(p, {}).get("hero") or ""
            others = [x["hero"][4:] for x in players.values() if x["hero"] and x["hero"] != u]
            if eff and u != "HeroAbathur" and any(eff.startswith(o) for o in others) and not eff.startswith(u[4:] or "-"):
                # (Abathur's Ultimate Evolution clone really uses the copied hero's effects: named as they are)
                cache[num, p, kind] = ((UNIT if p not in players else "(확인 안 된 효과)", False, None), eff)   # the number guess hit another hero's
                ucode[num, p, kind] = "other"
                return cache[num, p, kind]
            own = own_face(eff, tal_keys.get(u))
            if own and re.search(r"Weapon\w*Damage$", eff) and not re.match(u[4:] + r"(Hero|Weapon)", eff) \
                    and N["strings"].get(f"Button/Name/{own[0]}"):
                # a summon's attack (no name for the button in this build: named the usual way below, not by the
                # raw id - TassadarArchonWeaponDamage, 97771)
                lab = (N["strings"].get(f"Button/Name/{own[0]}"), own[1], own[0])
                cache[num, p, kind] = (lab, eff)
                return cache[num, p, kind]
            if not own and eff and u and (faces.get(eff) in (None, "@AA")) and not verified(u, eff):
                lab = summon_label(eff, u)
                if lab:
                    cache[num, p, kind] = (lab, eff)
                    return cache[num, p, kind]
            face = own[0] if own else faces.get(eff)
            guess = None if face else face_by_name(eff)
            lab = skill_label(eff, face or guess, N, talents)
            if p not in players and lab[0] == "(확인 안 된 효과)":
                lab = (UNIT, False, None)      # who hit is known (no hero), only the attack's name isn't
            if own and lab[2] == own[0]:
                lab = (lab[0], own[1], lab[2])
            if lab[0] == AA_BASE and (bon := aa_bonus_face(eff, tal_keys.get(u), N["strings"])):
                lab = (N["strings"][f"Button/Name/{bon[0]}"], bon[1], bon[0])
            vf = verified(u, eff)
            if vf and lab[2] not in (vf[0], vf[1]) and not (
                    lab[2] and lab[2] != "@AA" and named_in(lab[2], eff, u) > max(named_in(vf[0], eff, u), named_in(vf[1], eff, u))):
                # a checked skill / talent over the one the name / button table gave (Ana's basic attack was
                # Eye of Horus, Soothing Mist's heal Arcane Flare's, Vile Gas Shambling Horror's). Kept: a row named by
                # the effect's own id the checked one isn't in (Heroic Strike, Empower Sulfuras go through the weapon
                # but stay their own rows, 2026-12-10), the later name of the id being the more specific one
                # (XalatathShadowMarkToxicMarkDamage is Toxic Mark's); a talent's own effect goes to the talent's row
                old_lab, old_btn = lab[0], lab[2]
                sf, tf = vf[0], vf[1]
                if tf and N["strings"].get(f"Button/Name/{tf}") and (not sf or named_in(tf, eff, u)):
                    lab = (N["strings"][f"Button/Name/{tf}"], True, tf)
                elif sf == "@AA":
                    lab = (AA_BASE, False, "@AA")
                elif sf and N["strings"].get(f"Button/Name/{sf}"):
                    lab = (N["strings"][f"Button/Name/{sf}"], sf in talents, sf)
                VCHG[lab[0]] += 1
                VLOG.append((u, eff, old_lab, lab[0], vf, old_btn))
            if (lab[0] == eff or lab[0] == "(알 수 없음)") and p not in players:
                # not a hero's: name it by who owns it (the AI side's towers / minions, neutral mercenaries)
                e = eff or ""
                lab = ((("구조물" if re.search(r"Tower|Fort|Keep|Core|Cannon|Structure|Moonwell|Town|Wall|Gate", e) else
                         "공격로 용병" if e.startswith("MercLaner") else "돌격병") if p in (11, 12) else
                        "용병" if p == 15 else "기타 유닛"), False, None)
                ucode[num, p, kind] = None
            elif lab[0] == eff or lab[0] == "(알 수 없음)":
                ucode[num, p, kind] = "raw"
            elif lab[0] == OBJ:
                ucode[num, p, kind] = None
            elif guess and lab[2] == guess and lab[0] != AA_BASE:
                ucode[num, p, kind] = "pre"
            cache[num, p, kind] = (lab, eff)
        return cache[num, p, kind]

    ul = collections.defaultdict(collections.Counter)

    def note(lab, num, p, kind, v):
        ul[lab][ucode.get((num, p, kind)) or "ok"] += v

    heals = collections.defaultdict(list)
    agg = {p: {m: collections.Counter() for m in ("hero", "bs", "merc", "summ", "healed", "taken")} for p in players}
    aggn = {p: {m: collections.Counter() for m in agg[p]} for p in players}     # hit counts, same keys
    aggw = {p: {m: collections.defaultdict(collections.Counter) for m in agg[p]} for p in players}   # key -> window -> amount
    ids = collections.defaultdict(set)

    gates = (trk.get("gates") or [0])[0]
    # the game's own scores at every keyframe (kf_score, saved while playing back): window i = (kfl[i-1], kfl[i]],
    # the last one runs to the end of the game (the replay's end score). Results kept before this have none: then
    # the whole game is one window, as before.
    _sf = pathlib.Path(sync) if sync else None
    ksc = KS.load(_sf if _sf.is_dir() else _sf.parent) if _sf and not quick else {}
    kfl = sorted(ksc)

    def win(loop):
        return bisect.bisect_left(kfl, loop)

    XPS = {}
    if not quick:      # experience by source + minion last hits / took part (minion_stats)
        try:
            import minion_stats as MS_
            _r = MS_.analyze(meta["replay"], _sf if _sf.is_dir() else _sf.parent, {q: players[q]["team"] for q in players}, gates)
            XPS = {"xp": _r["xp"], "mn": _r["mn"], "tab": MS_.table(_r["mn"], players)}
        except Exception as e:
            print("minion stats:", e)
            XPS = {}
    cand_en = {}

    def bk(loop):
        """time slot of a record: SLOT seconds of game clock (0 = the gates open; earlier counts as slot 0)"""
        return max(0, int((loop - gates) / 16 // SLOT))

    fire = collections.defaultdict(lambda: collections.defaultdict(list))   # player -> talent label -> record loops

    def add(p, m, lab, eff, w, v, loop, n=1):
        if m != "taken" and lab[1]:
            fire[p][lab[0]].append(loop)
        agg[p][m][lab, (w, bk(loop))] += v
        aggw[p][m][lab, (w, bk(loop))][win(loop)] += v
        aggn[p][m][lab, (w, bk(loop))] += n
        ids[lab].add(eff)

    recs = [] if quick else EH.records(sync)
    if not quick:   # hits lost when a hero died between keyframes, read at the death
        recs, DTH_REP = _with_dth(recs, sync, build_no)
    dmgkey = {(r["effect"], r["loop"], r["src"]) for r in recs if r["kind"] == 0}   # heal records with one: life steal
    _dt = score.get("DamageTaken") or []
    HU = EH.hero_units(recs, players, {p: _dt[p - 1] for p in players if p - 1 < len(_dt) and _dt[p - 1]},
                       _not_heroes() if not quick else ())
    minion_heal = collections.defaultdict(list)     # Abathur -> [(loop, "leech" / "clone", target, amount)], see LOCUST_LEECH
    LIFE, vit_ = {}, {}
    if not quick:
        try:
            vit_ = survive.vitals(sync)
            LIFE = survive.fights(recs, players, HU, trk.get("deaths", []), vit_) if vit_ else {}
        except Exception as e:
            print("survive:", e)
    blocked = collections.defaultdict(list)         # player -> [(loop, attacker, amount)]: hits kept away whole
    died_at = collections.defaultdict(list)
    for x in trk.get("deaths", []):
        died_at[x["player"]].append(x["loop"])
    kdmg, kdmgn = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for r in recs:
        if 1 <= r["src"][1] <= 10:
            mapu[r["effect"], r["src"][1]] += 1 if r["src"] in HU else -1
    try:
        HCUTS = HCUT.prevented(recs, players, HU, trk.get("talents", []), lambda e, p: skill(e, p, 0)[1] or "") if recs else []
    except Exception as e:
        print("heal cut:", e)
        HCUTS = []
    try:
        BLKS = HCUT.blinded(recs, players, HU, lambda e, p: skill(e, p, 0)[1] or "",
                            lambda e, p: skill(e, p, 0)[0][0] in (AA_BASE, AA_PLUS) or "Weapon" in (skill(e, p, 0)[1] or "")) if recs else []
    except Exception as e:
        print("blind:", e)
        BLKS = []
    HD = HU | _rag_core(recs, HU, {p: v["hero"] for p, v in players.items()}, {p: v["team"] for p, v in players.items()})   # hero damage dealt: + Ragnaros's Molten Core
    # estimated breakdown (base x level / talents / attacker / target / rest) of each hero-vs-hero hit and hero heal:
    # rows carry it as an extra item the viewer shows when "보정" is on (none: an old pack without the table)
    try:
        ATB = {} if quick else AJ.table(build_no)
    except Exception:
        ATB = {}
    adj = {p: {"hero": collections.defaultdict(lambda: [0.0] * 7), "healed": collections.defaultdict(lambda: [0.0] * 3),
               "self": collections.defaultdict(lambda: [0.0] * 3)} for p in players}
    comp = {}
    if ATB:
        tal_at = collections.defaultdict(dict)
        for t in trk.get("talents", []):
            tal_at[t["player"]].setdefault(t["talent"], t["loop"])

        def eff_id(r):
            return skill(r["effect"], r["src"][1], 0 if r["kind"] == 0 or (r["effect"], r["loop"], r["src"]) in dmgkey else 3)[1]
        lv_of = lambda r: level(players[r["src"][1]]["team"], r["loop"])
        dm = [r for r in recs if r["kind"] == 0 and r["amt"].get(96, 0) > 0 and r["tgt"] in HU
              and r["src"][1] in players and r["tgt"][1] in players
              and players[r["src"][1]]["team"] != players[r["tgt"][1]]["team"]]
        U = ATB.get("_units", {})
        hp = lambda r: (lambda u: u and u[0] * (1 + u[1]) ** level(players[r["tgt"][1]]["team"], r["loop"]))(
            U.get(players[r["tgt"][1]]["hero"]))
        for r, c in zip(dm, AJ.damage(dm, eff_id, ATB, lv_of, lambda r, t: tal_at[r["src"][1]].get(t, 1e12) <= r["loop"], hp)):
            a = r["amt"]
            comp[id(r)] = [c["b"], c["t"], c["a"], c["d"], c["o"], a.get(92, 0), max(0, a.get(96, 0) - _dmg(a))]   # overkill: attempted past what the hit really did
        hl_ = [r for r in recs if r["kind"] == 2 and r["amt"].get(44, 0) > 0 and r["src"][1] in players]
        for r, c in zip(hl_, AJ.healing(hl_, eff_id, ATB, lv_of)):
            comp[id(r)] = [c["b"], c["c"], c["o"]]
    hits = collections.defaultdict(list)
    try:            # quest estimates: which quests count hits, and every player's damage hits in order
        import quest_table
        QR, QT = ({}, {}) if quick else (quest_table.rules(build_no), quest_table.goals(quest_table.quests(build_no)))
        QX = {} if quick else quest_table.exact_done(meta["replay"])
        QG = {} if quick else quest_table.globe_pickups(meta["replay"])     # regeneration globe pickups (exact quests)
    except Exception:
        QR, QT, QX, QG = {}, {}, {}, {}
    qhits = collections.defaultdict(list)
    QDTH = None
    if QR and not quick:
        try:
            import dth_script as DS
            QDTH = DS.load(sync)
        except Exception:
            QDTH = None
        QDTH = {**(QDTH or {}), "_td": quest_table.takedowns(trk)}      # + the replay's own takedowns
        try:        # + positions, minion deaths, energy ... for the quests of quest_extra, when a hero has one
            import quest_extra
            pk_ = {(t["player"], t["talent"]): t["loop"] for t in trk.get("talents", [])}
            if any(t in quest_extra.FN or t == "ZuljinRecklessness" for _, t in pk_) or any(v["hero"][4:] in quest_extra.BASE for v in players.values()):
                QDTH["_ex"] = quest_extra.load(meta["replay"], sync, pk_, any(t == "ThrallMaelstromWeapon" for _, t in pk_))
        except Exception as e:
            print("quest extra:", e)
    if QR:
        for r in sorted((r for r in recs if r["kind"] == 0), key=lambda r: r["loop"]):
            qhits[r["src"][1]].append(r)
    CCT = None if quick else GD.cc(build_no)
    for r in recs:
        s, t = r["src"][1], r["tgt"][1]
        if r["kind"] == 0 and r["amt"].get(96, 0) > 0.01:
            # (a "dummy" hit of 1/4096 does nothing; scaled up to the score it took Chen's whole siege
            # total once - HeroGenericDummyInterruptDamageCaster 9,832, 2026-12-10)
            v = _dmg(r["amt"])
            lab, eff = skill(r["effect"], s, r["kind"])
            note(lab, r["effect"], s, r["kind"], v)
            if t in agg and s != t and r["tgt"] in HU:
                add(t, "taken", lab, eff, who(s, t), v, r["loop"])
                if _blocked(r["amt"]):
                    blocked[t].append((r["loop"], s, v))
            if _blocked(r["amt"]):
                v = 0
            if s in agg and s != t and players[s]["hero"] == "HeroAbathur" and v > 0 and (name_of(r["effect"], "Abathur", None) or "").endswith("AbathurLocustWeaponDamage"):
                minion_heal[s].append((r["loop"], "leech", who(t, s) if r["tgt"] in HU or t not in players else "소환수", LOCUST_LEECH * v))
            if t in agg and s != t and players[t]["hero"] == "HeroAbathur" and r["tgt"] not in HU and r["amt"].get(92, 0) > 0:
                minion_heal[t].append((r["loop"], "clone", "자신", r["amt"][92]))
            if s not in agg or s == t or (t in players and players[t]["team"] == players[s]["team"]):
                continue
            parts = [(lab, v)]
            if lab[0] == AA_BASE and players[s]["hero"] in weapon and not ATB:
                dmg, sc = weapon[players[s]["hero"]]
                base = dmg * (1 + sc) ** (level(players[s]["team"], r["loop"]) - 1)
                parts = [(lab, min(v, base)), ((AA_PLUS, False, "@AA"), v - min(v, base))]
            m = ("hero" if r["tgt"] in HD else "summ") if t in players else "merc" if t == 15 else "bs"
            if m == "bs" and not quick and _no_siege(r):
                continue        # a battleground's own attack wave (Braxis Zerg), not in the siege score
            if m == "hero":
                u = players[s]["hero"] or ""
                hits[s].append((r["loop"], name_of(r["root"], u[4:] if u.startswith("Hero") else None, None),
                                r["effect"], lab, eff, r["tgt"], t))
            for lb, x in parts:
                if x > 0:
                    add(s, m, lb, eff, who(t, s) if m == "hero" else "소환수", x, r["loop"], 0 if lb[0] == AA_PLUS else 1)
                    if m == "hero" and r["tgt"] in HU and any(0 <= d - r["loop"] <= KILLWIN for d in died_at.get(t, ())):
                        kk = lb, (who(t, s), bk(r["loop"]))
                        kdmg[s][kk] += x
                        kdmgn[s][kk] += 0 if lb[0] == AA_PLUS else 1
            if m == "hero" and id(r) in comp:
                row = adj[s]["hero"][lab, (who(t, s), bk(r["loop"]))]
                for i, x in enumerate(comp[id(r)]):
                    row[i] += x
        elif r["kind"] == 2 and (v := r["amt"].get(44, 0)) > 0 and s in agg:
            # life steal has a damage record of the same hit (named as damage); any other heal record is a healer
            # effect (kind 3: no damage effect, no mana healer)
            hk = 0 if (r["effect"], r["loop"], r["src"]) in dmgkey else 3
            lab, eff = skill(r["effect"], s, hk)
            note(lab, r["effect"], s, hk, v)
            heals[s].append((lab, eff, t, v, r["loop"], comp.get(id(r))))

    # Bloodlust: the life steal it gives IS in the records (a heal by the ally's own basic attack, target = the enemy
    # hit), but the game scores it as the caster's healing, not the ally's self healing (LEECH_GIVERS; checked on 4
    # games, 2026-12-10): moved to the caster, target = the ally who stole. No such record -> the old estimate below.
    lust_moved = set()
    for p in ([] if quick else players):
        for tal, (btn, dur, share, cd) in LEECH_GIVERS.items():
            picked = next((t["loop"] for t in trk.get("talents", []) if t["player"] == p and t["talent"] == tal), None)
            if picked is None:
                continue
            try:
                loops = cast_loops(user_casts(meta["replay"], p), picked, cd)
            except Exception as e:
                print("leech casts:", e)
                loops = []
            lab = (N["strings"].get(f"Button/Name/{btn}", btn), True, btn)
            moved = []
            for a_ in players:
                if players[a_]["team"] != players[p]["team"]:
                    continue
                keep = []
                for h in heals[a_]:
                    if h[0][2] == "@AA" and any(c <= h[4] <= c + dur * 16 + 8 for c in loops):
                        moved.append((lab, h[1], a_, h[3], h[4], None))
                    else:
                        keep.append(h)
                heals[a_] = keep
            if moved:
                heals[p] += moved
                ul[lab]["lustrec"] += sum(h[3] for h in moved)
                lust_moved.add((p, tal))
    # shields: what a hero's shields soaked up is in each hit he took (+92), and the game counts his own shields in
    # his self healing (Johanna 19,756 self healing, no heal record, 19,856 soaked; heroes with only allies' shields
    # on them: self healing 0). Kept per player as (loop, amount); fitted to the score in the self healing below.
    soaked = collections.defaultdict(list)
    for r in recs:
        if r["kind"] == 0 and r["tgt"] in HU and r["tgt"][1] in players and (x := r["amt"].get(92, 0)) > 0:
            soaked[r["tgt"][1]].append((r["loop"], x))

    pics, SK, SKI, WHO, WHOI = {}, [], {}, [], {}
    RAW_SK = {"VehicleDragonKnightBullRushDamage": ("용기사 · 맹렬한 돌진", "Dragon Knight · Savage Charge", "abilitytalents/storm_ui_icon_dragonknight_savagecharge.png"),
              "DragonFireBreathDamage": ("용기사 · 화염 숨결", "Dragon Knight · Flame Breath", "abilitytalents/storm_ui_icon_dragonknight_flamebreath.png"),
              "VehicleDragonDragonFireBreathNapalmDamage": ("용기사 · 화염 숨결 (불길)", "Dragon Knight · Flame Breath (burn)", "abilitytalents/storm_ui_icon_dragonknight_flamebreath.png"),
              "VehicleDragonKnightAttackDamage": ("용기사 · 일반 공격", "Dragon Knight · Basic attack", "abilitytalents/storm_ui_icon_talent_autoattack_base.png"),
              # older builds' strings have no name for these (2026-12-10 audit)
              "ZagaraRoachAttackDamage": ("감염된 강하 · 바퀴 일반 공격", "Infested Drop · Roach attack", "abilitytalents/storm_ui_icon_zagara_infesteddrop.png"),
              "TassadarArchonSplashDamage": ("집정관 · 일반 공격 (튀는 피해)", "Archon · Basic attack (splash)", "abilitytalents/storm_ui_icon_tassadar_archon.png"),
              "TassadarArchonWeaponDamage": ("집정관 · 일반 공격", "Archon · Basic attack", "abilitytalents/storm_ui_icon_tassadar_archon.png"),
              # 97605: a basic attack (root AnubarakWeaponDamage, no ability) read one number off
              "AnubarakShieldRefreshDummyDamage": ("일반 공격", "Basic attack", "abilitytalents/storm_ui_icon_talent_autoattack_base.png")}

    def pic(rel):
        """icon file (relative to the image library); the page embeds it, the .hsd viewer loads it"""
        if rel:
            pics[rel] = None
        return rel or None

    def sk(lab):
        if lab not in SKI:
            SKI[lab] = len(SK)
            raw = RAW_SK.get(lab[0])        # effects the game files give no name (Dragon Knight): a name and an icon by hand
            SK.append({"n": raw[0] if raw else lab[0], "e": raw[1] if raw else skill_en(lab), "t": lab[1], "o": lab[0] == OBJ, "u": uncertain(lab),
                       "i": pic(raw[2]) if raw else pic(GD.button_icon(build_no, lab[2])) if lab[2] else None,
                       "id": ", ".join(sorted(map(str, ids.get(lab, ())))) or lab[0]})
        return SKI[lab]

    def skill_en(lab):
        if lab[0] in cand_en:
            return cand_en[lab[0]]
        m = re.fullmatch(r"(.*) \((기절|이동 불가|침묵|감속 등 기타|감속|기타)\)", lab[0])
        base, kind = (m.group(1), m.group(2)) if m else (lab[0], None)
        en = NE.get(f"Button/Name/{lab[2]}") if lab[2] and lab[2] != "@AA" else None
        en = en or term_en(base)
        return f"{en} ({TERM_EN[kind]})" if kind else en

    def uncertain(lab):
        """why this slice is not read straight off the records (a WHY key), or None"""
        if lab[0] == AA_PLUS:
            return "aa"
        if lab[0].startswith(("(기록 없음)", "(기술 미확인)")):
            return "none"
        c = ul.get(lab)
        if not c and lab[0].endswith(")") and " (" in lab[0]:       # a CC row: "<skill> (<kind>)"
            c = ul.get((lab[0].rsplit(" (", 1)[0], lab[1], lab[2]))
        if not c:
            return None
        bad = {k: v for k, v in c.items() if k != "ok"}
        if sum(bad.values()) > 0.5 * sum(c.values()):
            return max(bad, key=bad.get)
        return None

    def wh(name):
        if name not in WHOI:
            WHOI[name] = len(WHO)
            WHO.append(name)
        return WHOI[name]

    def rows(counter, nd=0, cnt=None, ext=None):
        """[skill, other side, amount, time slot (-1: no time, a score left without records)] + [hit count (None: no
        records)] when cnt is given (not in quick stats) + [estimated breakdown] when ext has the row: damage [base,
        talents, attacker, target, rest, shield eaten, overkill], healing [base, healing up/down, rest] (record sums:
        the viewer uses their shares of the row)"""
        out = []
        for (lab, w), v in sorted(counter.items(), key=lambda kv: -kv[1]):
            key = (lab, w)
            w, b = w if isinstance(w, tuple) else (w, -1)
            v = round(v, nd) if nd else round(v)
            if v > 0:
                out.append([sk(lab), wh(w), v, b if b is not None else -1])
                if cnt is not None and not quick:
                    n = cnt.get(key)
                    out[-1].append(None if n is None else round(n))
                    if ext and key in ext:
                        out[-1].append([round(x) for x in ext[key]])
        return out

    def rowsn(split_out, ext=None):
        return rows(split_out[0], cnt=split_out[1], ext=ext)

    def other_cast(p, b, en):
        """b is the crowd control of another ability the player casts himself (Poly Bomb reached from Arcane Rift)"""
        hero = players[p]["hero"] or "Hero"
        return b in cast_ids.get(hero, ()) and re.sub("^" + hero[4:], "", b) not in en

    ccsrc_of = {}

    def cc_sources(p):
        """[(behavior, kind, seconds, button)] of the crowd control the player's own abilities and picked talents have
        (2026-12-15). Many deal no damage, so no record shows them (Medivh's Poly Bomb, Ana's Sleep Dart, Kael'thas'
        Gravity Lapse, taunts ...): their time was shared out to whatever damage he did"""
        if p in ccsrc_of:
            return ccsrc_of[p]
        hero, bad_ = players[p]["hero"] or "Hero", avoid(p)
        st = lambda x: re.sub(r"(Talent|Passive|Active|Hotbar)$", "", re.sub("^" + hero[4:] + "(Mastery|CombatStyle|HeroicAbility)?", "", x)).replace("SleepingDart", "SleepDart")
        took = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
        mine, took_b = {}, {(tal_by_id.get(x) or {}).get("buttonId") or x for x in took}
        if hero == "HeroRehgar":         # his slow is the totem's, see below
            ccsrc_of[p] = []
            return []
        for x in took:
            mine[st(x)] = (tal_by_id.get(x) or {}).get("buttonId") or x
        for b, hr in cast_btn.get(hero, {}).items():
            if not hr or b in took or b in mine.values():      # a heroic ability: only the one taken
                mine[st(b)] = b
        out = {}
        for b, k, dur in [*CCT.kinds(), *CC_EXTRA]:
            if CC_NOT_HERO.search(b) or bad_ and bad_(b):
                continue
            fit = [x for x in mine if len(x) >= 5 and (m_ := re.search(re.escape(x), b, re.I)) and not re.match("(?!ed)[a-z]", b[m_.end():])
                   and (b.startswith(hero[4:]) or b.startswith(x))]       # (Devour is not Devouring Maw)
            if fit:
                x = max(fit, key=len)
                y = mine[x]
                # an ability's behavior with a name of its own is a talent's, often one long gone (Flamestrike's Combustion)
                if y not in took_b and CC_WORD.sub("", re.sub(re.escape(x), "", re.sub("^" + hero[4:], "", b), flags=re.I)):
                    continue
                k = cc_word(b, k)
                if (y, k) not in out or len(b) < len(out[y, k][0]):       # its variants (50PercentCCReduction): one
                    out[y, k] = (b, k, dur, y)
        ccsrc_of[p] = list(out.values())
        return ccsrc_of[p]

    nohit = {}

    def cc_estimate(p):
        """({kind: Counter{(label, enemy): seconds}}, the same with counts): every enemy-hero hit of a skill whose effect tree applies crowd
        control adds that CC's duration once (again only after the last one ran out: damage over time ticks)."""
        out, outn = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
        last, hs = {}, sorted(hits[p], key=lambda h: h[0])
        tied = {b for h in {(h[4] or "", h[1]) for h in hs} for b in CCT.cc_hit(*h) if not other_cast(p, b, h[0])}
        miss = collections.defaultdict(dict)           # button -> its own CC no effect of its hits leads to
        nohit[p] = collections.defaultdict(list)       # kind -> the buttons that hit nothing
        for b, kind, dur, y in cc_sources(p):
            if b not in tied:
                if any(h[3][2] == y and not other_cast(p, b, h[4] or "") for h in hs):
                    if not any(cc_word(x, CCT.kind_of(x)) == kind for h in hs if h[3][2] == y for x in CCT.cc_hit(h[4] or "", h[1])):
                        miss[y][b] = (kind, dur)
                        CCLOG.append(("hit", players[p]["hero"], y, b, kind, dur))
                else:
                    nohit[p][kind].append(y)
                    CCLOG.append(("no", players[p]["hero"], y, b, kind, dur))
        for loop, root, num, lab, eff, tu, t in hs:
            en = eff or ""
            cc = {**CCT.cc_hit(en, root), **miss.get(lab[2], {})}
            if not cc:
                continue
            best, bad_ = {}, avoid(p)
            cc = {b: x for b, x in cc.items() if not CC_NOT_HERO.search(b) and not (bad_ and bad_(b)) and not other_cast(p, b, en)}
            for b, (kind, dur) in cc.items():      # talent variants of one kind: the one named most like the hit
                sc_ = (sum(w in b for w in re.findall(r"[A-Z0-9][a-z0-9]*", en)), -len(b), b)
                kind = cc_word(b, kind)
                if kind not in best or sc_ > best[kind][0]:
                    best[kind] = (sc_, b, dur)
            for kind, (_, b, dur) in best.items():
                k = (b, tu)
                if k in last and loop < last[k]:
                    continue
                last[k] = loop + dur * 16
                ids[lab].add(eff)
                out[kind][(lab[0] + f" ({kind})", lab[1], lab[2]), (who(t, p), bk(loop))] += dur
                outn[kind][(lab[0] + f" ({kind})", lab[1], lab[2]), (who(t, p), bk(loop))] += 1
        return out, outn

    def sc(key, p):
        vals = score.get(key) or []
        return vals[p - 1] or 0 if p - 1 < len(vals) and vals[p - 1] else 0

    def wdelta(key, p):
        """the score gained in each keyframe window (None: no keyframe scores); the last window ends with the game"""
        if not kfl:
            return None
        f, prev, out = KS_FIELD[key], 0, []
        for L in kfl:
            v = max(prev, ksc[L].get(p, {}).get(f, 0))
            out.append(v - prev)
            prev = v
        out.append(max(0, sc(key, p) - prev))
        return out

    def wslot(i):
        """time slot of the middle of window i (for an amount the window has but no record shows)"""
        lo = kfl[i - 1] if i > 0 else gates
        hi = kfl[i] if i < len(kfl) else max(lo, meta.get("total_loops") or lo)
        return bk((lo + hi) / 2)

    def fitw(cells, colT, wt):
        """cells {(column, window): Counter{row key: amount}} -> Counter{row key: amount}: every window gets exactly
        its score (wt), every column (skill x target) keeps its whole-game total (colT) as far as both can hold
        (iterative proportional fitting); a window with a score but no record takes the columns' shares at its middle"""
        out, colT = collections.Counter(), dict(colT)
        tot = sum(colT.values())
        have = {i for _, i in cells}
        for i, x in enumerate(wt):
            if x > 0 and i not in have and tot > 0:
                for c, v in colT.items():
                    out[c[0], (c[1], wslot(i))] += x * v / tot
        for c, v in colT.items():
            colT[c] = max(0.0, v - sum(x * v / tot for i, x in enumerate(wt) if x > 0 and i not in have)) if tot else 0
        M0 = {k: sum(c.values()) for k, c in cells.items()}
        M = {k: v for k, v in M0.items() if v > 0}
        for _ in range(40):
            rs = collections.Counter()
            for (c, i), v in M.items():
                rs[i] += v
            M = {(c, i): v * wt[i] / rs[i] for (c, i), v in M.items() if rs[i] > 0}
            cs = collections.Counter()
            for (c, i), v in M.items():
                cs[c] += v
            M = {(c, i): v * colT.get(c, 0) / cs[c] if cs[c] > 0 else v for (c, i), v in M.items()}
        rs = collections.Counter()
        for (c, i), v in M.items():
            rs[i] += v
        for (c, i), v in M.items():        # window totals exact (the part the score states)
            f = v * wt[i] / rs[i] / M0[c, i] if rs[i] > 0 else 0
            for ok, x in cells[c, i].items():
                out[ok] += x * f
        return out

    # buffs the XML scores as the CASTER's healing (score_rules.json): shields an ally (or the caster) soaks with, and
    # life steal it grants allies. Active for a player when his hero defines it and, if a talent's, he picked it.
    hero_tal = {}
    for h in GD.herodata(build_no).values():
        if h.get("unitId") in {x["hero"] for x in players.values()}:
            hero_tal[h["unitId"]] = {t.get("talentId"): t.get("buttonId") for lst in (h.get("talents") or {}).values()
                                     if isinstance(lst, list) for t in lst if t.get("talentId")}

    def folder_of(unit):
        k = unit[4:] if unit.startswith("Hero") else unit
        got = collections.Counter(f for n, f in (name_of.owner if name_of else {}).items() if f and n.startswith(k))
        return got.most_common(1)[0][0] if got else k.lower()

    def xml_sources(p, key):
        """[(behavior, button)] of score_rules[key] active for player p"""
        u = (players.get(p) or {}).get("hero")
        if quick or not u:
            return []
        fo, tals = folder_of(u), hero_tal.get(u, {})
        picked = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
        out = []
        for f, bid, *_ in RULES.get(key, ()):
            if f and f != fo:
                continue
            if not f:            # a shared talent (Storm Shield): picked under any hero's name
                st = re.sub(r"^(TalentBucket|Talent)", "", bid)
                t = next((t for t in picked if st in t), None)
                if t:
                    out.append((bid, (tal_by_id.get(t) or {}).get("buttonId") or t))
                continue
            gate = max((t for t in tals if len(re.sub(r"Talent$", "", t)) > 8 and re.sub(r"Talent$", "", t) in bid),
                       key=len, default=None)
            if gate:
                if gate in picked:
                    out.append((bid, tals[gate] or gate))
                continue
            base = max((b for b in abil_faces.get(u, ()) if b and bid.startswith(re.sub(r"(Hotbar|Talent)$", "", b))),
                       key=len, default=None)
            out.append((bid, base))
        return out

    def src_label(src, what):
        btns = list(dict.fromkeys(b for _, b in src if b))
        ko = [N["strings"].get(f"Button/Name/{b}", b) for b in btns[:3]]
        en = [NE.get(f"Button/Name/{b}", b) for b in btns[:3]]
        lab = (f"{what[0]}: " + " · ".join(ko)) if ko else what[0]
        cand_en[lab] = (f"{what[1]}: " + " · ".join(en)) if en else what[1]
        return lab, bool(btns) and any(b in talents for b in btns), btns[0] if btns else None

    # life steal granted to allies (Ana's Nano Boost, Mal'Ganis's Vampiric Aura; Bloodlust has its cast times above):
    # the ally's own basic attack heal records, scored to the caster. Moved window by window, only as far as both
    # sides show it: the ally's records go past his self healing score there, the caster's healing score has room
    leech_moved = collections.Counter()
    for p in ([] if quick or not kfl else players):
        src = [x for x in xml_sources(p, "ally_leech") if not any(x[0].startswith(LEECH_GIVERS[k][0]) for k in LEECH_GIVERS)]
        if not src:
            continue
        lab = src_label(src, ("흡혈 부여", "Life steal granted"))
        team = players[p]["team"]
        room = collections.Counter({i: x for i, x in enumerate(wdelta("Healing", p) or [])})
        for h in heals[p]:
            if h[2] in players and players[h[2]]["team"] == team and h[2] != p:
                room[win(h[4])] -= h[3]
        moved = []
        for a_ in players:
            if a_ == p or players[a_]["team"] != team:
                continue
            ws = wdelta("SelfHealing", a_) or []
            own = collections.Counter()
            aa = collections.defaultdict(list)
            for j, h in enumerate(heals[a_]):
                if not (h[2] in players and players[h[2]]["team"] == team and h[2] != a_):
                    own[win(h[4])] += h[3]
                if h[0][2] == "@AA" and not (h[2] in players and players[h[2]]["team"] == team):
                    aa[win(h[4])].append(j)
            cut = {}
            for i, js in aa.items():
                tot = sum(heals[a_][j][3] for j in js)
                over = own[i] - (ws[i] if i < len(ws) else 0)
                m = min(tot, max(0.0, over), max(0.0, room[i]))
                if m > 0.5:
                    room[i] -= m
                    for j in js:
                        cut[j] = m / tot
            if cut:
                keep = []
                for j, h in enumerate(heals[a_]):
                    f = cut.get(j, 0)
                    if f > 0:
                        moved.append((lab, h[1], a_, h[3] * f, h[4], None))
                        if h[3] * (1 - f) > 0.01:
                            keep.append(h[:3] + (h[3] * (1 - f),) + h[4:])
                    else:
                        keep.append(h)
                heals[a_] = keep
        if moved:
            heals[p] += moved
            ul[lab]["leechfit"] += sum(h[3] for h in moved)
            leech_moved[p] += sum(h[3] for h in moved)

    heroes, who_icon, hero_en = [], {}, {}
    for p in sorted(players):
        v = players[p]
        d = {"p": p, "team": v["team"], "name": MV.hero_name(N, v["hero"]), "ne": MV.hero_name({"strings": NE}, v["hero"]),
             "icon": pic(GD.hero_icon(build_no, v["hero"])), "m": {}}
        hero_en[d["name"]] = d["ne"]
        who_icon[d["name"]] = d["icon"]
        a, an = agg[p], aggn[p]
        d["m"]["hero"] = {"rows": rows(a["hero"], cnt=an["hero"], ext=adj[p]["hero"]),
                          "note": f"리플레이 기록 점수 {sc('HeroDamage', p):,}", "ne": f"Replay score {sc('HeroDamage', p):,}"}
        def split(parts):
            """({(label, category): amount}, the same with hit counts): each category's total from the replay's score,
            split by the skill shares of the records caught for it (minions and mercenaries often die before the next
            keyframe). parts: (category, total, [(amounts, counts) of each record source]); a source shared by
            categories (structures / minions) gives each its hits in the share of the amount it gave it."""
            out, outn, share, srcn = collections.Counter(), collections.Counter(), {}, {}
            for cat, total, srcs, wt in parts:
                got = sum(sum(s.values()) for s, _, _ in srcs)
                if total <= 0:
                    continue
                if not got:
                    if wt and sum(wt) > 0:          # no record: the score where it was gained
                        for i, x in enumerate(wt):
                            if x > 0:
                                out[(NOREC, False, None), (cat or "전체", wslot(i))] += total * x / sum(wt)
                    else:
                        out[(NOREC, False, None), (cat or "전체", None)] += total    # healing: no category, the whole score
                    continue
                cells, colT = collections.defaultdict(collections.Counter), collections.Counter()
                for s, sn, sw in srcs:
                    srcn[id(sn)] = sn
                    for (lab, (w, b)), x in s.items():
                        ok = (lab, (w if cat is None else cat, b))
                        colT[lab, ok[1][0]] += total * x / got
                        share.setdefault((id(sn), (lab, (w, b))), []).append((ok, total * x / got))
                        for i, y in sw.get((lab, (w, b)), {}).items():
                            cells[(lab, ok[1][0]), i][ok] += y
                if wt and sum(wt) > 0:
                    # 10 s windows: each window's records scaled to the score it gained, skills kept at their split
                    out.update(fitw(cells, colT, [x * total / sum(wt) for x in wt]))
                else:
                    for (c, i), cc in cells.items():
                        for ok, y in cc.items():
                            out[ok] += total * y / got
            for (i, k), lst in share.items():
                n, tot = srcn[i].get(k, 0), sum(x for _, x in lst)
                for ok, x in lst:
                    outn[ok] += n * x / tot if tot else 0
            return out, outn

        def exact(total, cnt, cntn, cntw=None, wt=None, nl=None):
            """healing: the records as they are (the amount that went in, overhealing already left out: Healed = LifeChanged
            in every record checked) and the score's rest as one "(기록 없음)" slice (regeneration buffs leave no record);
            records past the score (rare) are scaled down to it.
            With the 10 s scores (wt: the score gained per window, cntw: key -> window -> recorded): the rest is put where
            it was gained (the score gained beyond the records, window by window), and records past the score are cut in
            the windows where they go past it"""
            out, outn = collections.Counter(), collections.Counter(cntn)
            got = sum(cnt.values())
            if total <= 0:
                return out, collections.Counter()
            f = min(1.0, total / got) if got else 0
            if wt and sum(wt) > 0 and cntw is not None:
                wt = [x * total / sum(wt) for x in wt]
                rec = collections.Counter()
                for k, ws in cntw.items():
                    for i, x in ws.items():
                        rec[i] += x
                S = K = U = 0.0
                keep, sl_ = {}, []
                for i, x in enumerate(wt):
                    S += x
                    k = rec[i] if f >= 1 else min(rec[i], max(0.0, S - K))
                    keep[i] = k / rec[i] if rec[i] else 0
                    K += k
                    u = max(U, S - K)
                    sl_.append(u - U)
                    U = u
                for k, x in cnt.items():
                    if k in cntw:
                        out[k] += sum(y * keep.get(i, 0) for i, y in cntw[k].items())
                    else:
                        out[k] += x * f         # estimates without a time window (Bloodlust)
                left = total - sum(out.values())
                if left > 0.5 and U > 0:
                    for i, x in enumerate(sl_):
                        if x > 0:
                            out[nl or (NOREC, False, None), ("전체", wslot(i))] += left * x / U
                return out, outn
            for k, x in cnt.items():
                out[k] += x * f
            if total - got * f > 0.5:
                out[nl or (NOREC, False, None), ("전체", None)] += total - got * f
            return out, outn

        s_b, s_m, s_s = sc("StructureDamage", p), sc("MinionDamage", p), sc("SummonDamage", p)
        rest = sc("SiegeDamage", p) - s_b - s_m - s_s
        aw = aggw[p]
        B, S_ = (a["bs"], an["bs"], aw["bs"]), (a["summ"], an["summ"], aw["summ"])
        w_b, w_m, w_s, w_g = (wdelta(k, p) for k in ("StructureDamage", "MinionDamage", "SummonDamage", "SiegeDamage"))
        w_r = [max(0, g - x - y - z) for g, x, y, z in zip(w_g, w_b, w_m, w_s)] if w_g else None
        d["m"]["siege"] = {"rows": rowsn(split([("구조물", s_b, [B], w_b), ("돌격병", s_m, [B], w_m), ("소환수", s_s, [S_], w_s),
                                                 ("기타 (전장 목표 등)", rest, [B, S_], w_r)])), "est": "scaled", "note": (
            f"합계 = 리플레이 기록 공성 점수 {sc('SiegeDamage', p):,} (구조물·돌격병·소환수 점수, 나머지는 기타). "
            f"기술 비율은 잡힌 기록으로 나눔(돌격병은 다음 저장 전에 죽으면 기록이 사라짐). 구조물과 돌격병은 같은 기록에서 나눠 기술 비율이 같음"),
            "ne": f"Total = replay siege score {sc('SiegeDamage', p):,} (structure / minion / summon scores, the rest is other). "
                  "Skill split from the records caught (minions dying before the next save lose theirs); structures and minions share one split"}
        d["m"]["merc"] = {"rows": rowsn(split([("용병", sc("CreepDamage", p), [(a["merc"], an["merc"], aw["merc"])], wdelta("CreepDamage", p))])), "est": "scaled", "note": (
            f"합계 = 리플레이 기록 용병 피해 점수 {sc('CreepDamage', p):,}. 기술 비율은 잡힌 기록으로 나눔 "
            f"(이 영웅은 {min(100, round(sum(a['merc'].values()) / sc('CreepDamage', p) * 100)) if sc('CreepDamage', p) else 0}%분이 잡힘)"),
            "ne": f"Total = replay mercenary damage score {sc('CreepDamage', p):,}. Skill split from the records caught "
                  f"({min(100, round(sum(a['merc'].values()) / sc('CreepDamage', p) * 100)) if sc('CreepDamage', p) else 0}% caught for this hero)"}
        # healing vs self healing as the game scores them: a skill that ever heals an ally counts as healing (also
        # where it lands on the healer: Alexstrasza's Gift of Life); one that only heals its user is self healing
        # (lifesteal records name the enemy hit as the target). Totals = the score; the records give the shares.
        # A healing record holds the amount that went in (Healed = LifeChanged, overhealing left out): checked against
        # the score on 5 games, effect heals add up to 99.8-100.4% (Uther, Alexstrasza, Lucio). What is missing is
        # regeneration from buffs (no record at all: Chen's brew, Rehgar's totem, Abathur) and life steal off minions
        # (dies with the minion), so the records are shown as they are and the rest is "(기록 없음)", not scaled up.
        ally = {lab for lab, _, t, _, _, _ in heals[p] if t != p and t in players and players[t]["team"] == v["team"]}
        hl, sl, hln, sln = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
        hlw, slw = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
        def xml_side(lab, eff):
            if eff in RULES["_self"]:
                return "S"
            if name_of and name_of.types.get(eff) == "CEffectCreateHealer" and eff not in RULES["_none"]:
                return "H"
            return None
        # where the XML and "ever healed an ally" disagree, the 10 s scores decide: the side whose score had room for
        # it in the windows it came (a misnamed record: Alexstrasza's Abundance read as Life-Binder's self heal)
        side = {}
        wh_, ws_ = wdelta("Healing", p), wdelta("SelfHealing", p)
        conf = collections.defaultdict(collections.Counter)
        base_ = {"H": collections.Counter(), "S": collections.Counter()}
        for lab, eff, t, x, loop, cp in heals[p]:
            xs, hs = xml_side(lab, eff), ("H" if lab in ally else "S")
            if xs and xs != hs and wh_ and ws_:
                conf[eff][win(loop)] += x
            else:
                base_[xs or hs][win(loop)] += x
        for eff, w_ in conf.items():
            fitn = {}
            for S_, wt_ in (("H", wh_), ("S", ws_)):
                fitn[S_] = sum(min(x, max(0.0, (wt_[i] if i < len(wt_) else 0) - base_[S_][i])) for i, x in w_.items())
            side[eff] = max(fitn, key=lambda k: (fitn[k], k == xml_side(None, eff)))
            for i, x in w_.items():
                base_[side[eff]][i] += x
        for lab, eff, t, x, loop, cp in heals[p]:
            ids[lab].add(eff)
            if lab[1]:
                fire[p][lab[0]].append(loop)          # talent firings (heals too)
            # the XML says where a healer effect scores (score_rules.json): self-only spells -> self healing even on a
            # skill that also heals allies (Uther's Holy Light keeps a self heal of its own), any other healer ->
            # healing even when it lands on the caster. Life steal and other records: a skill that ever heals an ally
            # counts as healing (score audit 2026-12-10: the XML rule agrees with the 10 s scores where they differ)
            xs = side.get(eff) or xml_side(lab, eff)
            if xs == "H" or (xs is None and lab in ally):
                k = lab, (who(t, p) if t in players and players[t]["team"] == v["team"] else "자신", bk(loop))
                hl[k] += x
                hln[k] += 1
                hlw[k][win(loop)] += x
                g = adj[p]["healed"]
            else:
                k = lab, ("자신", bk(loop))
                sl[k] += x
                sln[k] += 1
                slw[k][win(loop)] += x
                g = adj[p]["self"]
            if cp:
                for i, y in enumerate(cp):
                    g[k][i] += y
        lust = collections.Counter()       # estimates kept apart: [보정 끔] shows the records only
        for tal, (btn, dur, share, cd) in LEECH_GIVERS.items():
            picked = next((t["loop"] for t in trk.get("talents", []) if t["player"] == p and t["talent"] == tal), None)
            if picked is None or quick or (p, tal) in lust_moved:
                continue
            try:
                loops = cast_loops(user_casts(meta["replay"], p), picked, cd)
            except Exception as e:
                print("leech casts:", e)
                loops = []
            est = collections.Counter()
            for r in recs:
                a_ = r["src"][1]
                if r["kind"] != 0 or a_ not in players or players[a_]["team"] != v["team"] or r["src"] == r["tgt"]:
                    continue
                if not any(c <= r["loop"] <= c + dur * 16 for c in loops):
                    continue
                if (t_ := r["tgt"][1]) in players and players[t_]["team"] == v["team"]:
                    continue
                if skill(r["effect"], a_, 0)[0][2] != "@AA":
                    continue
                est[a_, bk(r["loop"])] += share * _dealt(r["amt"])
            room = max(0, sc("Healing", p) - sum(hl.values()))
            f = min(1.0, room / sum(est.values())) if est else 0
            lab = (N["strings"].get(f"Button/Name/{btn}", btn) + " (추정)", True, btn)
            ul[lab]["lust"] += 1
            for (a_, b), x in est.items():
                if x * f > 0:
                    lust[lab, (who(a_, p), b)] += x * f     # no hit count: not records
        def norec_label(total, cntw, wt, ally, skip=()):
            """(label, False, None) of the no-record slice: "(기록 없음) 후보: a · b · c", likeliest first"""
            if quick:
                return None
            if wt and sum(wt) > 0:
                rec = collections.Counter()
                for ws in cntw.values():
                    for i, x in ws.items():
                        rec[i] += x
                un = {i: x * total / sum(wt) - rec[i] for i, x in enumerate(wt)}
            else:
                un = {None: total - sum(sum(ws.values()) for ws in cntw.values())}
            picked = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
            recb = {k[0][2] for k in cntw if k[0][2]}
            got = HC.rank(un, v["hero"], picked, recb, ally, None, 0, skip) or []      # (no globes / fountains: not scored)
            if not ally and v["hero"] in SELF_MAYBE:
                got = [("@" + b_, 0) for b_, t_ in SELF_MAYBE[v["hero"]] if not t_ or t_ in picked]
            elif not ally and sum(max(0, x) for x in un.values()) > 0.5:
                # regeneration / life steal buffs the XML scores as self healing: they never leave a heal record
                have = {x[1:] for x, _ in got if x.startswith("@")}
                for _, b_ in xml_sources(p, "norec_self"):
                    if b_ and b_ not in have and b_ not in recb and len(got) < 3:
                        got.append(("@" + b_, 0))
                        have.add(b_)
            if not got:
                return None
            ko = [x if not x.startswith("@") else N["strings"].get(f"Button/Name/{x[1:]}", x[1:]) for x, _ in got]
            en = [HC.EN.get(x) or (NE.get(f"Button/Name/{x[1:]}", x[1:]) if x.startswith("@") else x) for x, _ in got]
            lab = f"{NOREC} 후보: " + " · ".join(ko)
            cand_en[lab] = "(no record) likely: " + " · ".join(en)
            return lab, False, None

        # shields the XML scores as the caster's healing (Medivh's Force of Will, Rehgar's Earth Shield, Lucio's
        # Sound Barrier ...; also on himself): what his team soaked, per 10 s window up to the healing the records
        # leave unexplained (score audit 2026-12-10: Medivh 95%, Alexstrasza 79%, Probius 91% of it fits)
        ahc, ahn = collections.Counter(), collections.Counter()
        ahw = collections.defaultdict(collections.Counter)
        a_src = xml_sources(p, "ally_shield")
        tot_h, wt_h = sc("Healing", p), wdelta("Healing", p)
        if a_src and wt_h and sum(wt_h) > 0 and tot_h > 0:
            recw = collections.Counter()
            for ws in hlw.values():
                for i, x in ws.items():
                    recw[i] += x
            mates = [q for q in players if players[q]["team"] == v["team"]]
            sw = collections.Counter()
            for q in mates:
                for L, x in soaked.get(q, ()):
                    sw[win(L)] += x
            wt_ = [x * tot_h / sum(wt_h) for x in wt_h]
            fit = {i: min(1.0, max(0.0, wt_[i] - recw[i]) / x) if i < len(wt_) else 0 for i, x in sw.items()}
            alab = src_label(a_src, ("보호막", "Shields"))
            for q in mates:
                for L, x in soaked.get(q, ()):
                    y = x * fit.get(win(L), 0)
                    if y > 0:
                        k = alab, (who(q, p), bk(L))
                        ahc[k] += y
                        ahn[k] += 1
                        ahw[k][win(L)] += y
            if ahc:
                ul[alab]["ashield"] += 1
        # damage blocked by blinding the attacker: scored as the blinder's healing. Only as much as the score leaves
        # unexplained in that window; a hero who heals and shields nobody has nothing else in it, so there the
        # estimate may also be raised to it (up to half more)
        mine, top = [h for h in BLKS if h[0] == p], 1.0
        if mine and tot_h > 0:
            recw = collections.Counter()
            for ws in list(hlw.values()) + list(ahw.values()):
                for i, x in ws.items():
                    recw[i] += x
            sw = collections.Counter()
            for _, _, _, x, L in mine:
                sw[win(L)] += x
            top = 1.0 if hl or ahc or a_src else 1.5
            if wt_h and sum(wt_h) > 0:
                fit = {i: min(top, max(0.0, wt_h[i] * tot_h / sum(wt_h) - recw[i]) / x) if i < len(wt_h) else 0 for i, x in sw.items()}
            else:
                fit = dict.fromkeys(sw, min(top, max(0.0, tot_h - sum(hl.values()) - sum(ahc.values())) / sum(sw.values())))
            for _, be, q, x, L in mine:
                y = x * fit.get(win(L), 0)
                if y > 0:
                    bl = skill(be, p, 0)[0]
                    blab = ("실명으로 막은 피해: " + bl[0], bl[1], bl[2])
                    cand_en[blab[0]] = "Blocked by blinding: " + (NE.get(f"Button/Name/{bl[2]}") or term_en(bl[0]))
                    k = blab, (who(q, p), bk(L))
                    ahc[k] += y
                    ahn[k] += 1
                    ahw[k][win(L)] += y
                    ul[blab]["blind"] += 1
        hlw = collections.defaultdict(collections.Counter, {**hlw, **ahw})
        hl_rec, hln_rec = hl, hln                 # [보정 끔]: the records only
        hl, hln = hl + ahc, hln + ahn
        nl_h = norec_label(sc("Healing", p), hlw, wdelta("Healing", p), True, tuple(LEECH_GIVERS[k][0] for k in LEECH_GIVERS))
        if nl_h and mine and top > 1:     # heals and shields nobody: what is left is blinds too (attacks with no record)
            nl_h = (f"{NOREC} 후보: 실명으로 막은 피해", False, None)
            cand_en[nl_h[0]] = "(no record) likely: blocked by blinding"
        if nl_h and v["hero"] == "HeroChen" and any(t["player"] == p and t["talent"] == "ChenMasteryFortifyingBrewEnoughToShare" for t in trk.get("talents", [])):
            # Enough to Share's shields are the only healing Chen gives (17,980 with it, 0 in the 4 games without)
            nl_h = src_label([(None, "ChenFortifyingBrewEnoughToShareTalent")], ("보호막", "Shields"))
        nl_raw = nl_h
        if nl_h and v["hero"] == "HeroMedivh":    # Force of Will is his only healing that leaves no heal record (the XML
            nl_h = src_label([("MedivhForceOfWill", "MedivhForceOfWill")], ("보호막", "Shields"))     # scores what it blocks)
        # own shields (see soaked above): per 10 s window up to the self healing the records leave unexplained
        shc, shn = collections.Counter(), collections.Counter()
        shw = collections.defaultdict(collections.Counter)
        sh_btn = ()
        tot_s, wt_s = sc("SelfHealing", p), wdelta("SelfHealing", p)
        if soaked.get(p) and tot_s > 0:
            recw = collections.Counter()
            for ws in slw.values():
                for i, x in ws.items():
                    recw[i] += x
            sw = collections.Counter()
            for L, x in soaked[p]:
                sw[win(L)] += x
            picked_t = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
            rows_ = HC.table().get(v["hero"], [])
            by_t = {b_ for b_, tid, _, _ in rows_ if tid}
            sh_btn = tuple(dict.fromkeys(b_ for b_, tid, kd, _ in rows_ if "s" in kd and (tid in picked_t if tid else b_ not in by_t)))
            if wt_s and sum(wt_s) > 0:
                # window by window the two kinds part cleanly: a hero with shields of his own gains self healing
                # as large as the soak in the very window, one shielded only by allies gains none (6 games)
                wt_ = [x * tot_s / sum(wt_s) for x in wt_s]
                fit = {i: min(1.0, max(0.0, wt_[i] - recw[i]) / x) if i < len(wt_) else 0 for i, x in sw.items()}
            elif sh_btn:          # no 10 s scores (older results): only a hero known to shield himself
                room = max(0.0, tot_s - sum(sl.values()))
                fit = {i: min(1.0, room / sum(sw.values())) for i in sw}
            else:
                fit = {}
            nm_ = [N["strings"].get(f"Button/Name/{b_}", b_) for b_ in sh_btn[:3]]
            slab = (("자기 보호막: " + " · ".join(nm_)) if nm_ else "자기 보호막", False, sh_btn[0] if sh_btn else None)
            cand_en[slab[0]] = ("Own shields: " + " · ".join(NE.get(f"Button/Name/{b_}", b_) for b_ in sh_btn[:3])) if nm_ else "Own shields"
            for L, x in soaked[p]:
                y = x * fit.get(win(L), 0)
                if y > 0:
                    k = slab, ("자신", bk(L))
                    shc[k] += y
                    shn[k] += 1
                    shw[k][win(L)] += y
            if shc:
                ul[slab]["shield"] += 1
        slw_all = collections.defaultdict(collections.Counter, {**slw, **shw})
        if minion_heal.get(p) and wt_s and sum(wt_s) > 0:
            clone_ok = any(t["player"] == p and t["talent"] == "AbathurHeroicAbilityUltimateEvolution" for t in trk.get("talents", []))
            mh_ = [x for x in minion_heal[p] if x[1] == "leech" or clone_ok]
            rw_, mw_ = collections.Counter(), collections.Counter()
            for ws in slw_all.values():
                for i, x in ws.items():
                    rw_[i] += x
            for L, _, _, x in mh_:
                mw_[win(L)] += x
            for L, kd, w_, x in mh_:
                i = win(L)
                y = x * min(1.0, max(0.0, wt_s[i] * tot_s / sum(wt_s) - rw_[i]) / mw_[i]) if i < len(wt_s) else 0
                if y > 0:
                    b_ = "AbathurLocustStrain" if kd == "leech" else "AbathurUltimateEvolution"
                    lb_ = (("식충 흡혈: ", "복제체 보호막: ")[kd != "leech"] + N["strings"].get(f"Button/Name/{b_}", b_), kd != "leech", b_)
                    cand_en[lb_[0]] = ("Locust life steal: ", "Clone's shields: ")[kd != "leech"] + NE.get(f"Button/Name/{b_}", b_)
                    k = lb_, (w_, bk(L))
                    shc[k] += y
                    shn[k] += 1
                    slw_all[k][i] += y
                    ul[lb_][kd] += 1
        nl_s = norec_label(sc("SelfHealing", p), slw_all, wdelta("SelfHealing", p), False, sh_btn)
        ns_raw, sure = nl_s, SELF_SURE.get(v["hero"])
        pk_ = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
        if not quick and sure and (not sure[2] or sure[2] in pk_):
            k_, bs_ = sure[0], [b_ for b_, t_ in sure[1] if not t_ or t_ in pk_]
            nm_ = " · ".join(N["strings"].get(f"Button/Name/{b_}", b_) for b_ in bs_)
            en_ = " · ".join(NE.get(f"Button/Name/{b_}", b_) for b_ in bs_)
            pre = {"guard": ("막은 피해: ", "Blocked: "), "given": ("준 보호막: ", "Shields given: "), "regen": ("", "")}[k_]
            nl_s = (pre[0] + nm_, bool(dict(sure[1])[bs_[0]]), bs_[0])
            cand_en[nl_s[0]] = pre[1] + en_
            ul[nl_s][k_] += 1
            if k_ == "guard" and blocked.get(p):      # the hits it kept away are recorded: target = whose attack it was,
                tw_, rw_ = None, collections.Counter()      # per 10 s window up to what the score leaves unexplained there
                if wt_s and sum(wt_s) > 0:
                    tw_ = [x * tot_s / sum(wt_s) for x in wt_s]
                    for ws in slw_all.values():
                        for i, x in ws.items():
                            rw_[i] += x
                bw_ = collections.Counter()
                for L, _, x in blocked[p]:
                    bw_[win(L) if tw_ else None] += x
                room_ = ({i: max(0.0, tw_[i] - rw_[i]) if i < len(tw_) else 0 for i in bw_} if tw_
                         else {None: max(0.0, tot_s - sum(sl.values()) - sum(shc.values()))})
                gl = nl_s
                if len(bs_) > 1 and v["hero"] == "HeroChen":     # his own hits are Elusive Brawler's; the rest is what the
                    gl = (pre[0] + N["strings"].get(f"Button/Name/{bs_[0]}", bs_[0]), True, bs_[0])     # three spirits blocked
                    cand_en[gl[0]] = pre[1] + NE.get(f"Button/Name/{bs_[0]}", bs_[0])
                    ul[gl]["guard"] += 1
                for L, q, x in blocked[p]:
                    i = win(L) if tw_ else None
                    y = x * min(1.0, room_[i] / bw_[i])
                    if y > 0:
                        k = gl, (who(q, p), bk(L))
                        shc[k] += y
                        shn[k] += 1
                        if tw_:
                            slw_all[k][i] += y
        d["m"]["healed"] = {"rows": rowsn(exact(sc("Healing", p), hl + lust, hln, hlw, wdelta("Healing", p), nl_h), adj[p]["healed"]), "note": (
            f"합계 = 리플레이 기록 치유 점수 {sc('Healing', p):,}. 기술·대상별 값은 치유 기록 그대로(실제 들어간 양, 넘친 치유 제외). "
            f"게임 데이터가 거는 사람 치유로 정한 보호막이 막은 피해는 '보호막' 조각, 아군에게 준 흡혈은 '흡혈 부여' 조각, 적을 실명시켜 막은 평타는 '실명으로 막은 피해' 조각. "
            f"버프로 차는 지속 회복은 기록이 없어 '기록 없음' 조각"),
            "ne": f"Total = replay healing score {sc('Healing', p):,}. Skill / target values are the heal records as they are "
                  "(what went in, overhealing left out); damage absorbed by shields the game data scores as the caster's healing → "
                  "'Shields', life steal given to allies → 'Life steal granted'; regeneration from buffs leaves no record → the '(no record)' slice"}
        d["m"]["self"] = {"rows": rowsn(exact(sc("SelfHealing", p), sl + shc, sln + shn, slw_all, wdelta("SelfHealing", p), nl_s), adj[p]["self"]), "note": (
            f"합계 = 리플레이 기록 자신 치유 점수 {sc('SelfHealing', p):,}. 기술별 값은 기록 그대로. 게임은 자기 보호막이 막은 피해도 자신 치유로 쳐서 "
            f"'자기 보호막' 조각은 맞은 기록의 보호막 몫. 버프로 차는 지속 회복, 회피·보호로 막은 피해와 "
            f"돌격병을 때려 얻은 흡혈 일부는 기록이 없어 '기록 없음' 조각"),
            "ne": f"Total = replay self healing score {sc('SelfHealing', p):,}. Per-skill values are the records as they are; "
                  "the game counts damage absorbed by the hero's own shields as self healing ('Own shields': the shield part of the hits taken); "
                  "regeneration from buffs, damage kept away by evasion or protection and some life steal off minions leave no record → the '(no record)' slice"}
        d["m"]["taken"] = {"rows": rows(a["taken"], cnt=an["taken"]), "note": f"리플레이 기록 점수 {sc('DamageTaken', p):,}", "ne": f"Replay score {sc('DamageTaken', p):,}"}
        if quick:         # no records: the score total as one slice (by whom: enemy heroes / everything)
            d["m"]["hero"]["rows"] = rows(collections.Counter({((NOREC, False, None), ("적 영웅", None)): sc("HeroDamage", p)}))
            d["m"]["taken"]["rows"] = rows(collections.Counter({((NOREC, False, None), ("전체", None)): sc("DamageTaken", p)}))
        est, estn = cc_estimate(p)
        parts, done = [], 0
        pk_all = [(t["player"], t["talent"]) for t in trk.get("talents", [])]
        for key, lab in CC_KINDS:
            parts.append((lab, sc(key, p), est.get(lab, collections.Counter()), estn.get(lab, collections.Counter())))
            done += sc(key, p)
        rest_est = sum((est.get(k, collections.Counter()) for k in CC_REST), collections.Counter())
        rest_n = sum((estn.get(k, collections.Counter()) for k in CC_REST), collections.Counter())
        parts.append(("감속 등 기타", sc("TimeCCdEnemyHeroes", p) - done, rest_est, rest_n))
        cc, ccn = collections.Counter(), collections.Counter()
        for kind, total, samp, sampn in parts:
            got = sum(samp.values())
            if total <= 0:
                continue
            if not got and not quick and v["hero"] == "HeroRehgar" and kind == "감속 등 기타":
                # the totem's slow hits nothing, so no record. It is also why this score is so big: 1,200 - 13,600 s a
                # game against 50 - 2,000 for other slowing heroes (8 games)
                tl = N["strings"].get("Button/Name/RehgarEarthbindTotem", "속박의 토템")
                cand_en[tl + " (감속)"] = (NE.get("Button/Name/RehgarEarthbindTotem") or "Earthbind Totem") + " (slow)"
                cc[(tl + " (감속)", False, "RehgarEarthbindTotem"), ("적 영웅", None)] += total
                continue
            if not quick and v["hero"] == "HeroProbius" and kind == "감속 등 기타":
                # the Warp Rift slows whoever stands in it and hits nothing, so no record (2026-12-14: 3,852 s went to one
                # unnamed hit). Null Gate's hits don't say how its time compares with the rift's: both in one name then
                bs_ = ["ProbiusWarpRift"] + (["ProbiusNullGate"] if any(x == "ProbiusNullGateHeroic" for q, x in pk_all if q == p) else [])
                sure_ = len(bs_) == 1
                tl = ("" if sure_ else "후보: ") + " · ".join(N["strings"].get(f"Button/Name/{b_}", b_) for b_ in bs_) + " (감속)"
                cand_en[tl] = ("" if sure_ else "Likely: ") + " · ".join(NE.get(f"Button/Name/{b_}") or b_ for b_ in bs_) + " (slow)"
                cc[(tl, False, bs_[0]), ("적 영웅", None)] += total
                continue
            src_ = [y for k in (CC_REST if kind == "감속 등 기타" else (kind,)) for y in nohit.get(p, {}).get(k, ())] if not quick else []
            src_ = list(dict.fromkeys(src_))
            kinds_ = {k for k in CC_REST if not quick and nohit.get(p, {}).get(k)}        # only a knockback / blind: its own word
            kw_ = next(iter(kinds_)) if kind == "감속 등 기타" and len(kinds_) == 1 and "감속" not in kinds_ else kind
            CCLOG.append((v["hero"], kind, total, got, tuple(src_)))
            rest_ = total if not got else total - got if kind != "감속 등 기타" and total - got > max(1, 0.15 * total) else 0
            if src_ and rest_ > 0:
                sure_ = len(src_) == 1 and kind != "감속 등 기타"      # (the last one holds knockbacks and the like too)
                lb_ = (("" if sure_ else "후보: ") + " · ".join(N["strings"].get(f"Button/Name/{b_}", b_) for b_ in src_[:3]) + f" ({kw_})",
                       src_[0] in pk_, src_[0])
                cand_en[lb_[0]] = ("" if sure_ else "Likely: ") + " · ".join(NE.get(f"Button/Name/{b_}") or b_ for b_ in src_[:3]) + f" ({term_en(kw_)})"
                ids[lb_].update(src_[:3])
                got_, sum_, mates = [], 0, 0
                key_ = next((k for k, l in CC_KINDS if l == kind), None)
                if key_ and not got:
                    got_ = [(q, L, x) for q in players if players[q]["team"] != v["team"] and q in vit_
                            for L, x in survive.suffered(vit_[q], {"기절": "st", "이동 불가": "ro", "침묵": "si"}[kind])]
                    sum_, mates = sum(x for _, _, x in got_), sum(sc(key_, q) for q in players if players[q]["team"] == v["team"])
                if sum_ and total >= 0.95 * mates and abs(sum_ / total - 1) <= 0.3:     # his alone, and the enemies' own
                    for q, L, x in got_:                                              # states add up to it: who and when
                        cc[lb_, (who(q, p), bk(L))] += total * x / sum_
                        ccn[lb_, (who(q, p), bk(L))] += 1
                else:
                    cc[lb_, ("적 영웅", None)] += rest_
                total -= rest_
                if not got:
                    continue
            if not got:
                cc[((f"{NOREC} ({kind})" if quick else f"(기술 미확인) ({kind})"), False, None), ("적 영웅", None)] += total
                continue
            for (lab, w), x in samp.items():
                cc[lab, w] += total * x / got
                ccn[lab, w] += sampn.get((lab, w), 0)
        if not quick:
            # "보정 끔" (plain): only what the game states — the records as they are (not scaled to the score; the
            # score's rest as one "(기록 없음)" slice), CC as the score's per-kind totals
            def raw(srcs, total, nl=None):
                c, cn = collections.Counter(), collections.Counter()
                for cnt, cntn, w in srcs:
                    for (lab, (ww, b)), x in cnt.items():
                        c[lab, (w or ww, b)] += x
                        cn[lab, (w or ww, b)] += cntn.get((lab, (ww, b)), 0)
                left = total - sum(c.values())
                if left > 0.5:
                    c[nl or (NOREC, False, None), ("전체", None)] += left
                return rows(c, cnt=cn)
            aab = next((lab for lab, _ in a["hero"] if lab[0] == AA_BASE), None)       # basic attacks unsplit
            hr, hrn = collections.Counter(), collections.Counter()
            for (lab, w), x in a["hero"].items():
                k = (aab if lab[0] == AA_PLUS and aab else lab), w
                hr[k] += x
                hrn[k] += an["hero"].get((lab, w), 0)
            d["m"]["hero"]["raw"] = rows(hr, cnt=hrn)
            d["m"]["siege"]["raw"] = raw([(a["bs"], an["bs"], "돌격병·구조물"), (a["summ"], an["summ"], "소환수")], sc("SiegeDamage", p))
            d["m"]["merc"]["raw"] = raw([(a["merc"], an["merc"], "용병")], sc("CreepDamage", p))
            d["m"]["healed"]["raw"] = raw([(hl_rec, hln_rec, None)], sc("Healing", p), nl_raw)
            d["m"]["self"]["raw"] = raw([(sl, sln, None)], sc("SelfHealing", p), ns_raw)
            d["m"]["cc"] = {"raw": rows(collections.Counter({((f"(점수 합계) ({kind})", False, None), ("적 영웅", None)): total
                                                             for kind, total, _, _ in parts if total > 0}), 2)}
        if XPS.get("xp") is not None:      # experience by source (minion_stats: the user's rules, 2026-12-11)
            xr, xn = collections.Counter(), collections.Counter()
            for xlp, xkey, xv in XPS["xp"].get(p, ()):
                xl = ((MS_.LAB[xkey][0], False, None), (XP_WHO[xkey], bk(xlp)))
                xr[xl] += xv
                xn[xl] += 1
            if xr:
                mt = XPS["tab"].get(p) or [0] * 8
                got = sum(xv for (xl, _), xv in xr.items() if xl[0] != MS_.LAB["time"][0])
                kn = (f"돌격병: 처치 {mt[0]} · 처치 관여 {mt[1]} (단독 {mt[2]} · 함께 {mt[3]}, 나눈 몫 {mt[4]:.1f}) · 구슬 {mt[7]} · "
                      f"용병·중립: 처치 {mt[5]} · 처치 관여 {mt[6]}. ")
                ke = (f"Minions: last hits {mt[0]} · took part {mt[1]} (solo {mt[2]} · shared {mt[3]}, share {mt[4]:.1f}) · globes {mt[7]} · "
                      f"Mercs / neutral: last hits {mt[5]} · took part {mt[6]}. ")
                # estimates on: the slices scaled so they add up to the game's XP contribution score (the board's number), no
                # over time (not in the score); off: the rules' own split with over time (2026-12-11)
                xsc = sc('ExperienceContribution', p)
                xf = xsc / got if got > 0 and xsc > 0 else 1
                tl = MS_.LAB["time"][0]
                xs = collections.Counter({xl: xv * xf for xl, xv in xr.items() if xl[0][0] != tl})   # on: no over time slice
                tsum = sum(xv for xl, xv in xr.items() if xl[0][0] == tl)
                d["m"]["xp"] = {"rows": rows(xs, cnt=xn), "raw": rows(xr, cnt=xn), "mk": [round(x, 1) for x in mt], "chk": [sc('ExperienceContribution', p), round(got)], "note": kn + (
                    f"게임의 경험치 기여 점수 {sc('ExperienceContribution', p):,} · 이 규칙 합계(시간 경과 빼고) {round(got):,}. "
                    "돌격병 처치 = 처치한 영웅, 경험치 구슬 = 주운 영웅, 용병 캠프 = 점령 때 캠프 8칸 안 영웅, 전장 목표·구조물 = 12.75칸 안 영웅, "
                    "영웅 처치 = 처치 관여 영웅 (여럿이면 명수로 나눔). 양은 리플레이의 1분마다 팀 출처별 경험치를 그 분의 일에 고르게 나눔. "
                    "시간 경과는 팀 전체 공통(5명이 1/5씩)이라 게임의 기여 점수에는 안 들어감. "
                    f"[보정 켬] 시간 경과를 빼고 조각들을 기여 점수에 맞게 늘이거나 줄임(×{xf:.3f}) → 도넛 합계 = 기여 점수 {xsc:,} (왼쪽 표와 같음). "
                    f"[보정 끔] 규칙 그대로 + 시간 경과 {round(tsum):,} (팀 공통으로 받은 경험치까지 다 보임)"),
                    "ne": ke + f"Game XP contribution score {sc('ExperienceContribution', p):,} · these rules' total (without over time) {round(got):,}. "
                          "Minion last hits = the last hitter, XP globes = who picked it up, merc camps = heroes within 8 of the camp when taken, "
                          "objectives / structures = heroes within 12.75, hero kills = the kill's credited heroes (shared evenly). Amounts: the replay's "
                          "per-minute team XP by source spread evenly over that minute's events. Over time is the whole team's (1/5 each), not in the game's score. "
                          f"[Estimates on] over time left out, the slices scaled to the contribution score (×{xf:.3f}) → donut total = score {xsc:,} (as on the board). "
                          f"[Estimates off] the rules as they are + over time {round(tsum):,} (the whole team's XP too)"}
        d["m"]["cc"] = {**d["m"].get("cc", {}), "rows": rows(cc, 2, ccn), "unit": "초", "est": "cc", "note": (
            f"추정치. 강한 제어 + 약한 제어 = 리플레이 기록 군중 제어 점수 {sc('TimeCCdEnemyHeroes', p):,}초(기절·이동 불가·침묵 점수, 나머지는 감속 등). "
            "적 영웅 적중 기록 × XML 의 군중 제어 지속시간으로 기술·대상 비율을 나눔 — 정화·군중 제어 감소·특성 지속시간 변화는 반영 안 됨"),
            "ne": f"Estimate. Hard + soft CC = replay CC score {sc('TimeCCdEnemyHeroes', p):,} s (stun / root / silence scores, the rest is slows etc.). "
                  "Skill / target split = enemy-hero hits × the CC duration in the XML — cleanse, CC reduction and talent duration changes not included"}
        # The game's slow score runs far over the time the enemies were slowed (2026-12-14, 8 games with the enemies' own
        # states: Probius 1,681 s when all five were slowed 453 s by the whole team; Whitemane 1,630 / 476, Jaina 1,563 /
        # 798): an area that slows again and again adds up each time. The page marks it: [score, seconds they were slowed]
        slow_ = sc("TimeCCdEnemyHeroes", p) - done
        real_ = [vit_[q]["sl"][-1] for q in players if players[q]["team"] != v["team"] and q in vit_ and vit_[q].get("sl")]
        real_ = round(sum(real_)) if len(real_) >= 5 else None
        if slow_ > 60 and (slow_ > real_ if real_ is not None else v["hero"] in ("HeroProbius", "HeroRehgar")):
            d["m"]["cc"]["over"] = [round(slow_), real_]
            d["m"]["cc"]["note"] = (f"⚠ 감속 점수 {round(slow_):,}초는 실제로 느려져 있던 시간이 아님 — 게임은 장판처럼 계속 거는 감속을 다시 걸릴 때마다 더함. "
                + (f"적 5명이 실제로 감속 상태였던 시간은 우리 팀 것을 다 합쳐 {real_:,}초. " if real_ is not None else "") + d["m"]["cc"]["note"])
            d["m"]["cc"]["ne"] = (f"⚠ The slow score of {round(slow_):,} s is not the time enemies were slowed: the game adds an area's slow again each time it is applied. "
                + (f"The five enemies were really slowed for {real_:,} s, by the whole team together. " if real_ is not None else "") + d["m"]["cc"]["ne"])
        if not quick:        # hero damage that led to a kill (2026-12-14)
            kt, ht = sum(kdmg[p].values()), sum(a["hero"].values())
            d["m"]["kdmg"] = {"rows": rows(kdmg[p], cnt=kdmgn[p]), "note": (
                f"적 영웅이 죽기 전 {KILLWIN // 16}초 안에 내가 준 피해 — 내 영웅 피해의 {100 * kt / ht if ht else 0:.0f}%. "
                "누가 마무리했는지와 상관없이 기록 그대로 셈"),
                "ne": f"Damage dealt to enemy heroes in the {KILLWIN // 16} s before they died: {100 * kt / ht if ht else 0:.0f}% of this hero's "
                      "hero damage. Straight from the records, whoever landed the last hit"}
        hct, hcn = collections.Counter(), collections.Counter()      # healing prevented (heal_cut, 2026-12-13)
        for _, btn, istal, _, tq, _, x, lp in (h for h in HCUTS if h[0] == p):
            k = (N["strings"].get(f"Button/Name/{btn}", btn), istal, btn), (who(tq, p), bk(lp))
            hct[k] += x
            hcn[k] += 1
        if sum(hct.values()) >= 1:
            d["m"]["hcut"] = {"rows": rows(hct, cnt=hcn), "est": "hcut", "note": (
                f"추정치. 내가 건 치유 감소 때문에 적 영웅이 못 받은 치유 (치유 {sum(hcn.values()):,}번). 게임은 이 값을 저장하지 않아서, "
                "감소가 걸린 동안 받은 치유와 감소율로 거꾸로 셈"),
                "ne": f"Estimate. Healing enemy heroes did not get because of this hero's healing reduction ({sum(hcn.values()):,} heals). The game does not "
                      "save it: worked back from the heals received while the reduction was on and its share"}
        tp = trk["players"].get(p, {})
        d["player"] = tp.get("name", "")
        d["sc"] = [sc(k, p) for k in BOARD]
        xw = wdelta("ExperienceContribution", p)
        if xw:          # XP contribution per time slot (10 s scores): the board can show it for a range
            xs = collections.Counter()
            for i, x in enumerate(xw):
                if x > 0:
                    xs[wslot(i)] += x
            d["xpw"] = sorted([b, round(x)] for b, x in xs.items())
        # what the stats can count for this hero: every ability and talent, certain / estimated / unknown
        seen = {lab[2] for m_ in agg[p].values() for lab, _ in m_} | {lab[2] for lab, *_ in heals[p]}
        picked_ids = {t["talent"] for t in trk.get("talents", []) if t["player"] == p}
        d["cov"] = [[k, N["strings"].get(f"Button/Name/{b}") or b, NE.get(f"Button/Name/{b}") or b,
                     pic("abilitytalents/" + ic) if ic else None, w, st, why, int(k == "t" and x in picked_ids), int(b in seen)]
                    for k, b, x, ic, w, st, why in coverage(v["hero"])]
        # talent firings: its records closer than 1.5 s together are one firing (ticks, several targets, a bounce);
        # the first loop of each (2026-12-11, the Talents tab's "발동" count)
        tf = {}
        for tn, lps in fire.get(p, {}).items():
            lps = sorted(lps)
            st = [lps[0]] + [b for a, b in zip(lps, lps[1:]) if b - a > 24]
            tf[(RAW_SK.get(tn) or [tn])[0]] = st        # keyed like the skill list's name (D.sk[k].n)
        if tf:
            d["tf"] = tf
        d["talents"] = []
        for t in sorted((t for t in trk.get("talents", []) if t["player"] == p), key=lambda t: t["loop"]):
            info = tal_by_id.get(t["talent"]) or {}
            bid = info.get("buttonId") or t["talent"]
            d["talents"].append({"lv": info.get("lv"), "loop": t["loop"], "id": t["talent"],
                                 "name": N["strings"].get(f"Button/Name/{bid}") or t["talent"],
                                 "ne": NE.get(f"Button/Name/{bid}") or t["talent"],
                                 "icon": pic("abilitytalents/" + info["icon"]) if info.get("icon") else None})
        # quest stacks estimated from the hits (quest_table.rules): "+n per hit of this damage effect", from the pick on
        if QT and not quick:
            qs = []
            bq = quest_table.BASE_QUESTS.get(v["hero"][4:])
            if bq and v["hero"] == "HeroZuljin" and any(t["talent"] == "ZuljinRecklessness" for t in trk.get("talents", []) if t["player"] == p):
                # Recklessness: basic attacks count twice while below half life (read once a second)
                import quest_extra
                qs.append(quest_extra.row(bq[0], [None, bq[4], bq[5]], recs, name_of, players, p, 0,
                                          [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU, [bq[1], bq[2], pic(bq[3])]))
            elif bq and name_of and QR:       # the hero's own quest (no talent): [.., {}, [name ko, en, icon]]
                ch = quest_table.count(bq[6], recs, name_of, players, p, 0, bq[5], dmgkey,
                                       [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU)
                qs.append([bq[0], bq[4], bq[5], ch, 1 + int(bq[6].get("drop", 0)), {}, [bq[1], bq[2], pic(bq[3])]])
            elif name_of and QDTH:
                import quest_extra
                try:
                    bx = quest_extra.base(v["hero"][4:], recs, name_of, players, p,
                                          [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU, pic)
                except Exception as e:
                    print("quest", v["hero"], repr(e)); bx = None
                if bx:
                    qs.append(bx)
            for t in d["talents"]:
                if t["id"] in quest_table.GLOBE_QUESTS and t["id"] in QT and QG:     # QG empty = replay unreadable
                    # +1 a regeneration globe picked up, from the replay's own records: exact (flag 0, "g")
                    info = QT[t["id"]]
                    ch, done = quest_table.globe_quest(QG.get(p, []), t["loop"], info[1], info[2],
                        quest_table.phylactery_uses([x["loop"] for x in trk.get("deaths", []) if x["player"] == p],
                                                    [x["loop"] for x in trk.get("revives", []) if x["player"] == p])
                        if t["id"] == "KelThuzadPhylactery" else ())
                    tg = min(x for x in (info[1], info[2]) if x) if (info[1] or info[2]) else None
                    if t["id"] == "StitchesHungryforMore":      # the speed comes every 20: no goal
                        tg = done = None
                    qs.append([t["id"], tg, info[2], ch, 0, {"g": 1, **({"x": done} if done else {})}])
                    continue
                if t["id"] in quest_table.TAKEDOWN_QUESTS and t["id"] in QT and QDTH:
                    info = QT[t["id"]]      # from the replay's own takedowns: exact (flag 0, "g": 2)
                    ch = quest_table.count(quest_table.TAKEDOWN_QUESTS[t["id"]], [], None, players, p, t["loop"], info[2], None,
                                           [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU)
                    done = next((lp for lp, n in ch if info[2] and n >= info[2]), None)
                    qs.append([t["id"], info[2], info[2], ch, 0, {"g": 2, **({"x": done} if done else {})}])
                    continue
                rr = QR.get(t["id"])
                if t["id"] in QT and name_of:
                    import quest_extra
                    if t["id"] in quest_extra.FN:
                        try:
                            qs.append(quest_extra.row(t["id"], QT[t["id"]], recs, name_of, players, p, t["loop"],
                                                      [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU))
                        except Exception as e:
                            print("quest", t["id"], repr(e))
                            qs.append([t["id"], QT[t["id"]][1], QT[t["id"]][2], None, 3])
                        continue
                if not rr:
                    if t["id"] in QT:      # a quest we can't count: listed with "?" (3 = not tracked, 2026-12-11)
                        info = QT[t["id"]]
                        qs.append([t["id"], info[1], info[2], None, 3])
                    continue
                want, n, ch = set(rr["d"]), 0, []
                info = QT.get(t["id"]) or [None, None, None]
                if "k" in rr:           # learned from playbacks that read the true count (quest_rules.json)
                    if name_of:
                        ch = quest_table.count(rr, recs, name_of, players, p, t["loop"], info[2], dmgkey,
                                               [x["loop"] for x in trk.get("deaths", []) if x["player"] == p], QDTH, HU)
                        qs.append([t["id"], info[1], info[2], ch, 1 + int(rr.get("drop", 0))])
                    continue
                for r in qhits.get(p, ()):
                    if r["loop"] < t["loop"] or skill(r["effect"], p, 0)[1] not in want:
                        continue
                    if rr["hero"] and not (r["tgt"] in HU and r["tgt"][1] in players and players[r["tgt"][1]]["team"] != v["team"]):
                        continue
                    n += rr["v"]
                    if info[2]:
                        n = min(n, info[2])
                    if not ch or ch[-1][1] != int(n):
                        ch.append([int(r["loop"]), int(n)])
                qs.append([t["id"], info[1], info[2], ch, 1 + int(rr.get("drop", 0))])   # 1 = estimated, 2 = + can go down
            if qs:
                for q in qs:      # an exact completion from the replay (quest_table.exact_done): [.., {"x": loop}]
                    if (p, q[0]) in QX and len(q) < 6:
                        q.append({"x": QX[p, q[0]]})
                d["quest"] = qs
        # events for the board under a time / level range (game clock seconds): final blows, takedowns, deaths and
        # the time spent dead (death -> revive, or the end of the game)
        gc = lambda loop: round(max(0, (loop - gates) / 16), 2)
        dl = sorted(x["loop"] for x in trk.get("deaths", []) if x["player"] == p)
        rv = sorted(x["loop"] for x in trk.get("revives", []) if x["player"] == p)
        dead = []
        for x in dl:
            back = next((y for y in rv if y > x), None)
            dead.append([gc(x), gc(back) if back else None])
        for x in dead:      # dead at the end: the rest of the score's time spent dead (the full respawn timer)
            if x[1] is None:
                x[1] = round(x[0] + max(0, sc("TimeSpentDead", p) - sum(b - a for a, b in dead if b is not None)), 2)
        d["ev"] = {"kill": [gc(x["loop"]) for x in trk.get("deaths", []) if x.get("killer_player") == p],
                   "take": [gc(x["loop"]) for x in trk.get("player_deaths", []) if p in x.get("killers", [])],
                   "death": [gc(x) for x in dl], "dead": dead}
        # fights he nearly died in and lived (survive.py): what hit him, who healed him — the page's "Deaths" tab
        if LIFE:
            d["cl"], d["saves"] = LIFE.get(p, []), []
        for a_, b_, x_, life_, _, over_, died_, low_, at_, *npc_ in LIFE.get(p, []):
            if died_:
                continue
            hit, hitn, foes, healed, sh_ = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter(), 0
            npcs = collections.Counter()
            for r in recs:
                if r["tgt"][1] != p or r["tgt"] not in HU or not a_ <= r["loop"] <= b_ + survive.AFTER:
                    continue
                q = r["src"][1]
                if r["kind"] == 2 and r["amt"].get(44, 0) > 0:
                    healed[wh(who(q, p))] += r["amt"][44]
                elif r["kind"] == 0 and r["loop"] <= b_ and q != p and r["amt"].get(96, 0) > 0 and (v_ := _dealt(r["amt"])) > 0:
                    lab, _ = skill(r["effect"], q, 0)
                    hit[lab, who(q, p)] += v_
                    hitn[lab, who(q, p)] += 1
                    sh_ += r["amt"].get(92, 0)
                    if q in players:
                        foes[q] += v_
                    else:
                        npcs[who(q, p)] += v_
            fo_ = [players[q]["hero"] for q, _ in foes.most_common() if players[q]["hero"]]
            no_ = [w_ for w_, _ in npcs.most_common()] if npc_ else []      # structures, minions, mercenaries took it down
            d["saves"].append({**({"npc": 1} if npc_ else {}), "loop": at_, "from": a_, "to": b_, "low": low_, "over": over_, "dmg": x_, "life": life_, "shield": round(sh_),
                               "heal": [[w_, round(y_)] for w_, y_ in healed.most_common()],
                               "killers": no_ + [MV.hero_name(N, h_) for h_ in fo_],
                               "ke": [term_en(w_) for w_ in no_] + [MV.hero_name({"strings": NE}, h_) for h_ in fo_],
                               "rows": rows(hit, cnt=hitn), "note": "그 교전 동안(첫 피격부터 마지막 피격까지, 5초 넘게 끊기면 다른 교전) 받은 피해",
                               "ne": "Damage taken in that fight (first hit to last hit; over 5 s without a hit starts another)"})
        d["deaths"] = []
        for dd in sorted((x for x in trk.get("player_deaths", []) if x["player"] == p), key=lambda x: x["loop"]):
            hit, hitn = collections.Counter(), collections.Counter()
            for r in recs:
                if (r["kind"] == 0 and r["tgt"][1] == p and r["tgt"] in HU and dd["loop"] - RECAP <= r["loop"] <= dd["loop"] + 2
                        and r["amt"].get(96, 0) > 0 and r["src"][1] != p and (v := _dealt(r["amt"])) >= 0):
                    lab, _ = skill(r["effect"], r["src"][1], 0)
                    hit[lab, who(r["src"][1], p)] += v
                    hitn[lab, who(r["src"][1], p)] += 1
            d["deaths"].append({"loop": dd["loop"], "killers": [players[k]["hero"] and MV.hero_name(N, players[k]["hero"])
                                                                 for k in dd.get("killers", []) if k in players],
                                "ke": [players[k]["hero"] and MV.hero_name({"strings": NE}, players[k]["hero"]) for k in dd.get("killers", []) if k in players],
                                "rows": rows(hit, cnt=hitn), "note": f"죽기 전 {RECAP // 16}초 동안 받은 피해 (게임의 죽은 원인과 같은 기록)",
                                "ne": f"Damage taken in the {RECAP // 16} s before dying (the same record as the game's death recap)"})
        heroes.append(d)
    if any("hcut" in h["m"] for h in heroes):       # one hero has it: the others get an empty one (the page compares heroes)
        for h in heroes:
            h["m"].setdefault("hcut", {"rows": [], "est": "hcut", "note": "치유 감소 기록 없음", "ne": "No healing reduction recorded"})
    teams = []
    for t in (0, 1):
        mine = [p for p in players if players[p]["team"] == t]
        teams.append({"level": max(trk["team_level"].get(t, {1: 0})), "kills": sum(sc("Deaths", p) for p in players if players[p]["team"] != t),
                      "win": any(trk["players"].get(p, {}).get("result") == 1 for p in mine)})
    for t, x in enumerate(teams):     # game clock second each level was reached (level ranges -> time ranges)
        x["at"] = {int(lv): max(0, (loop - gates) / 16) for lv, loop in trk["team_level"].get(t, {}).items()}
    if quick:             # nothing is split by skill: no estimate badges, no "uncertain" notes
        for h in heroes:
            for m in h["m"].values():
                m.pop("est", None)
                m["note"] = "간이 통계: 리플레이 기록 점수 합계 — 기술·대상별로 나누려면 재생해서 자세한 통계를 만드세요"
                m["ne"] = "Quick stats: the replay's score total — play the replay through for the split by skill and target"
    events = map_events(trk, gates)
    end = max([0] + [r[3] for h in heroes for m in h["m"].values() for r in m["rows"]])
    end_s = max((end + 1) * SLOT, (meta.get("total_loops", 0) - gates) / 16)
    try:      # the game-data pack used (its build and "made"): the viewer compares it with the newest (2026-12-11)
        gd = [build_no, GD.pack(build_no).get("made")] if GD.mode() == "pack" else [build_no, None]
    except Exception:
        gd = [build_no, None]
    return {"gd": gd, "replay": pathlib.Path(meta.get("replay", "")).stem, "ver": game_version(meta.get("replay")), "gates": gates, "slot": SLOT, "end": end_s, "quick": quick, **({"mn": XPS["mn"]} if XPS.get("mn") else {}),
            "heroes": heroes, "teams": teams, "events": events, "sk": SK, "who": WHO, "whoE": [hero_en.get(n) or term_en(n) for n in WHO],
            "whoIcon": who_icon, "why": {k: {"t": t, "why": w, "how": h} for k, (t, w, h) in WHY.items()},
            "whyE": {k: {"t": t, "why": w, "how": h} for k, (t, w, h) in WHY_EN.items()}, "icons": sorted(pics)}


# timeline events besides kills (those come from each hero's deaths): [game clock s, kind, team (0 / 1, -1 = neutral),
# ko, en, end s of a run or None, {g: picture, a: [ko, en] what happened, z: [ko, en] how it ended, n: count, w: [ko, en]
# where}]; kind s = structure destroyed (team = the one that destroyed it), c = mercenary camp taken, o = map objective
STRUCT_EV = (("TownTownHallL2", "요새", "Fort", "fort"), ("TownTownHallL3", "성채", "Keep", "keep"),
             ("TownCannonTower", "포탑", "Tower", "tower"), ("TownMoonwell", "샘", "Fountain", "town"),
             ("KingsCore", "핵", "Core", "keep"))
CAMP_KO = {"Siege Camp": "공성 캠프", "Bruiser Camp": "투사 캠프", "Boss Camp": "우두머리", "Doubloons Camp": "금화 캠프",
           "Support Camp": "지원 캠프"}
# short name (the label on a run's bar), then what happened and how a run ended: ko, en
OBJ_EV = {"TributeCollected": ("공물", "Tribute", "공물 획득", "took a tribute"),
       "RavenCurseActivated": ("저주", "Curse", "공물 3개 · 까마귀 군주의 저주 (적 포탑·성채 공격 못 함)", "3 tributes: Raven Lord's curse (enemy towers can't shoot)"),
       "Immortal Defeated": ("불멸자", "Immortal", "불멸자 싸움 승리 · 불멸자 진격", "won the Immortal fight: Immortal pushes", "불멸자 쓰러짐", "Immortal fell"),
       "Boss Duel Started": ("불멸자 싸움", "Immortals", "불멸자 싸움 시작", "Immortals fight"),
       "Altar Captured": ("제단", "Altar", "제단 점령 · 적 핵 포격", "altar taken: enemy core shot"),
       "Town Captured": ("마을", "Town", "마을 점령 (그 마을 포탑이 우리 편)", "town taken (its towers fight for us)"),
       "Six Town Event Start": ("여섯 마을", "Six towns", "마을 여섯 장악 · 적 핵 계속 포격", "holds all six towns: enemy core bombarded",
                                "장악 풀림", "hold broken"),
       "DragonKnightActivated": ("용기사", "Dragon Knight", "용기사 획득", "took the Dragon Knight", "용기사 쓰러짐", "the knight fell"),
       "SkyTempleActivated": ("사원", "Temple", "사원 깨어남", "temples awaken"),
       "SkyTempleShotsFired": ("사원 포격", "Temple shots", "사원 점령 · 적 구조물 포격", "temple held: shooting enemy buildings",
                               "포격 끝", "shots ended"),
       "SoulEatersSpawned": ("거미", "Webweavers", "보석 바침 · 거미 출격", "gems turned in: Webweavers sent", "거미 모두 쓰러짐",
                             "all Webweavers fell"),
       "Infernal Shrine Captured": ("응징자", "Punisher", "신단 승리 · 응징자 소환", "won the shrine: Punisher summoned",
                                    "응징자 쓰러짐", "the Punisher fell"),
       "GhostShipCaptured": ("유령선", "Ghost Ship", "금화 바침 · 유령선 포격", "doubloons paid: Ghost Ship fires"),
       "WarheadJunctionNukesSpawned": ("핵탄두", "Warheads", "핵탄두 등장", "warheads appear"),
       "WarheadJunctionNukeCollected": ("핵탄두", "Warhead", "핵탄두 주움", "picked up a warhead"),
       "WarheadJunctionNukeFired": ("핵", "Nuke", "핵 발사", "nuke launched"),
       "WarheadJunctionNukeDropped": ("핵탄두", "Warhead", "핵탄두 떨굼 (든 영웅이 죽음)", "warhead dropped (its carrier died)"),
       "VolskayaCapturePointSpawned": ("점령 지점", "Control point", "점령 지점 등장", "control point appears"),
       "VolskayaCapturePointComplete": ("트리글라브 수호자", "Protector", "점령 · 트리글라브 수호자 획득", "point taken: Triglav Protector",
                                        "트리글라브 수호자 파괴", "the robot was destroyed"),
       "BraxisHoldoutMapEventComplete": ("저그", "Zerg", "신호기 우세 · 저그 공세 출격", "beacons won: Zerg wave sent"),
       "HauntedMinesGolemsSpawned": ("무덤 골렘", "Golem", "해골 모음 · 무덤 골렘 소환", "skulls gathered: golem summoned"),
       "GardenTerror": ("정원 공포", "Garden Terror", "씨앗 모음 · 정원 공포 소환", "seeds gathered: Garden Terror summoned",
                        "공포 쓰러짐", "the Terror fell"),
       "AllianceCavalry": ("기병대", "Cavalry", "포로 구출 · 기병대 출격", "prisoners freed: cavalry charges", "기병대 전멸", "cavalry gone"),
       "Payload_Neutral": ("화물", "Payload", "화물 운송", "escorting the payload", "운송 끝", "payload done")}
OBJ_EV["AltarCaptured"], OBJ_EV["TownCaptured"], OBJ_EV["HordeCavalry"] = OBJ_EV["Altar Captured"], OBJ_EV["Town Captured"], OBJ_EV["AllianceCavalry"]
# events that start a run ended by an objective unit's death (the knight, the robot, the immortal, the punisher, the
# spiders: all of them), first or last of the group
END_UNIT = {"DragonKnightActivated": (("VehicleDragon",), min), "VolskayaCapturePointComplete": (("VolskayaVehicle",), min),
            "Immortal Defeated": (("BossDuelLanerHeaven", "BossDuelLanerHell"), min),
            "Infernal Shrine Captured": (("MercPunisherLaner",), min), "SoulEatersSpawned": (("SoulEater",), max)}
UNIT_RUN = {"GardenTerror", "AllianceCavalry", "HordeCavalry", "Payload_Neutral"}    # no stat event: the unit is the run
NO_RUN = {"WarheadJunctionNukeCollected", "WarheadJunctionNukeFired", "WarheadJunctionNukeDropped", "Town Captured",
          "TownCaptured", "TributeCollected", "RavenCurseActivated", "Altar Captured", "AltarCaptured"}
EV_COUNT = {"SkyTempleShotsFired": ("발", " shots"), "SkyTempleActivated": ("곳", " temples")}   # what a run's count counts
OBJ_SKIP = {"SkyTempleCaptured", "Punisher Killed", "GolemLanes", "Six Town Event End"}   # said by a run already / nothing
LANES = {1: (("", ""),), 2: (("아래", "bottom"), ("위", "top")), 3: (("아래", "bottom"), ("가운데", "middle"), ("위", "top"))}


def struct_place(trk):
    """where a destroyed building stood: building -> (side 11 / 12, lane ko, lane en, its town's tier) or None. The
    halls of one side of the map (left of the middle = blue) and tier, low to high, are the lanes (bottom .. top);
    every building belongs to the nearest hall on its side. By place, not owner: on Towers of Doom towns change hands"""
    sts = trk.get("structs", [])
    xs = [s["x"] for s in sts if s["unit"].startswith("KingsCore")] or [s["x"] for s in sts]
    mid = sum(xs) / len(xs) if xs else 0
    side = lambda x: 11 if x < mid else 12
    halls = {}
    for s in sts:
        if s["unit"].startswith("TownTownHall"):
            halls.setdefault((side(s["x"]), s["unit"][12:14]), set()).add((s["x"], s["y"]))
    lane = {}
    for (own, tier), pts in halls.items():
        pts = sorted(pts, key=lambda p: p[1])
        names = LANES.get(len(pts)) or [(f"{i + 1}번", f"#{i + 1}") for i in range(len(pts))]
        for p, nm in zip(pts, names):
            lane[(own, p)] = (own, *nm, tier)

    def place(x):
        if x.get("x") is None:
            return None
        if x["unit"].startswith("KingsCore"):
            return side(x["x"]), "", "", "L3"
        mine = [(p, v) for (o, p), v in lane.items() if o == side(x["x"])]
        if not mine:
            return side(x["x"]), "", "", "L3"
        return min(mine, key=lambda pv: (pv[0][0] - x["x"]) ** 2 + (pv[0][1] - x["y"]) ** 2)[1]
    return place


def map_events(trk, gates):
    """see above"""
    gc = lambda loop: round(max(0, (loop - gates) / 16), 1)
    out, place = [], struct_place(trk)
    for x in trk.get("struct_died", []):
        k = next((k for k in STRUCT_EV if x["unit"].startswith(k[0])), None)
        if not k or x["owner"] not in (11, 12):
            continue
        pl = place(x)
        tko, ten = (("요새", "fort") if pl and pl[3] == "L2" else ("성채", "keep") if pl else ("", ""))
        ko, en, g = k[1], k[2], k[3]
        if g == "town":                                     # a fountain: the town's picture
            g = "fort" if pl and pl[3] == "L2" else "keep"
        if k[0] in ("TownCannonTower", "TownMoonwell") and tko:
            ko, en = f"{tko} {ko}", f"{ten} {en.lower()}"
        sk, se = (("파랑", "blue") if (pl[0] if pl else x["owner"]) == 11 else ("빨강", "red"))
        w = [f"{sk} 진영" + (f" {pl[1]} 길" if pl and pl[1] else ""), f"{se} side" + (f", {pl[2]} lane" if pl and pl[2] else "")]
        out.append([gc(x["loop"]), "s", 12 - x["owner"], ko, en, None, {"g": g, "w": w}])   # owner 11 = blue: red did it
    for x in trk.get("camps", []):
        if x["team"] in (0, 1):
            c = x.get("camp") or "Camp"
            out.append([gc(x["loop"]), "c", x["team"], CAMP_KO.get(c, c), c])
    units = sorted(trk.get("obj_units", []), key=lambda u: u["born"])
    en_of = lambda ev: re.sub(r"([a-z])([A-Z])", lambda m: m[1] + " " + m[2], ev).replace("_", " ")

    def ev(t, team, key, end=None):
        o = OBJ_EV.get(key)
        if not o:
            return [t, "o", team, en_of(key), en_of(key), end]
        d = {"a": [o[2], o[3]]}
        if end is not None and len(o) > 4:
            d["z"] = [o[4], o[5]]
        return [t, "o", team, o[0], o[1], end, d]
    for u in units:                               # a unit that is the objective: a group born together is one run
        if u["unit"] not in UNIT_RUN or u["died"] is None or u["team"] not in (0, 1) or u.get("_in"):
            continue
        grp = [v for v in units if v["unit"] == u["unit"] and abs(v["born"] - u["born"]) <= 80 and v["died"] is not None]
        for v in grp:
            v["_in"] = True
        out.append(ev(gc(u["born"]), u["team"], u["unit"], gc(max(v["died"] for v in grp))))
    runs, opened, allr, trib = {}, {}, [], {0: 0, 1: 0}
    for x in trk.get("map_events", []):
        if x["loop"] < gates or x["ev"] in OBJ_SKIP:
            if x["ev"] == "Six Town Event End" and (r := opened.pop(x["team"], None)):
                r[5] = gc(x["loop"])
                r[6]["z"] = list(OBJ_EV["Six Town Event Start"][4:6])
            continue
        t, team = gc(x["loop"]), x["team"] if x["team"] in (0, 1) else -1
        if x["ev"] in END_UNIT:                   # ends when its unit dies
            names, pick = END_UNIT[x["ev"]]
            d = [u["died"] for u in units if u["unit"] in names and u["died"] and 0 < u["died"] - x["loop"] < 16 * 300]
            out.append(ev(t, team, x["ev"], gc(pick(d)) if d else None))
            continue
        if x["ev"] == "Six Town Event Start":
            opened[x["team"]] = e = ev(t, team, x["ev"])
            out.append(e)
            continue
        if x["ev"] in NO_RUN:                     # each one counts on its own
            e = ev(t, team, x["ev"])
            if x["ev"] == "TributeCollected" and team >= 0:      # tributes toward the curse: 1/3, 2/3, 3/3
                trib[team] = trib[team] % 3 + 1
                e[3] += f" {trib[team]}/3"
                e[6]["a"] = [f"공물 획득 ({trib[team]}/3)", f"took a tribute ({trib[team]}/3)"]
            out.append(e)
            continue
        r = runs.get((x["ev"], team))             # one marker per run of the same event (temple shots tick): start .. end
        if r and t - r[1][1] < 20:
            r[1][1] = t
            r[1][2] += 1
            continue
        e = ev(t, team, x["ev"])
        runs[(x["ev"], team)] = (e, [t, t, 1, x["ev"]])
        allr.append(runs[(x["ev"], team)])
        out.append(e)
    for e, (s0, s1, n, key) in allr:
        if s1 - s0 >= 3:
            e[5] = s1
            if len(OBJ_EV.get(key, ())) > 4:
                e[6]["z"] = list(OBJ_EV[key][4:6])
        if n > 1 and len(e) > 6 and key in EV_COUNT:
            e[6]["n"] = [f"{n}{EV_COUNT[key][0]}", f"{n}{EV_COUNT[key][1]}"]
    return sorted(out, key=lambda e: e[0])


PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>__TITLE__</title>
<style>
.viz-root{color-scheme:dark;--surface-1:#14122b;--surface-2:#221f44;--text-primary:#eef0ff;--text-secondary:#a3a6cf;--grid:#3a3768;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--s5:#e24d8b;--s6:#0aac23;--s7:#9887ef;--s8:#eb6263;--muted:#6b6b8b;
--blue:#1b3a6e;--blue2:#21457f;--red:#5a1a3a;--red2:#6a2045;--blueline:#38b6ff;--redline:#ff4d7a;
--hi:#ffd27a;--hi2:#ffd27a88;--hi3:#ffd27a22;--pu:#c9b8ff;--pu2:#c9b8ff33;--bsub:#8fd0ff;--rsub:#ffadc4;--stick:#1d1940;--w06:#ffffff0f;--w07:#ffffff12;--w13:#ffffff22;--w25:#ffffff40;
--tab:#1d1a45;--tabb:#4a46a0;--tabon:#3b3590;--tabonb:#9b95ff;--top:#fff;--topg:#8ad;--bg:radial-gradient(ellipse at top,#2a1f5c 0,#14122b 60%);font-family:"Malgun Gothic",system-ui,sans-serif}
.viz-root.light{color-scheme:light;--surface-1:#f4f5fa;--surface-2:#ffffff;--text-primary:#1b1d2e;--text-secondary:#585d75;--grid:#c9cde0;--muted:#a0a3b8;
--blue:#dce9fb;--blue2:#c8dcf6;--red:#fbe1e9;--red2:#f5cddb;--blueline:#1f78c8;--redline:#d22b5b;
--hi:#d99a00;--hi2:#d99a0088;--hi3:#d99a0022;--pu:#6a4fc8;--pu2:#6a4fc833;--bsub:#1f6fb8;--rsub:#c0305c;--stick:#eef0f8;--w06:#0000000a;--w07:#00000014;--w13:#00000018;--w25:#00000030;
--tab:#e8eaf5;--tabb:#c3c6e0;--tabon:#dcd6ff;--tabonb:#6a5fd8;--top:#000;--topg:transparent;--bg:linear-gradient(#e9e8f7,#f4f5fa 300px)}
.viz-root.light .rng .now,.viz-root.light .board th.exh,.viz-root.light .tp1g .top b,.viz-root.light .board.tp td.top,.viz-root.light .tag.obj{color:#9a6400}
.board.stair td.sv{position:relative;font-size:13px;padding-bottom:7px}.board.stair td.sv i{position:absolute;left:4px;bottom:2px;height:3px;max-width:calc(100% - 8px);background:var(--hi);border-radius:2px;opacity:.8}
#stairbox{order:2;flex:1;min-width:0;background:var(--surface-2);border:1px solid var(--grid);border-radius:8px;padding:10px 12px;box-sizing:border-box;overflow-x:auto}
.wrap>.left{order:1}.wrap>#panel{order:3}.wrap.stairleft>#stairbox{order:0}.wrap.single>.left{flex:1}.wrap.noboard{flex-wrap:wrap;row-gap:4px}.wrap.noboard>.left{flex:1 1 100%;order:-1}.wrap.noboard>#heropick{max-width:none}.wrap:not(.single)>#stairbox{min-width:460px}.wrap>.left>#cmpbar,.wrap>.left>#bmbar{width:0;min-width:100%;box-sizing:border-box}@media (max-width:760px){.wrap:not(.single)>#stairbox{min-width:0}#board th.tl,#board td.tl{white-space:normal}}
.panes{display:inline-flex;gap:4px;align-items:center;margin-left:14px}.panes .pl,#heropick .pl{font-size:12px;color:var(--text-secondary);margin-right:2px}.panes button{font-size:12px;padding:4px 10px}
#heropick{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin:0 0 8px}#heropick button{padding:2px;border-width:2px}#heropick button.t0{border-color:var(--blue2)}#heropick button.t1{border-color:var(--red2)}#heropick button.on{border-color:var(--hi)}#heropick img{width:40px;height:32px;object-fit:cover;display:block;border-radius:3px}.board.stair td.sv small{display:block;font-size:10px;font-weight:400;color:var(--text-secondary)}.board.stair .selc{background:var(--hi3)!important}.board.stair th small{display:block;font-weight:400;font-size:10px}.board.stair .sw{display:inline-block;width:14px;height:14px;border-radius:3px;margin:0 6px}#stairbox .lvb{cursor:pointer}#stairbox svg text.elab{fill:var(--text-primary);font-size:12px;font-weight:600}#stairbox svg text.elab.v{fill:var(--text-secondary);font-weight:400;font-size:11px}#stairbox svg text{pointer-events:none}.stctl,.stpick{margin:0 0 6px;flex-wrap:wrap;row-gap:4px}.stctl .pl,.stpick .pl{font-size:12px;color:var(--text-secondary)}.stctl{flex-wrap:wrap;gap:4px}.stctl .stsep{display:inline-block;width:1px;height:18px;background:var(--grid);margin:0 6px;align-self:center}.stsel{font:inherit;font-size:13px;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);border-radius:6px;padding:4px 6px}.stpick .chips{display:inline-flex;flex-wrap:wrap;gap:3px;margin-left:6px}.stpick .hc{padding:1px;border-width:2px}.stpick .hc.t0{border-color:var(--blue2)}.stpick .hc.t1{border-color:var(--red2)}.stpick .hc.on{border-color:var(--hi)}.stpick .hc img{width:30px;height:24px;object-fit:cover;display:block;border-radius:3px}.stc{margin-bottom:8px}#stairbox .sth{font-size:13px;font-weight:700;margin-bottom:4px;color:var(--text-primary)}
#stairbox svg text{font-size:11px;fill:var(--text-secondary)}#stairbox .slg{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;margin:4px 0}#stairbox .slg i{display:inline-block;width:22px;margin-right:5px;vertical-align:middle}
.mform{font-size:12px;color:var(--text-secondary);margin:0 0 4px;line-height:1.5}.mform b{color:var(--pu);font-weight:700}.mform:empty{display:none}.mform .same{color:var(--hi)}.mform details.fx{margin-top:2px}.mform details.fx summary{cursor:pointer;color:var(--pu);width:max-content}.mform details.fx>div{margin:4px 0 2px 4px}.mform details.fx ul{margin:2px 0 4px 18px;padding:0}.mform details.fx b.y{color:var(--good,#5ec27a)}.mform details.fx b.n{color:var(--text-secondary)}
body{margin:0;font-family:"Malgun Gothic",system-ui,sans-serif;background:#0d0b20}
#undob:disabled{opacity:.4;cursor:default}#zoom{position:absolute;right:10px;top:8px;z-index:5;display:flex;gap:4px;align-items:center;font-size:12px;color:var(--text-secondary)}#zoom button{padding:2px 9px}
.viz-root{position:relative;background:var(--bg);color:var(--text-primary);min-height:100vh;padding:18px 22px;box-sizing:border-box}
#cov{display:none;position:fixed;inset:0;background:#0009;z-index:50;overflow:auto;padding:24px}
.cvbox{background:var(--surface-2);color:var(--text-primary);border-radius:10px;padding:14px 16px;max-width:1500px;margin:0 auto}
.cvtop{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:16px}
.cvleg{font-size:12px;color:var(--text-secondary);line-height:1.9;margin-bottom:10px}.cvleg b{color:var(--text-primary)}
.cvt{border-collapse:separate;border-spacing:0 4px;font-size:13px}.cvt th{font-weight:400;color:var(--text-secondary);font-size:12px;padding:2px 6px}
.cvt td{padding:3px 6px;vertical-align:middle}.cvt tr.t0 td.cvh{border-left:4px solid var(--blueline)}.cvt tr.t1 td.cvh{border-left:4px solid var(--redline)}
.cvh{white-space:nowrap}.cvh img{width:34px;height:28px;object-fit:cover;border-radius:4px;vertical-align:middle;margin-right:6px}
.cva{border-right:1px solid var(--grid);white-space:nowrap}.cvl{white-space:nowrap;border-right:1px solid var(--w07)}
.cvi{position:relative;display:inline-block;width:30px;height:30px;margin:1px;border-radius:5px;overflow:hidden;vertical-align:middle;border:2px solid transparent}
.cvi img,.cvi i{width:100%;height:100%;display:block;object-fit:cover;font-style:normal;font-size:10px;text-align:center;line-height:26px;background:var(--surface-1)}
.cvi.est img,.cvi.est i{filter:grayscale(1);opacity:.55}.cvi.none img,.cvi.none i{filter:grayscale(1);opacity:.35}.cvi.na img,.cvi.na i{filter:grayscale(1);opacity:.18}
.cvi b{position:absolute;inset:0;color:#ff4d5e;font-size:24px;line-height:26px;text-align:center;font-weight:700;text-shadow:0 0 3px #000}
#relb{font-size:12px;padding:2px 8px;margin-left:4px;cursor:pointer}
@media (max-width:760px){#stairbox td.tc.sv b{white-space:nowrap;font-size:12px}#scrap-back{width:38px!important;height:38px!important;min-width:0!important;padding:0!important;font-size:17px!important;opacity:.6;transition:opacity .2s}body.scrolling #scrap-back{opacity:0!important;pointer-events:none}}
.rlw{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}.rlw .rlt td.cvh{position:sticky;left:0;background:var(--surface-2);z-index:1}
@media (max-width:760px){#cov{padding:8px}.cvbox{padding:10px}.rlt{font-size:12px}.rlt th,.rlt td{padding:3px 5px}}
.rlt{border-collapse:collapse;font-size:13px;margin:6px 0 14px}.rlt th{font-weight:400;color:var(--text-secondary);font-size:12px;padding:3px 8px;text-align:right;white-space:nowrap}
.rlt td{padding:3px 8px;text-align:right;white-space:nowrap;border-top:1px solid var(--w07)}.rlt td.cvh{text-align:left}.rlt tr.t0 td.cvh{border-left:4px solid var(--blueline)}.rlt tr.t1 td.cvh{border-left:4px solid var(--redline)}
.rlt tr.tot td{font-weight:600;border-top:2px solid var(--grid)}.rlt .sub{color:var(--text-secondary);font-size:11px}
.rg{background:rgba(60,170,90,.22)}.ry{background:rgba(220,170,40,.25)}.rr{background:rgba(220,70,60,.25)}
.rlx{font-size:12.5px;color:var(--text-secondary);line-height:1.7;margin:0 0 10px;padding-left:18px}.rlx b{color:var(--text-primary)}
.rlh{font-size:14px;margin:12px 0 2px}.cvsel{display:flex;gap:8px;align-items:center;margin:4px 0 8px;font-size:13px}.cvt tr.tx td.cvh{border-left:4px solid var(--grid)}
.cvctl{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:center;margin:6px 0}.cvlab{font-size:12px;color:var(--text-secondary);min-width:30px}.cvb{font-size:12.5px;padding:3px 10px;min-height:26px}.cvb.on{border-color:var(--hi);background:var(--hi3,var(--surface-1));font-weight:700}.cvf b{color:var(--c);font-weight:800}.cvf small{color:var(--text-secondary);margin-left:2px}.cvf:not(.on){opacity:.55}.cvf.on{border-color:var(--c)}.cvsep{width:1px;height:20px;background:var(--grid);margin:0 4px}#covq{font:inherit;font-size:12.5px;padding:4px 8px;border-radius:6px;border:1px solid var(--grid);background:var(--surface-1);color:var(--text-primary);min-width:200px}.cvchip{display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:1px 2px 1px 3px;border:1px solid var(--hi);border-radius:14px;background:var(--surface-1)}.cvchip img{width:20px;height:20px;border-radius:50%;object-fit:cover}.cvchip button{border:0;background:none;padding:0 4px;min-height:0;font-size:11px;color:var(--text-secondary)}.cvpk{display:none;border:1px solid var(--grid);border-radius:8px;padding:8px;margin:4px 0 8px;background:var(--surface-1)}.cvpk.on{display:block}.cvpk input{font:inherit;font-size:12.5px;padding:4px 8px;border-radius:6px;border:1px solid var(--grid);background:var(--surface-2);color:var(--text-primary);width:220px;margin-bottom:6px}.cvpk .g{display:grid;grid-template-columns:repeat(auto-fill,minmax(64px,1fr));gap:4px;max-height:230px;overflow:auto}.cvpk .h{display:flex;flex-direction:column;align-items:center;gap:2px;padding:3px 2px;font-size:10.5px;min-height:0;line-height:1.15}.cvpk .h img{width:36px;height:36px;border-radius:50%;object-fit:cover}.cvpk .h span{max-width:62px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cvpk .h.on{border-color:var(--hi);background:var(--hi3,var(--surface-2));font-weight:700}.cvpk .h.here img{box-shadow:0 0 0 2px #ffd27a}.cvpk .h[hidden]{display:none}.cvnote{font-size:12px;color:var(--text-secondary);margin:2px 0 6px}.cvwrap{overflow-x:auto}.cvsum{white-space:nowrap;font-size:12px;font-weight:700;padding-left:10px!important}.cvempty{color:var(--text-secondary);padding:14px!important}.cvt.list td.cvls{white-space:normal}.cvgrp{margin:2px 0 4px}.cvgrp em{font-style:normal;font-weight:700;font-size:12px;margin-right:6px}.cvn{display:inline-flex;align-items:center;gap:4px;margin:1px 10px 1px 0;font-size:12.5px;vertical-align:middle}.cvn .cvi{width:24px;height:24px}.cvn small{color:var(--text-secondary);margin-left:3px;font-size:10.5px}.cvn.pk>span{color:var(--hi);font-weight:700}@media (max-width:760px){#cov{padding:6px}.cvbox{padding:10px}.cvleg{line-height:1.6}#covq{min-width:0;flex:1}.cvsep{display:none}}.cvi.pk{border-color:var(--hi)}.cvleg .cvi{width:18px;height:18px;margin:0 2px 0 0}.cvleg .cvi b{font-size:14px;line-height:15px}.cvleg .cvi i{line-height:14px}
.board{border-collapse:separate;border-spacing:0 3px;font-size:15px}
.board th{color:var(--text-secondary);font-weight:400;font-size:12px;padding:4px 8px;text-align:right}
.board th:nth-child(-n+2){text-align:left}
.board td{padding:4px 7px;text-align:right;font-variant-numeric:tabular-nums;font-weight:700;font-size:15px}
.board tr.hr.t0 td{background:var(--blue)}.board tr.hr.t1 td{background:var(--red)}
.board tr.hr.t0:hover td{background:var(--blue2)}.board tr.hr.t1:hover td{background:var(--red2)}
.board tr.hr td:first-child{border-left:4px solid var(--blueline);padding:0;width:66px}
.board tr.hr.t1 td:first-child{border-left-color:var(--redline)}
#tstat{margin-bottom:10px}#tstat:empty{display:none}#tstat td.tsh{text-align:left;color:var(--text-secondary);font-size:13px;padding:6px 2px 2px;background:none!important}.tsh button.mini{font-size:12px;padding:1px 8px;margin-left:4px}.qno{display:inline-block;width:16px;height:16px;line-height:16px;border-radius:50%;background:#e8b64c;color:#1b1b1b;font-weight:700;font-size:11px;text-align:center;vertical-align:middle;margin-right:4px}
.board td.who{text-align:left;font-weight:700}
.board td.who small{display:block;font-size:12px;font-weight:400;color:var(--bsub)}
.board tr.t1 td.who small{color:var(--rsub)}
.board .por{width:66px;height:52px;object-fit:cover;display:block}
.board td.top{color:var(--top);text-shadow:0 0 8px var(--topg)}
.board td.dash{color:var(--text-secondary);font-weight:400}
.board tr.open td{background:var(--surface-2);text-align:left;padding:14px 18px;font-weight:400;font-size:13px}
.board .tog{font-size:12px;padding:4px 10px;white-space:nowrap}
.tabs{display:flex;gap:6px;margin:0 0 8px}.tabs button{font-size:14px;padding:6px 22px;background:var(--tab);border-color:var(--tabb)}.tabs button.on{background:var(--tabon);border-color:var(--tabonb)}
.board th.tc,.board td.tc{text-align:center;width:96px}.board td.tc small{display:block;font-size:11px;font-weight:400;color:var(--text-secondary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:96px}
.board img.tal{width:36px;height:36px;border-radius:4px;display:block;margin:0 auto 2px}
.board td.gold,.board th.gold{outline:3px solid #e8b64c;outline-offset:-3px;border-radius:0}
.board th.tl,.board td.tl{text-align:left}.chip{font-size:13px;padding:3px 10px;margin:2px 4px 2px 0;font-variant-numeric:tabular-nums}.chip.on{background:var(--hi);color:#000;border-color:var(--hi)}
.teams{display:flex;align-items:center;gap:30px;margin:4px 0 12px;font-size:15px}
.teams b{font-size:30px}.teams .t0{color:var(--blueline)}.teams .t1{color:var(--redline)}
h1{font-size:18px;margin:0 0 12px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px}
.team{font-size:12px;color:var(--text-secondary);width:44px}
button{font:inherit;font-size:13px;border:1px solid var(--grid);background:var(--surface-2);color:var(--text-primary);border-radius:6px;padding:5px 10px;cursor:pointer}
button.on{border-color:var(--text-primary);font-weight:700}
.sub button{font-size:12px;padding:3px 8px}
.main{display:grid;grid-template-columns:auto minmax(0,1fr);gap:16px;margin-top:4px;flex:1;min-height:0}
.pane{display:flex;flex-direction:column;min-height:0}
.main.one{grid-auto-rows:max-content}.main.one .pane .legend,.main.one .pane.side .detail{flex:none;overflow:visible}
.pane .legend{flex:1;overflow:auto;min-height:60px;margin-top:2px}
.pane.side .detail{flex:1;overflow:auto;min-height:60px;max-width:none;min-width:0;border-top:1px solid var(--grid);padding-top:4px}
.rng input,.rng select{font:inherit;font-size:12px;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);border-radius:4px;padding:2px 4px;width:52px}
.rng .lbl{font-size:12px;color:var(--text-secondary)}.rng .now{font-size:12px;color:var(--hi);margin-left:6px}
#tl{flex:1;min-width:300px;height:66px;user-select:none}#tl svg{display:block;cursor:crosshair}
.tlx text{font-size:11px;fill:var(--text-secondary)}#tl{position:relative}.tlx .tlev{position:absolute;left:0;top:0;font-size:10px;font-weight:700;letter-spacing:.5px;padding:0 5px;line-height:15px;border-radius:3px;z-index:1;background:linear-gradient(#2c2468,#141036);border:1px solid #8c7438;color:#d9c48a}.tlx .tlev:hover{border-color:#e8c766;color:#ffe9a8}.tlx .tlev b{color:#8a85b0;font-weight:800}.tlx .tlev.on b{color:#ffd56a}.tlx .tlev.on{border-color:#ffd56a;color:#fff3c4;box-shadow:0 0 6px #ffcf5a99,inset 0 0 6px #ffcf5a55}.tlx .ev{cursor:help;filter:drop-shadow(0 1px 1.5px #000c)}.tlx .ev:hover{filter:drop-shadow(0 0 4px #ffd56a)}.tlx text.evn{font-size:8px;font-weight:800;fill:#1a1300}.tlx text.evr{font-size:11.5px;font-weight:700}.tlx text.evr tspan{fill:var(--text-primary)}.tlx text.evr tspan.evw{fill:#ffd56a}.tlx .evrow{cursor:help}.tlx text.evl{font-size:9.5px;font-weight:700;fill:#ffe9a8;stroke:#0d0b22;stroke-width:2.4px;paint-order:stroke;pointer-events:none}.tlx .lv{font-size:11px;font-weight:700;fill:var(--text-primary)}#tl .tlbig{position:absolute;left:76px;top:0;font-size:10px;font-weight:700;padding:0 5px;line-height:15px;border-radius:3px;z-index:1;background:#1c1846;border:1px solid #4d4790;color:#c9c4f0;cursor:pointer}#tl .tlbig:hover{border-color:#e8c766;color:#ffe9a8}#tlbig{position:fixed;inset:0;z-index:60;background:#05041099;display:flex;align-items:center;justify-content:center;padding:18px}#tlbig[hidden]{display:none}#tlbig .bx{background:var(--surface-1);border:1px solid var(--grid);border-radius:10px;box-shadow:0 10px 40px #000a;max-width:100%;max-height:100%;display:flex;flex-direction:column;overflow:hidden}#tlbig .hd{display:flex;gap:12px;align-items:flex-start;padding:10px 14px;border-bottom:1px solid var(--grid)}#tlbig .hd b{font-size:14px;color:var(--text-primary);white-space:nowrap}#tlbig .lg{flex:1;font-size:11.5px;line-height:1.5;color:var(--text-secondary)}#tlbig .x{background:none;border:1px solid var(--grid);color:var(--text-primary);border-radius:5px;width:28px;height:26px;cursor:pointer;font-size:14px}#tlbig .x:hover{border-color:#e8c766}#tlbig .sc{overflow:auto;padding:8px 6px 12px}#tlbig .in{position:relative}#tlbig svg{display:block}#tlbig .evrow>rect{fill:var(--surface-1)}#tlbig .tnm{paint-order:stroke;stroke:var(--surface-1);stroke-width:3px}#tlbig .gd{position:absolute;top:0;bottom:0;width:0;pointer-events:none}#tlbig .gd i{position:absolute;top:0;bottom:0;left:0;border-left:1px dashed #ffd56acc}#tlbig .gd span{position:absolute;top:0;left:4px;font-size:11px;font-weight:700;color:#1a1300;background:#ffd56a;border-radius:3px;padding:0 4px}@media (max-width:760px){#tlbig{padding:6px}#tlbig .lg{display:none}#tlbig .hd{align-items:center;justify-content:space-between}}
.toprow{display:flex;align-items:center;gap:30px;margin:0 0 8px}.toprow .teams,.toprow .tabs{margin:0}
.wrap{display:flex;flex-wrap:nowrap;gap:18px;align-items:flex-start}
.left{flex:none}
#panel{flex:1;min-width:0;position:sticky;top:8px;height:calc(100vh - 16px);display:flex;flex-direction:column;overflow:hidden;background:var(--surface-2);border:1px solid var(--grid);border-radius:8px;padding:12px 16px;box-sizing:border-box}
.phead{display:flex;align-items:center;gap:8px;font-size:16px;margin-bottom:6px}
#panel .row{margin-bottom:4px;flex-wrap:wrap;row-gap:4px}#panel button{white-space:nowrap}#panel .row .row{margin:0}.phead .x{margin-left:auto}
.phead select.addm{margin-left:auto;font:inherit;font-size:12px;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);border-radius:4px;padding:3px 4px}.phead .addm+.x{margin-left:6px}
#panel.multi{overflow-y:auto}#panel.multi .main{flex:none;height:clamp(420px,50vh,620px)}
.mpan{margin-top:12px;padding-top:8px;border-top:3px solid var(--grid)}.mpan.t0{border-top-color:var(--blueline)}.mpan.t1{border-top-color:var(--redline)}
.mhead{display:flex;align-items:center;gap:8px;font-size:15px;margin-bottom:4px}.mhead .ic{width:26px;height:26px;border-radius:4px}.mhead .px{font-size:12px;color:var(--text-secondary)}
.mhead .up{margin-left:auto}.mhead button{font-size:12px;padding:3px 9px}.mpan .empty{color:var(--text-secondary);font-size:13px;padding:20px 0}
.viz-root.snapping #panel{height:auto!important;position:static!important;overflow:visible!important}.viz-root.snapping .main{flex:none!important;height:auto!important}
.viz-root.snapping .pane .legend,.viz-root.snapping .pane.side .detail{flex:none!important;overflow:visible!important}
.board tr.hr.cur td{box-shadow:inset 0 2px 0 var(--hi),inset 0 -2px 0 var(--hi)}
.pane .legend{max-width:none}
.legend div.hov{background:var(--surface-1)}
.board th.ex,.board td.ex{background-clip:padding-box}
.board tr.hr td.ex1{border-left:2px solid var(--grid)}
.board th.exh{color:var(--hi)}
.pane h2,.detail h2{font-size:14px;margin:2px 0 4px}
.donut{position:relative}
.center{position:absolute;left:0;top:0;display:flex;flex-direction:column;align-items:center;justify-content:center;pointer-events:none;text-align:center}
.center b{font-size:24px}.center span{font-size:12px;color:var(--text-secondary);max-width:150px}
.legend{margin-top:8px;font-size:13px}
.legend div{display:flex;align-items:center;gap:6px;padding:2px 4px;border-radius:4px;cursor:pointer}
.legend div.sel{background:var(--surface-2);font-weight:700}
.sw{width:10px;height:10px;border-radius:2px;flex:none}
#bmbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 6px}
.bseg{display:inline-flex;border:1px solid var(--grid);border-radius:6px;overflow:hidden;flex:none}
.bseg button{border:0;border-radius:0;margin:0;padding:4px 11px;font-size:12px;background:none}.bseg button+button{border-left:1px solid var(--grid)}
.bseg button.on{background:var(--surface-2);font-weight:700;color:var(--text-primary)}
.bstrip{display:flex;gap:3px;overflow-x:auto;scrollbar-width:none;max-width:100%}
.bstrip button{padding:0;margin:0;border:0;border-bottom:3px solid var(--blueline);border-radius:4px;width:32px;height:32px;overflow:hidden;opacity:.55;flex:none;background:var(--surface-2)}
.bstrip button.t1{border-bottom-color:var(--redline)}.bstrip button.on{opacity:1;outline:2px solid var(--hi);outline-offset:1px}
.bstrip img{width:100%;height:100%;object-fit:cover;display:block}
body.bm-fold #board,body.bm-fold #tstat{display:none!important}
.board.tp1{width:100%;border-spacing:0}.board.tp1 td{padding:0;background:none}
.tp1g{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px}
.tp1g span{display:flex;flex-direction:column;align-items:center;padding:4px 0;background:var(--w06);border-radius:4px;min-width:0}
.tp1g small{font-size:10px;color:var(--text-secondary);white-space:nowrap;overflow:hidden;max-width:100%}.tp1g b{font-size:13px}.tp1g .top b{color:var(--hi)}
#tl .hdl{cursor:ew-resize}#tl svg{user-select:none;-webkit-user-select:none}
#metrics button.none{opacity:.38;cursor:not-allowed;text-decoration:line-through;text-decoration-color:#ff4d7a99}
.legend .nm{display:contents}.legend .v{margin-left:auto;color:var(--text-secondary);font-variant-numeric:tabular-nums;white-space:nowrap}
.detail{flex:1;min-width:360px;max-width:560px}
.bar{display:grid;grid-template-columns:minmax(80px,230px) minmax(60px,1fr) minmax(60px,100px);gap:8px;align-items:center;font-size:13px;margin:3px 0}
.bar .lab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:flex;align-items:center}
.bar .tr{min-height:12px}
.bar .f{height:12px;border-radius:0 4px 4px 0}
.bk{display:flex;height:5px;margin-top:2px;overflow:hidden;border-radius:0 3px 3px 0}.bk i{display:block;height:100%;flex:none}
.bk i+i{margin-left:1px}.cut,.sq.cut{background:repeating-linear-gradient(135deg,#9aa0aa 0 2px,transparent 2px 4px)}
.sq{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.bkh{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;color:var(--text-secondary);margin:-2px 0 8px}.bkh .fact{opacity:.85}
.bkt{font-size:11px;color:var(--text-secondary)}
.bar .n{text-align:right;font-variant-numeric:tabular-nums;color:var(--text-secondary)}.bar.avg{grid-template-columns:minmax(80px,230px) minmax(60px,1fr) minmax(96px,150px)}.bar.avg .n{line-height:1.15}.bar.avg .n b{font-size:15px;color:var(--text-primary)}.bar.avg .n small{display:block;font-size:11px}.avgnote{font-size:12px;color:var(--text-secondary);margin:2px 0 6px}
.ic{width:26px;height:26px;border-radius:4px;vertical-align:middle;margin-right:6px;flex:none;object-fit:cover}.ic.noic{display:inline-block;background:var(--w07);box-sizing:border-box;border:1px dashed var(--grid)}
button .ic{width:24px;height:24px;margin:-3px 6px -3px -4px}
.check{font-size:13px;margin:-4px 0 12px;padding:6px 10px;border-radius:6px;background:var(--surface-2);display:inline-block}
.check b{margin-right:6px}
.rely{font-size:12px;color:var(--text-secondary);margin:-6px 0 12px;max-width:900px;line-height:1.5}
.tag.obj{border-color:var(--hi);color:var(--hi);background:var(--hi3)}
.tag{font-size:11px;border:1px solid var(--text-secondary);color:var(--text-secondary);border-radius:3px;padding:0 3px;margin-left:4px}
.mnote{font-size:12px;color:var(--text-secondary);margin:0 0 2px;line-height:1.5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.note{font-size:12px;color:var(--text-secondary);margin-top:18px;max-width:900px;line-height:1.5}
#tip{position:fixed;pointer-events:none;background:var(--surface-2);border:1px solid var(--grid);color:var(--text-primary);font-size:12px;padding:6px 8px;border-radius:6px;display:none;z-index:90;max-width:340px;line-height:1.45}
#tip .tm{color:#ffd56a;font-weight:800;white-space:nowrap}.viz-root.light #tip .tm{color:#9a6400}.viz-root.light #tip .tm svg *{stroke:#9a6400}#tip .tmi{display:inline-block;width:14px;height:14px;vertical-align:-2px;margin-right:3px}
#tip .gt{display:grid;grid-template-columns:auto 1fr auto;gap:2px 8px;align-items:center;margin-top:4px}#tip .gt .v{text-align:right;font-weight:700;font-variant-numeric:tabular-nums}#tip .gt .d{grid-column:2/4;color:var(--text-secondary);font-size:11px;margin-top:-2px}
#tip .gh{color:var(--text-secondary);font-size:11px;margin-top:3px;border-top:1px solid var(--grid);padding-top:3px}#tip .lvd{display:inline-block;min-width:18px;padding:0 4px;border-radius:9px;color:#fff;font-weight:800;text-align:center;font-size:11px;margin-right:4px}
#tip img.p{width:18px;height:18px;border-radius:50%;vertical-align:middle;object-fit:cover}#tip .dot{display:inline-block;width:11px;height:11px;border-radius:50%}#tip .kl{display:flex;flex-wrap:wrap;gap:4px 10px;margin-top:3px}#tip .kl span{white-space:nowrap}
.tlx .tlhelp{position:absolute;top:0;font-size:10px;font-weight:700;padding:0 6px;line-height:15px;border-radius:3px;z-index:1;background:#1c1846;border:1px solid #4d4790;color:#c9c4f0;cursor:pointer}.tlx .tlhelp:hover,.tlx .tlhelp.on{border-color:#e8c766;color:#ffe9a8}
#tllg{order:4;flex-basis:100%;box-sizing:border-box;display:none;flex-wrap:wrap;gap:6px 14px;align-items:center;font-size:11.5px;color:var(--text-secondary);padding:6px 10px;margin:4px 0 2px;border:1px solid var(--grid);border-radius:8px;background:var(--surface-2)}#tllg.on{display:flex}#tllg span{display:inline-flex;align-items:center;gap:5px;min-width:0;max-width:100%}#tllg svg{flex:none}#tllg svg{flex:none}#tllg b{color:var(--text-primary)}
.tag.unc{border-color:var(--pu);color:var(--pu);cursor:help}.tag.unc:hover{background:var(--pu2)}
.sw.unc,.bar .f.unc{background-image:repeating-linear-gradient(45deg,rgba(0,0,0,.55) 0 2px,transparent 2px 5px)}
.mest{font-size:11px;padding:1px 6px;margin-right:6px;border-color:var(--pu);color:var(--pu);cursor:help}
#why{position:fixed;inset:0;background:#0008;display:flex;align-items:center;justify-content:center;z-index:9}
#why[hidden]{display:none}
#why .box{background:var(--surface-2);border:1px solid var(--pu);border-radius:8px;padding:14px 18px;max-width:560px;font-size:13px;line-height:1.6;position:relative}
#why h3{margin:0 0 8px;font-size:15px;color:var(--pu)}#why .wl{font-size:12px;color:var(--text-secondary);margin-top:6px}#why p{margin:2px 0 6px}
#why .x{position:absolute;right:10px;top:10px;font-size:12px;padding:2px 8px}
path.slice{cursor:pointer;stroke:var(--surface-1);stroke-width:2}
.board .pick{font-size:13px;padding:3px 7px;margin-left:4px}.board .pick.on{background:var(--hi);color:#000;border-color:var(--hi)}
.board tr.hr.pk td{box-shadow:inset 0 2px 0 var(--hi2),inset 0 -2px 0 var(--hi2)}
#cmpbar{margin:0 0 4px}#cmpbar .lbl{font-size:12px;color:var(--text-secondary)}
#cmpbar .cslot{display:flex;align-items:center;gap:3px;flex-wrap:wrap;flex:1 1 100%;padding:3px 0 3px 8px;border-left:3px solid var(--blueline)}#cmpbar .cslot.s1{border-left-color:var(--redline)}
#cmpbar .cslot b{font-size:12px;min-width:44px}#cmpbar .cslot button{padding:0;margin:0;border:0;border-bottom:3px solid var(--blueline);border-radius:4px;width:30px;height:30px;overflow:hidden;opacity:.4;flex:none;background:var(--surface-2)}
#cmpbar .cslot button.t1{border-bottom-color:var(--redline)}#cmpbar .cslot button.on{opacity:1;outline:2px solid var(--hi);outline-offset:1px}#cmpbar .cslot img{width:100%;height:100%;object-fit:cover;display:block}
.pick.on.s0{background:var(--blueline)!important;border-color:var(--blueline)!important;color:#000!important}.pick.on.s1{background:var(--redline)!important;border-color:var(--redline)!important;color:#fff!important}body.cmpt #cmpbar{order:5}
#cmp{flex:1;min-height:0;display:flex;flex-direction:column;gap:8px;margin-top:4px}
.vs{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center;font-size:13px}
.vs b{font-size:18px;font-variant-numeric:tabular-nums}.vs .t0{color:var(--blueline)}.vs .t1{color:var(--redline);text-align:right}
.vs .ratio{text-align:center;font-size:13px;font-weight:700;margin-top:3px;font-variant-numeric:tabular-nums;color:var(--text-secondary)}.vs .ratio .t0{color:var(--blueline)}.vs .ratio .t1{color:var(--redline)}
.vs .track{display:flex;height:14px;border-radius:4px;overflow:hidden;gap:2px;background:var(--surface-1)}
.vs .who{font-size:11px;color:var(--text-secondary);max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cgrid{display:grid;grid-template-columns:1fr 1fr;gap:14px;flex:1;min-height:0}
.cside{display:flex;flex-direction:column;min-height:0;min-width:0;border-top:3px solid var(--blueline);padding-top:4px}
.cside.t1{border-top-color:var(--redline)}.cside h2{font-size:14px;margin:2px 0 4px}
.cside{overflow:auto}.cside .legend{flex:none}.cside h3.c2t{font-size:13px;margin:14px 0 4px;padding-top:8px;border-top:1px solid var(--grid)}.cside h3.c2t small{color:var(--text-secondary);font-weight:400}.cside .empty{color:var(--text-secondary);font-size:13px;padding:30px 0}
/* upright phone: board first, the detail opens right under it, the rest (range, compare, game notes) folds at the bottom */
.fold{display:none}
/* PC, middle width (laptop, small window): no room beside the board, so the panel opens right under it, nothing covered */
@media (min-width:1024px) and (max-width:1559px){
.wrap{display:block}.left{overflow-x:auto;max-width:100%}
#panel{position:static;height:min(92vh,980px);margin-top:14px}
}
/* phone (upright, or on its side): one column, a one-value board, the panel opens full screen */
@media (max-width:1023px),(max-height:500px) and (max-width:1100px){
.viz-root{padding:10px 10px 40px}
#zoom{position:static;flex-wrap:wrap;justify-content:flex-end;margin:0 0 8px}
h1{font-size:16px}.check{display:block}
.toprow{flex-wrap:wrap;gap:10px}.teams{gap:14px;flex-wrap:wrap;font-size:13px}.teams b{font-size:22px}
.tabs button{padding:6px 12px}
#tl{min-width:0;flex:1 1 100%;width:100%}
.wrap{display:block}
.left{overflow-x:auto;max-width:100%;-webkit-overflow-scrolling:touch}
.board td{font-size:13px;padding:3px 5px}.board th{padding:3px 5px;white-space:nowrap}
.board .por{width:40px;height:34px}
.board tr.hr td:first-child{width:40px;position:sticky;left:0;z-index:1}
.board td.who{position:sticky;left:44px;z-index:1;max-width:92px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.board th:nth-child(-n+2){position:sticky;left:0;z-index:1;background:var(--stick)}.board th:nth-child(2){left:44px}
#panel{position:fixed;inset:0;z-index:8;height:auto;border:0;border-radius:0;overflow-y:auto;padding:10px 12px;display:block}
.main{display:block;overflow:visible!important}#cmpbar{position:sticky;left:0}
.pane .legend,.pane.side .detail,.cside .legend{flex:none;overflow:visible}
.pane{margin-bottom:14px}
.detail{min-width:0}
.bar{grid-template-columns:minmax(0,1.25fr) minmax(50px,1fr) auto;gap:6px}.bar .lab{white-space:normal;line-height:1.2;word-break:keep-all;overflow-wrap:anywhere;font-size:12.5px}
.mnote{white-space:normal}
.phead{flex-wrap:wrap;font-size:14px}.phead b{white-space:nowrap}
#cmp{display:block}.cgrid{display:block;overflow:visible!important}.cside{margin-bottom:16px}
.viz-root{position:relative}#zoom{position:absolute;right:10px;top:10px!important;margin:0}#zlt{display:none}#zoom button{padding:4px 10px}
.check{display:block;line-height:1.5;max-height:3em;overflow:hidden;cursor:pointer;font-size:12px;position:relative}.check::after{content:"▾";position:absolute;right:6px;bottom:2px;background:var(--surface-2);padding-left:4px}.check.open{max-height:none}.check.open::after{content:none}

.board.mob{width:100%;border-spacing:0 2px}
.board.mob th{position:static;padding:2px 4px;font-size:10.5px;line-height:1.2;white-space:normal;text-align:right;vertical-align:bottom;min-width:34px}
.board.mob th.mh{position:sticky;left:0;z-index:2;background:var(--stick)}
.board.mob td{padding:3px 4px;font-size:12.5px;white-space:nowrap}.board.mob tr.hr{cursor:pointer}
.board.mob tr.hr td.mh{position:sticky;left:0;z-index:1;width:auto;padding:0 4px 0 0}
.mh div{display:flex;align-items:center;gap:5px;width:94px}.board.mob .mh .por{width:30px;height:32px;flex:none}
.mh span{min-width:0;overflow:hidden;text-overflow:ellipsis;font-size:12px}.mh small{display:block;font-size:10px;font-weight:400;color:var(--bsub);overflow:hidden;text-overflow:ellipsis}.t1 .mh small{color:var(--rsub)}
.board.mob td.kda{font-weight:400;text-align:center}.board.mob td.pkc{padding:0 4px}.board.mob .pick{margin:0;padding:4px 8px}
.board.tp{width:100%;table-layout:fixed;border-spacing:0;margin-top:4px}
.board.tp th,.board.tp td{position:static;padding:4px 0;text-align:center;font-size:10.5px;letter-spacing:-.3px;white-space:nowrap;overflow:hidden;background:none}
.board.tp td{font-weight:700;border-top:1px solid var(--w07);cursor:pointer}.board.tp td.dash{font-weight:400}
.board.tp tr>th:first-child{width:50px;text-align:left;padding-left:2px;font-size:11px;letter-spacing:0;color:var(--text-secondary);white-space:normal;line-height:1.15}
.board.tp .tph th{padding:0 1px 4px;cursor:pointer}.board.tp .tph img{width:100%;max-width:34px;aspect-ratio:1;object-fit:cover;border-radius:4px;display:block;margin:0 auto;border-bottom:3px solid var(--blueline);box-sizing:border-box}
.board.tp .tph th.t1 img{border-bottom-color:var(--redline)}.board.tp .tph th.on img{outline:2px solid var(--hi);outline-offset:1px}
.board.tp .tb{border-left:2px solid var(--w25)}.board.tp td.top{color:var(--hi);text-shadow:none}.board.tp td.on{box-shadow:inset 0 0 0 1px var(--hi2)}
.board.tp .tpk td{border:0;padding-top:6px;cursor:default}.board.tp .pick{margin:0;padding:3px 0;width:26px;font-size:11px}

.viz-root{display:flex;flex-direction:column}.toprow,.wrap,.left{display:contents}
#loadbar{order:1}#empty{order:2}h1{order:3;font-size:15px;margin:0 0 8px}#teams{order:4;margin:0 0 8px}#tabs{order:5;margin:0 0 6px}
#bmbar{order:6}#heropick{order:6}#tstat{order:6}#board{order:7}.wrap>#stairbox,.wrap.stairleft>#stairbox{order:8;margin-top:10px;min-width:0}.wrap>#panel,#panel{order:8}#ff-r{order:9}#tl{order:10}#range{order:11}#ff-c{order:12}#cmpbar{order:13}#ff-i{order:14}#checkbox{order:15}#note{order:16}
#panel{position:static;inset:auto;z-index:auto;width:auto;height:auto;overflow:visible;margin:10px 0 0;border:1px solid var(--grid);border-radius:8px;padding:0 10px 14px}
#panel .phead{margin:0 -10px 8px;padding:8px 10px;border-radius:8px 8px 0 0}
.fold{display:flex;align-items:center;gap:8px;width:100%;margin:10px 0 4px;padding:9px 12px;text-align:left;font-size:13px;font-weight:700;background:var(--surface-2)}
.fold small{color:var(--text-secondary);font-weight:400;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.fold i{margin-left:auto;font-style:normal;transition:transform .15s}
body.f-r #ff-r i,body.f-c #ff-c i,body.f-i #ff-i i,body.f-v #ff-v i{transform:rotate(180deg)}.fold.off{display:none}
body:not(.f-r) #tl,body:not(.f-r) #range,body:not(.f-c) #cmpbar,body:not(.f-i) #checkbox,body:not(.f-i) #note{display:none!important}
#tstat{display:block;overflow-x:auto;max-width:100%}#tl{margin:4px 0}.note{margin-top:4px}.check{max-height:none;display:block}.check::after{content:none}
body:not(.f-v) #dims,body:not(.f-v) #mnote{display:none!important}#ff-v{margin:6px 0 2px;padding:7px 10px;font-size:12px}
@media (orientation:landscape){.board.mob th{font-size:11px}.board.mob td{font-size:13px}.mh div{width:120px}}
.pane,.cside{display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:16px;align-items:start}
.pane>h2,.cside>h2,.cside>h3{grid-column:1/-1}.pane>.legend,.pane>.detail,.cside>.legend{grid-column:2;margin-top:0}
@media (orientation:portrait){.pane>.donut,.pane>.legend,.pane>.detail,.cside>.donut,.cside>.legend,.cside>.d2,.cside>.l2{grid-column:1/-1}.pane>.donut,.cside>.donut,.cside>.d2{justify-self:center;margin-bottom:6px}.pane,.cside{column-gap:8px}#panel .legend{font-size:12px}#panel .phead{padding:6px 10px}#panel h2{margin:4px 0 2px}#panel .legend div{gap:4px;padding:2px}#panel .legend .nm{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;flex:1;min-width:0;overflow:hidden;white-space:normal;line-height:1.25;word-break:keep-all;overflow-wrap:anywhere}#panel .legend .v{font-size:11px}#board,#tstat{scroll-margin-top:12px}}
.board.tal{width:100%}.board.tal td.tc small{display:none}.board.tal th.tc,.board.tal td.tc{width:auto;padding:3px 1px;font-size:10px;white-space:normal}
.board.tal img.tal{width:30px;height:30px;margin:0 auto}.vitb{margin-top:8px}.vitb td,.vitb th{text-align:center;font-size:12px;white-space:nowrap;padding-left:4px;padding-right:4px}.vitb td.who{max-width:none;min-width:84px}.qst{position:relative;margin:2px 2px 0;height:14px;border-radius:7px;background:rgba(128,128,128,.18);overflow:hidden;font-size:10px;line-height:14px;white-space:nowrap}.qst i{position:absolute;left:0;top:0;bottom:0;background:rgba(216,178,96,.45)}.qst.ok i{background:rgba(77,188,146,.5)}.qst span{position:relative}.board.tal a.bgo{display:inline-block;white-space:nowrap;font-size:12px;padding:2px 8px;border:1px solid var(--border-secondary,rgba(128,128,128,.4));border-radius:999px;text-decoration:none;color:var(--text-info,#4a9eff)}.board.tal td.who{max-width:64px}
#panel{z-index:100000;padding:0 12px 30px;width:auto;box-shadow:none}
.phead{position:sticky;top:0;z-index:3;background:var(--surface-2);margin:0 -12px 8px;padding:10px 12px;border-bottom:1px solid var(--grid);flex-wrap:nowrap}
.phead b{flex:none;max-width:45%;overflow:hidden;text-overflow:ellipsis}.phead .px{min-width:0;font-size:12px;line-height:1.3;color:var(--text-secondary)}.phead .x{font-size:14px;padding:7px 14px;flex:none}
#panel #metrics{flex-wrap:nowrap;overflow-x:auto;width:100%;scrollbar-width:none;padding-bottom:2px}#panel #dims{flex-wrap:wrap;row-gap:6px;width:100%}#panel #metrics::-webkit-scrollbar,#panel #dims::-webkit-scrollbar{display:none}
#panel #metrics button,#panel #dims button,#panel #dims .team{flex:none}
#cmpbar .lbl{flex:1 1 100%}.board th.tl{white-space:normal;text-align:left}
.vs .who{max-width:110px}
#why .box{margin:12px;max-height:85vh;overflow:auto}
.note{margin-top:12px}
}
/* ===== UI 개편 층 (2026-12-08): 디자인 규칙 — 4/8px 간격, 글꼴 단계 12/13/14/16/20/28, 한글 줄바꿈 keep-all,
   숫자 tabular, 초점 테두리, 상태는 색+아이콘+글, 팀 색은 어디서나 같은 파랑/빨강 ===== */
.viz-root{--ui-font:"Pretendard Variable",Pretendard,"Noto Sans KR","Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif;
 --good:#4fd18b;--warn:#ffb547;--bad:#ff6b6b;--card:var(--surface-2);--r:8px;font-family:var(--ui-font);line-height:1.45;word-break:keep-all;overflow-wrap:anywhere}
.viz-root.light{--good:#1a7a43;--warn:#a85f00;--bad:#c62828;--blueline:#1a69b0;--redline:#c62551;--bsub:#185f9f;--rsub:#a82a52;--hi:#b07c00;--hi2:#b07c0088;--hi3:#b07c0022}   /* WCAG: text 4.5:1, marks 3:1 on the light rows */
body{font-family:"Pretendard Variable",Pretendard,"Noto Sans KR","Malgun Gothic",system-ui,sans-serif}
.viz-root :is(td,th,.v,.n,b,.chip,.tp1g){font-variant-numeric:tabular-nums}
button{min-height:28px;line-height:1.2;transition:border-color .12s,background-color .12s}
button:hover:not(:disabled){border-color:var(--text-secondary)}
button.on:hover{border-color:var(--text-primary)}
:is(button,select,input,a,[tabindex]):focus-visible{outline:2px solid var(--hi);outline-offset:2px}
select{min-height:28px}
/* 제목: 지도·날짜가 첫눈에, 패치 번호는 작게 */
h1#title{font-size:20px;font-weight:800;letter-spacing:-.01em;margin:0 0 8px;line-height:1.3}
#title .ver{font-size:12px;font-weight:500}
/* 경기 검산: 상태를 색 띠 + 아이콘 + 글로 (색만으로 뜻 전하지 않기) */
.check{border-left:4px solid var(--grid);padding:6px 12px;border-radius:6px;line-height:1.5}
.check.ok{border-left-color:var(--good)}.check.ok>b{color:var(--good)}
.check.bad{border-left-color:var(--bad);background:color-mix(in srgb,var(--bad) 12%,var(--surface-2))}.check.bad>b{color:var(--bad)}
.check.unk{border-left-color:var(--warn)}.check.unk>b{color:var(--warn)}
.rely{line-height:1.6;max-width:72em}
.note{line-height:1.7;max-width:72em;font-size:12.5px}
/* 팀 점수 카드 */
.teams span{display:inline-flex;align-items:baseline;gap:6px;padding:6px 14px 6px 12px;border-radius:var(--r);background:var(--surface-2);border:1px solid var(--grid);border-left:4px solid currentColor;white-space:nowrap;font-weight:600}
.teams span b{line-height:1}
.teams .win{font-style:normal;font-size:11px;font-weight:800;letter-spacing:.02em;padding:2px 7px;border-radius:999px;background:currentColor;align-self:center}
.teams .win i{font-style:normal;color:var(--surface-1)}
/* 탭: 글자가 세로로 쪼개지지 않게, 고른 탭은 색으로 + 굵게 */
.tabs{flex-wrap:wrap;align-items:center;row-gap:6px}
.tabs>button{white-space:nowrap;min-height:34px;padding:6px 16px;font-weight:600;border-radius:8px}
.tabs>button.on{box-shadow:inset 0 -3px 0 var(--tabonb)}
.panes{white-space:nowrap;flex-wrap:nowrap}.panes button{white-space:nowrap;min-height:30px}
/* 표: 머리 줄 고정, 값 600 굵기, 최고값은 밑줄 띠까지 (밝은 테마에서도 보이게) */
.board th{font-weight:600;letter-spacing:-.01em;vertical-align:bottom;line-height:1.25}
.board td{font-weight:600}
.board td.who{font-weight:700;font-size:15px;line-height:1.25}
.board td.top{font-weight:800;box-shadow:inset 0 -3px 0 var(--hi)}
.board td.dash{opacity:.7}
.board tr.hr td.db{background-image:linear-gradient(to left,color-mix(in srgb,var(--text-secondary) 55%,transparent) var(--p),transparent var(--p))!important;background-size:calc(100% - 10px) 3px!important;background-position:right 5px bottom 2px!important;background-repeat:no-repeat!important}   /* in-cell bar: this value against the best of the ten */
.board tr.hr td:last-child{white-space:nowrap}
.board .tog{min-height:30px}
.board .pick{min-width:30px;min-height:30px}
.legend div{min-height:26px}
#panel .phead b{font-size:17px}
.fold{min-height:44px}
@media (min-width:1024px){
 .toprow{flex-wrap:wrap;align-items:center;gap:10px 20px;margin:4px 0 12px}
 .toprow .teams{gap:10px;flex:none}
 .toprow .tabs{flex:1 1 auto}
 #tl{flex:1 1 100%;min-width:0;order:3;margin-top:2px;background:var(--surface-2);border:1px solid var(--grid);border-radius:var(--r);padding:18px 8px 6px;box-sizing:content-box}
 .board thead th,.board tr:first-child>th{position:sticky;top:0;z-index:2;background:var(--stick);box-shadow:0 1px 0 var(--grid)}
}
@media (max-width:1023px),(max-height:500px) and (max-width:1100px){
 .tabs>button{min-height:40px;padding:6px 12px}
 .board .tog,.board .pick,.bstrip button{min-height:36px}
 h1#title{font-size:16px}
 .teams span{padding:4px 10px}
 #zoom{position:static!important;display:flex;flex-wrap:wrap;justify-content:flex-end;gap:4px;margin:0 0 8px;order:0}
 #zoom button{min-height:34px}
 .teams{display:flex;flex-wrap:wrap;gap:6px}.teams span{flex:1 1 auto}
}
/* PC layout in a narrow window (the 2D replay's panel): numbers stay on one line */
@media (min-width:1024px) and (max-width:1240px){.board:not(.tal):not(.tp) td{white-space:nowrap}.board:not(.tal):not(.tp) tr.hr td{padding-left:4px;padding-right:5px;font-size:13.5px}.board:not(.tal):not(.tp) th{padding:4px 5px;font-size:11.5px}.board tr.hr td:first-child{width:50px;padding:0!important}.board .por{width:50px;height:42px}.board .tog{padding:4px 7px}.board td.who small{max-width:96px;overflow:hidden;text-overflow:ellipsis}}
@media (min-width:1024px) and (max-width:1400px){#zoom{position:static!important;justify-content:flex-end;margin:0 0 6px}}
#zl{font-size:12.5px}#zl select,#shot select{font:inherit;color:inherit;background:var(--surface-2);border:1px solid var(--grid);border-radius:8px;padding:5px 6px}#zl option,#shot option{background:var(--surface-2);color:var(--text-primary)}
#shot{position:fixed;inset:0;z-index:60;background:#0009;display:flex;align-items:flex-start;justify-content:center;padding:4vh 12px;overflow:auto}#shot[hidden]{display:none}html:not(.embed) #scrap-bar~* #shot,html:not(.embed) body:has(#scrap-bar) #shot{padding-top:62px}
#shot .box{position:relative;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);border-radius:12px;padding:16px 18px;width:min(900px,100%);box-sizing:border-box}
#shot h3{margin:0 0 10px;font-size:17px}#shot .x{position:absolute;right:12px;top:12px}
#shot .shr{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 10px;font-size:13px}#shot .shr>b{min-width:48px}
#shot button{min-height:34px;padding:5px 12px;border-radius:8px}#shot button[disabled]{opacity:.4;cursor:default}#shot button.on{font-weight:700;border-color:var(--hi);box-shadow:inset 0 -3px 0 var(--hi)}
#shot label{display:inline-flex;gap:5px;align-items:center;cursor:pointer}#shm{color:var(--text-secondary)}
#shp{max-height:56vh;overflow:auto;border:1px solid var(--grid);border-radius:8px;background:repeating-conic-gradient(#8883 0 25%,transparent 0 50%) 0 0/18px 18px}#shp img{display:block;max-width:100%;margin:0 auto}
</style></head>
<body><div class="viz-root">
<div id="zoom"><label id="zl"><span id="zlt">글자</span> <select id="zs"><option value="0.7">70%</option><option value="0.8">80%</option><option value="0.9">90%</option><option value="1">100%</option><option value="1.1">110%</option><option value="1.2">120%</option><option value="1.3">130%</option><option value="1.4">140%</option><option value="1.5">150%</option><option value="1.6">160%</option><option value="1.7">170%</option><option value="1.8">180%</option></select></label><button id="langb" title="언어 / Language">English</button><button id="themeb" title="다크/라이트 · Dark/Light">☀</button><button id="undob" disabled title="되돌리기 (Ctrl+Z)">↶ 되돌리기</button><button id="snapb">그림 복사</button><button id="covb">집계 범위</button></div>
<h1 id="title">__TITLE__</h1>
<div id="checkbox">__CHECK__</div>
<div id="cov"></div><div class="toprow"><div class="teams" id="teams"></div><div class="tabs" id="tabs"></div><div id="tl" class="tlx"></div></div>
<div class="row sub rng" id="range"></div>
<div class="wrap"><div class="left"><div class="row sub" id="cmpbar"></div><div id="bmbar"></div><div id="heropick"></div><table class="board" id="tstat"></table><table class="board" id="board"></table></div><div id="stairbox" hidden></div>
<div id="panel" style="display:none"><div class="phead" id="phead"></div>
<div class="row"><div class="row" id="metrics"></div><div class="row sub" id="dims"></div></div>
<div class="mnote" id="mnote"></div><div class="mform" id="mform"></div>
<div class="main">
 <div class="pane big"><h2 id="t1"></h2><div class="donut" id="d1"></div><div class="legend" id="l1"></div></div>
 <div class="pane side"><h2 id="t2"></h2><div class="donut" id="d2"></div><div class="legend" id="l2" hidden></div><div class="detail" id="detail"></div></div>
</div><div id="more"></div><div id="cmp" style="display:none"></div></div></div>
<div class="note" id="note">엔진의 효과 기록(죽은 원인 화면의 원본)을 경기 전체로 늘려 모은 값. 왼쪽 도넛 조각을 누르면 가운데 도넛이 그 조각을 반대 기준(기술↔대상)으로 나누고,
가운데 조각을 누르면 오른쪽에 그 둘이 겹친 기록이 나옴. <b>보정 켬</b>: 막대 밑 가는 띠 = 추정 나눔(XML 기본값×레벨 / 고른 특성 / 공격자 강화 / 대상 방어·감소 / 기타, 빗금 = 깎인 몫) — 영웅끼리 피해와 영웅 치유만.
<b>보정 끔</b>: 게임 기록 그대로만. (옛 파일의 "일반 공격 추가분 (추정)" = 영웅 기본 공격력을 넘은 몫을 합친 추정치.)
"특성" 표시는 그 피해를 시작한 것이 특성일 때. 기술 이름은 번호→이름 보정표로 붙였고 일부는 빗나갈 수 있음(영문 그대로 보이는 것).</div>
<div id="tip"></div>
<div id="why" hidden><div class="box"><button class="x" id="wx">닫기 ✕</button><h3 id="wt"></h3><div class="wl" id="wl1">왜 확실하지 않나</div><p id="ww"></p><div class="wl" id="wl2">어떻게 추산했나</div><p id="wh"></p></div></div>
</div>
<script>
let D=__DATA__;
// language: ?lang= (the program passes its own), else the last choice, else the browser's; the data carries both
let LANG=(()=>{const q=new URLSearchParams(location.search).get("lang");let s=null;try{s=localStorage.getItem("donut.lang")}catch(e){}
 if(q==="ko"||q==="en"){try{localStorage.setItem("donut.lang",q)}catch(e){}return q}return s||((navigator.language||"ko").startsWith("ko")?"ko":"en")})();
const tr=(k,e)=>LANG==="en"?e:k,hn=h=>LANG==="en"&&h.ne?h.ne:h.name,TN=i=>i?tr("빨강팀","Red team"):tr("파랑팀","Blue team"),TS=i=>i?tr("빨강","Red"):tr("파랑","Blue");
const by=x=>LANG==="en"?"by "+x:x+"별",By=x=>LANG==="en"?"By "+x:x+"별",OFW=p=>tr("전체의 "+p,p+" of whole"),WHYD=()=>LANG==="en"&&D.whyE?D.whyE:D.why;
const NOTE=m=>LANG==="en"&&m.ne?m.ne:m.note,KL=d=>LANG==="en"&&d.ke?d.ke:d.killers,TLN=x=>LANG==="en"&&x.ne?x.ne:x.name;
const NOTE_KO=document.getElementById("note").innerHTML,NOTE_EN="Values from the engine's effect records (the source of the death recap), kept for the whole game. Clicking a slice of the left donut splits it the other way (skill ↔ target) in the middle donut; clicking a middle slice lists the records where both meet on the right. <b>Estimates on</b>: the thin strip under a bar = the estimated split (XML base × level / picked talents / attacker buffs / target armor etc. / other; hatched = cut) — hero-vs-hero damage and hero healing only. <b>Off</b>: the game's records only. (Older files: \"Basic attack bonus (est.)\" = what went past the hero's base attack damage, an estimate.) \"Talent\" marks damage started by a talent. Skill names come from an effect-number table and a few may be off (shown as raw ids).";
function applyLang(){document.documentElement.lang=LANG;const t=(id,k,e)=>{const x=document.getElementById(id);if(x)x.textContent=tr(k,e)};t("snapb","그림 복사","Copy picture");t("undob","↶ 되돌리기","↶ Undo");{const u=document.getElementById("undob");if(u)u.title=tr("되돌리기 (Ctrl+Z)","Undo (Ctrl+Z)")}t("covb","집계 범위","What is counted");if(document.getElementById("cov")&&document.getElementById("cov").style.display==="block")covShow();
 t("zlt","글자","Text");t("wx","닫기 ✕","Close ✕");t("wl1","왜 확실하지 않나","Why it is not certain");t("wl2","어떻게 추산했나","How it was estimated");
 document.getElementById("langb").textContent=LANG==="en"?"한국어":"English";document.getElementById("note").innerHTML=LANG==="en"?NOTE_EN:NOTE_KO;
 if(window.loaderLang)loaderLang()}
const MET=[["hero","영웅 피해","대상","Hero damage","target"],["kdmg","처치로 이어진 피해","대상","Damage into kills","target"],["xp","경험치","대상","Experience","target"],["siege","공성 피해","대상","Siege damage","target"],["merc","용병 피해","대상","Merc damage","target"],["healed","치유","받은 쪽","Healing","recipient"],["self","자신 치유","대상","Self healing","target"],["taken","받은 피해","때린 쪽","Damage taken","attacker"],["cch","강한 제어","대상","Hard CC","target"],["ccs","약한 제어","대상","Soft CC","target"],["hcut","막은 치유","못 받은 적","Healing prevented","enemy denied"]];
const COLORS=["--s1","--s2","--s3","--s4","--s5","--s6","--s7","--s8"];
const css=v=>getComputedStyle(document.querySelector('.viz-root')).getPropertyValue(v).trim();
const WC={};
function colorsFor(){for(const k in WC)delete WC[k];let wi=0;D.heroes.forEach(h=>{WC[h.name]=COLORS[wi++%8]});
 ["자신","돌격병·구조물","용병·중립","기타","적 영웅"].forEach(n=>WC[n]="--muted")}
const WCAT={"구조물":"--s4","돌격병":"--s1","용병":"--s6","소환수":"--s7","기타 (전장 목표 등)":"--s5","적 영웅":"--s2","시간":"--s8","팀":"--muted"};
let cur={h:null,m:"hero",dim:0,a:null,b:null,tab:"stat",dj:null,rg:{mode:"all",lo:0,hi:5},rel:false,vm:"abs",view:null,sel:new Set(),cdim:2,cd2:0,ca:[null,null],keepH:null,sv:false,lt:20,adj:true,sc:4,scum:false,more:[],side:{}};
// more donuts: other heroes shown under the first one, each with its own clicked slices ({h,a,b}); same stat / range
const inMore=i=>cur.more.some(s=>s.h===i),addMore=ids=>{ids.forEach(i=>{if(i!==cur.h&&!inMore(i))cur.more.push({h:i,a:null,b:null})})};
const fmt=n=>n.toLocaleString("ko-KR");
const img=k=>k&&D.icons[k]?`<img class="ic" src="${D.icons[k]}" alt="">`:"",
 imgP=(k,any)=>k&&D.icons[k]?img(k):any?'<span class="ic noic"></span>':"",anyIc=(dim,it)=>it.some(x=>{const k=icon(dim,x.k);return k&&D.icons[k]});
const tip=document.getElementById("tip");
function showTip(e,t){const z=zf();tip.style.display="block";tip.innerHTML=t;const w=tip.offsetWidth,h=tip.offsetHeight,W=innerWidth/z,H=innerHeight/z;
 let x=e.clientX/z+12,y=e.clientY/z+12;if(x+w>W-4)x=Math.max(4,e.clientX/z-w-12);if(y+h>H-4)y=Math.max(4,e.clientY/z-h-12);tip.style.left=x+"px";tip.style.top=y+"px"}
document.addEventListener("touchstart",e=>{if(!(e.target.closest&&e.target.closest("path.slice,.bar")))hideTip()},{passive:true});
function hideTip(){tip.style.display="none"}
let Z=1;const zf=()=>{const r=document.querySelector(".viz-root");return r.getBoundingClientRect().width/(r.offsetWidth||1)||1};
// "보정 계산식": how the shown numbers came from the records (whole game, the selected hero)
const FX=(y,n)=>`<details class="fx"><summary>${tr("추정 모델 · 고려 / 안 고려","Estimate model · in / out")}</summary><div><b class="y">${tr("고려","Weighed")}</b><ul>${y.map(x=>"<li>"+x+"</li>").join("")}</ul><b class="n">${tr("안 고려","Not weighed")}</b><ul>${n.map(x=>"<li>"+x+"</li>").join("")}</ul></div></details>`;
function formula(m){if(!m||cur.tab==="death")return "";const hd0=`<b>${tr("보정 계산식","How it is computed")}</b> `;
 if(cur.m==="self"&&m.split){const f=v=>fmt(Math.round(v)),all=m.rows.reduce((s,r)=>s+r[2],0);
  if(!ADJ()){const rw=(m.raw||m.rows).reduce((s,r)=>s+r[2],0);return hd0+tr(`보정 끔: 치유 기록 그대로 — 대상은 모두 자신 (합계 ${f(rw)})`,`off: the heal records as they are — every target is self (${f(rw)})`)}
  return hd0+(
   tr(`대상 = 추정: 때려서 생긴 회복 ${f(m.moved)} 를 같은 기술·같은 15초에 때린 대상별 피해 비율로 나눔. 나머지 ${f(all-m.moved)} 는 자신(재생·보호막 등 때리지 않고 생긴 회복)이나 회피로 막은 공격을 한 쪽`,`target = estimate: healing that came from hitting (${f(m.moved)}) split by the damage that skill dealt to each target in the same 15 s; the rest (${f(all-m.moved)}) stays on self (regen, shields etc.) or on whoever's attack was blocked`))
   +FX([tr("같은 기술·같은 15초 칸에 영웅·구조물·돌격병·용병에게 준 피해 비율","the skill's damage to heroes / structures / minions / mercenaries in the same 15 s slot"),tr("그 칸에 피해가 없으면 그 기술의 경기 전체 대상 비율","no hit in that slot → the skill's whole-game target split"),tr("합계·기술별 값은 그대로 (대상만 나눔)","totals and per-skill values unchanged (only the target is split)")],
     [tr("대상마다 다른 흡혈률 (예: 영웅을 때릴 때만 더 회복하는 특성)","life steal that differs by target (e.g. a talent that heals more off heroes)"),tr("방어력으로 깎이기 전·후 차이","armor before / after"),tr("15초 칸 안의 정확한 순서","the exact order inside a 15 s slot"),tr("피해와 관계없는 회복은 나누지 않음","healing unrelated to damage is not split")])}
 if(cur.m==="hcut")return hd0+tr("막은 치유 = 치유 감소가 걸린 동안 적이 받은 치유 × 감소율 ÷ (1 − 감소율)","prevented = healing the enemy got while the reduction was on × cut ÷ (1 − cut)")
  +FX([tr("치유 감소를 건 공격이 맞은 순간과 지속시간·감소율 (게임 XML)","when the hit that puts it on landed, its duration and cut (game XML)"),tr("여럿이 겹치면 감소율을 더하고 각자의 몫으로 나눔","overlapping reductions add up and are shared by their cuts"),tr("100% 막는 것은 같은 치유의 평소 양","a 100% cut: the usual amount of the same heal")],
   [tr("자연 재생이 줄어든 몫","natural regeneration lost"),tr("정화·저지 불가로 일찍 풀린 감소","reductions cleansed early"),tr("아직 실제 경기로 확인 못 한 영웅 (가로쉬·데하카·말티엘·발리라·D.Va 등)","heroes not checked in real games yet (Garrosh, Dehaka, Malthael, Valeera, D.Va ...)")]);
 if(!m.raw)return "";
 const sum=a=>a.reduce((s,r)=>s+r[2],0),nr=r=>D.sk[r[0]]&&/^\((기록 없음|점수 합계)\)/.test(D.sk[r[0]].n),f=v=>fmt(Math.round(v)),X=sum(m.rows),raw=m.raw.filter(r=>!nr(r)),Y=sum(raw),Z=sum(m.raw)-Y;
 const off=!ADJ(),hd=`<b>${tr("보정 계산식","How it is computed")}</b> `;
 if(m.est==="scaled"){if(!(Y>0))return hd+tr(`잡힌 기록 없음 → 점수 합계 ${f(X)} 를 한 조각으로`,`no records caught → the score total ${f(X)} as one slice`);
  const k=(X/Y).toFixed(3),same=Math.abs(X/Y-1)<0.005&&Z<=Math.max(1,X*0.005)?`<span class="same">${tr(" — 이 항목은 기록이 점수를 거의 다 잡아서 보정 켜도 꺼도 사실상 같음"," — the records caught almost the whole score here, so on and off are practically the same")}</span>`:"";return hd+same.replace(/^ — /,"")+(same?"<br>":"")+(off?tr(`보정 끔: 잡힌 기록 ${f(Y)} + 기록 없음 ${f(Z)} = 점수 ${f(Y+Z)} (보정 켜면 각 기록 × ${k})`,`off: records caught ${f(Y)} + no record ${f(Z)} = score ${f(Y+Z)} (on: each record × ${k})`)
   :tr(`보이는 값 = 잡힌 기록 × (점수 합계 ${f(X)} ÷ 잡힌 기록 합계 ${f(Y)}) = 기록 × ${k}`,`shown = record × (score total ${f(X)} ÷ records caught ${f(Y)}) = record × ${k}`)
   +(cur.m==="siege"?tr(" — 공성은 구조물·돌격병·소환수·기타 종류마다 따로 맞춤(위 배율은 평균)"," — siege is matched per kind: structures / minions / summons / other (the factor above is the average)"):""))
   +(off?"":FX([tr("게임 점수 합계 (정답으로 둠)","the game's score total (taken as truth)"),tr("잡힌 기록의 기술·대상·시간 비율","the skill / target / time split of the records caught"),tr("공성은 종류(구조물·돌격병·소환수·기타)마다 따로","siege: each kind on its own")],
     [tr("빠진 기록이 특정 기술·대상·시간에 몰렸을 가능성 — 모두 같은 배율","records missing more for one skill / target / time — one factor for all"),tr("기록이 하나도 없는 몫의 출처","where shares with no record came from")]))}
 if(m.est==="cc"){const sec=v=>(Math.round(v*10)/10)+tr("초","s");return hd+(off?tr(`보정 끔: 게임 점수의 종류별 합계만 (합계 ${sec(sum(m.raw))})`,`off: the score's totals by kind only (${sec(sum(m.raw))})`)
  :tr(`기술·대상별 = 적 영웅 적중 수 × XML 의 군중 제어 지속시간 → 종류(기절·이동 불가·침묵)마다 점수 합계에 맞춰 늘리거나 줄임 (합계 ${sec(X)})`,`by skill / target = enemy-hero hits × the CC duration in the XML → scaled per kind (stun / root / silence) to the score (total ${sec(X)})`)
  +(off?"":FX([tr("적 영웅 적중 수","enemy-hero hits"),tr("XML 의 군중 제어 지속시간 (레벨·특성 반영)","the CC duration in the XML (level / talents)"),tr("종류(기절·이동 불가·침묵 등)별 게임 점수 합계","the score's total per kind (stun / root / silence ...)")],
     [tr("강인함·군중 제어 감소·정화로 줄어든 시간 — 점수에 맞추며 평균으로만 반영","tenacity / CC reduction / cleanse — only on average through the score"),tr("겹쳐 걸린 군중 제어의 중복 시간","overlapping CC"),tr("대상이 죽어 일찍 끝난 군중 제어","CC cut short by death")])))}
 if(cur.m==="hero")return hd+(off?tr(`보정 끔: 기록 그대로 ${f(sum(m.raw))} (일반 공격은 나누지 않음)`,`off: the records as they are ${f(sum(m.raw))} (basic attacks unsplit)`)
  :tr(`합계 = 기록 그대로 ${f(X)}. 막대 밑 띠만 추정: 기본(XML 기본값 × 레벨 성장) / 특성 / 공격자 강화 / 대상 방어·감소 / 기타 = 나머지`,`total = the records ${f(X)}. Only the strip under a bar is estimated: base (XML base × level scaling) / talents / attacker buffs / target armor etc. / other = the rest`)
  +(off?"":FX([tr("XML 기본값 × 레벨 성장","XML base × level scaling"),tr("고른 특성","picked talents"),tr("공격자 강화 (공격력·주문력 증가)","attacker buffs (attack / spell power)"),tr("대상 방어력·피해 감소","target armor / damage reduction")],
     [tr("버프가 켜지고 꺼진 정확한 순간 — 맞지 않는 몫은 '기타'","the exact moment buffs start / end — what doesn't fit goes to 'other'"),tr("기록에 없는 숨은 배율","hidden multipliers not in the records")])));
 return ""}
// light / dark: the site's bar decides there (html data-theme), here the button (else the system's choice)
let TH=(()=>{try{const s=localStorage.getItem("donut.theme");if(s)return s}catch(e){}return matchMedia("(prefers-color-scheme: light)").matches?"light":"dark"})();
function applyTheme(){if(window.DONUT_SITE)TH=document.documentElement.getAttribute("data-theme")==="light"?"light":"dark";const l=TH==="light";
 document.querySelector(".viz-root").classList.toggle("light",l);document.body.style.background=l?"#f4f5fa":"#0d0b20";
 const b=document.getElementById("themeb");b.textContent=l?"☾":"☀";b.style.display=window.DONUT_SITE?"none":""}
document.getElementById("themeb").onclick=()=>{TH=TH==="light"?"dark":"light";try{localStorage.setItem("donut.theme",TH)}catch(e){}applyTheme()};
if(window.DONUT_SITE)new MutationObserver(applyTheme).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});
applyTheme();
// "그림 복사": the page as it looks now, or only some of its parts, as a PNG — drawn through an SVG foreignObject, so
// the icons are put in as data first (an outside image would not show in it). To the clipboard, or to a file.
const SHP=[["head","경기 정보·팀 점수","Game and team scores",["title","checkbox","teams"]],["tl","사건 막대","Event bar",["tl"]],["board","점수판","Scoreboard",["bmbar","tstat","board"]],["donut","도넛","Donuts",["panel"]],["stair","누적 그래프","Growth chart",["stairbox"]]];
const shSeen=id=>{const e=document.getElementById(id);return !!e&&e.offsetHeight>0&&e.offsetWidth>0},shAvail=()=>SHP.filter(p=>p[3].some(shSeen)).map(p=>p[0]);
const SHD={},shData=u=>SHD[u]||(SHD[u]=fetch(u).then(r=>{if(!r.ok)throw 0;return r.blob()}).then(b=>new Promise(ok=>{const fr=new FileReader();fr.onload=()=>ok(fr.result);fr.readAsDataURL(b)})).catch(()=>""));
function shRange(){const g=cur.rg,f=v=>Math.floor(v/60)+":"+String(Math.floor(v%60)).padStart(2,"0");
 if(g.mode==="all")return tr("범위: 경기 전체","Range: whole game");if(g.mode==="time")return tr("범위: ","Range: ")+f(g.lo*60)+" ~ "+f(g.hi*60);
 const n=document.querySelector("#range .now");return tr("범위: ","Range: ")+(n?n.textContent:"")}
// parts: null = the whole page as shown; else the parts' keys. o: {k: size, cap: name and range on top, clear: no background}
async function shDraw(parts,o){const root=document.querySelector(".viz-root");
 root.classList.add("snapping");const W0=root.scrollWidth,pw=document.getElementById("panel").offsetWidth,sw=document.getElementById("stairbox").offsetWidth,cl=root.cloneNode(true);root.classList.remove("snapping");
 const src=[...root.querySelectorAll("img,image")],dst=[...cl.querySelectorAll("img,image")];
 dst.forEach((e,i)=>e._u=e.getAttribute(e.tagName.toLowerCase()==="img"?"src":"href")||src[i].getAttribute("xlink:href")||"");
 const ss=[...root.querySelectorAll("select")];[...cl.querySelectorAll("select")].forEach((e,i)=>[...e.options].forEach((x,k)=>k===ss[i].selectedIndex?x.setAttribute("selected",""):x.removeAttribute("selected")));
 cl.querySelectorAll("#zoom,#loadbar,#tip,#why,#empty,#cov,#shot,script").forEach(e=>e.remove());
 let W=W0;
 if(parts){const keep=new Set(SHP.filter(p=>parts.includes(p[0])).flatMap(p=>p[3])),q=id=>cl.querySelector("#"+id),drop=id=>{const e=q(id);if(e)e.remove()};
  SHP.flatMap(p=>p[3]).forEach(id=>{if(!keep.has(id))drop(id)});["tabs","range","note","cmpbar","heropick"].forEach(drop);
  if(!keep.has("board")&&cl.querySelector(".left"))cl.querySelector(".left").remove();
  const body=["board","donut","stair"].filter(k=>parts.includes(k)),wr=cl.querySelector(".wrap");
  if(!body.length)wr.remove();else if(body.length===1){wr.style.display="block";const one=body[0]==="donut"?pw:body[0]==="stair"?sw:0;if(one&&!MOB())W=Math.min(W0,one+32);[...wr.children].forEach(e=>{if(e.id)e.style.width="100%";e.style.maxWidth="none";e.style.margin="0"})}
  [...cl.children].forEach(e=>{if(e.id&&!keep.has(e.id)&&!["title","checkbox"].includes(e.id)&&!e.querySelector("#"+[...keep].join(",#")))e.remove()})}
 if(o.cap&&D){const c=document.createElement("div");c.style.cssText="font-size:13px;font-weight:600;margin:0 0 8px;color:var(--text-secondary)";
  c.textContent=(parts&&!parts.includes("head")?(D.replay||"")+"  ·  ":"")+shRange()+(parts&&parts.includes("donut")&&!parts.includes("board")&&cur.h!==null&&!CMP()?"  ·  "+hn(D.heroes[cur.h])+(D.heroes[cur.h].player?" ("+D.heroes[cur.h].player+")":""):"");
  const t=cl.querySelector("#checkbox")||cl.querySelector("#title");t?t.after(c):cl.prepend(c)}
 cl.style.cssText+=";zoom:1;min-height:0;box-sizing:border-box;width:"+W+"px;"+(parts?"padding:12px 16px;":"")+(o.clear?"background:none;":"");
 // laid out once out of sight, under the page's own width: that gives its height
 const host=document.createElement("div");host.style.cssText="position:absolute;left:-99999px;top:0;width:"+W+"px;visibility:hidden";host.append(cl);document.body.append(host);
 let H,w;try{H=Math.ceil(cl.getBoundingClientRect().height);w=Math.max(W,parts?0:cl.scrollWidth)}finally{host.remove()}
 await Promise.all(dst.map(async e=>{const at=e.tagName.toLowerCase()==="img"?"src":"href",u=e._u;e.removeAttribute("loading");if(u&&!u.startsWith("data:")){const d=await shData(new URL(u,location.href).href);if(d)e.setAttribute(at,d);else e.remove()}}));
 const st=document.createElement("style");st.textContent=[...document.querySelectorAll("style")].map(x=>x.textContent).join("\n");cl.prepend(st);
 // the SVG is at least as large as the window, so the page's width rules choose the same layout; only the content is kept
 const vw=Math.max(innerWidth,w),vh=Math.max(innerHeight,H),svg=`<svg xmlns="http://www.w3.org/2000/svg" width="${vw}" height="${vh}"><foreignObject width="${vw}" height="${vh}">${new XMLSerializer().serializeToString(cl)}</foreignObject></svg>`;
 const im=new Image();await new Promise((ok,no)=>{im.onload=ok;im.onerror=()=>no(new Error("render"));im.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(svg)});
 const k=Math.min(o.k||2,Math.sqrt(36e6/(w*H))),c=document.createElement("canvas");c.width=Math.round(w*k);c.height=Math.round(H*k);
 const g=c.getContext("2d");if(!o.clear){g.fillStyle=TH==="light"?"#f4f5fa":"#0d0b20";g.fillRect(0,0,c.width,c.height)}g.scale(k,k);g.drawImage(im,0,0);
 return new Promise((ok,no)=>c.toBlob(b=>b?ok(b):no(new Error("png")),"image/png"))}
const SHO=(()=>{const d={parts:null,k:2,cap:true,clear:false};try{return Object.assign(d,JSON.parse(localStorage.getItem("donut.shot")||"{}"))}catch(e){return d}})();
const shName=()=>((D&&D.replay)||"stats")+(cur.h!==null&&D?" - "+hn(D.heroes[cur.h]):"")+".png";
let shLast=null,shSeq=0;
function shOpen(){if(!D)return;let el=document.getElementById("shot");if(!el){el=document.createElement("div");el.id="shot";document.querySelector(".viz-root").append(el);
  el.onclick=e=>{if(e.target===el)shClose()};addEventListener("keydown",e=>{if(e.key==="Escape"&&!el.hidden){e.stopImmediatePropagation();shClose()}},true)}
 el.hidden=false;const av=shAvail();
 // what was chosen last time, if it is on the screen now; else the open donut, else everything
 const want=SHO.parts&&SHO.parts.filter(k=>av.includes(k));let parts=want&&want.length?want:null;
 el.innerHTML=`<div class="box"><button class="x" id="shx">${tr("닫기 ✕","Close ✕")}</button><h3>${tr("그림 복사","Copy picture")}</h3>
 <div class="shr"><b>${tr("넣을 것","Include")}</b><button data-p="">${tr("화면 전체","Whole page")}</button>${SHP.map(p=>`<button data-p="${p[0]}"${av.includes(p[0])?"":` disabled title="${tr("지금 화면에 없음 — 보기에서 켜거나 영웅을 열면 고를 수 있음","Not on the page now: turn the view on or open a hero first")}"`}>${tr(p[1],p[2])}</button>`).join("")}</div>
 <div class="shr"><b>${tr("크기","Size")}</b><select id="shk">${[[1,"보통 (1배)","Normal (1×)"],[2,"선명 (2배)","Sharp (2×)"],[3,"아주 선명 (3배)","Very sharp (3×)"]].map(x=>`<option value="${x[0]}"${SHO.k===x[0]?" selected":""}>${tr(x[1],x[2])}</option>`).join("")}</select>
  <label><input type="checkbox" id="shc"${SHO.cap?" checked":""}> ${tr("경기 이름·범위 적기","Write the game and range")}</label><label><input type="checkbox" id="sht"${SHO.clear?" checked":""}> ${tr("배경 투명","No background")}</label></div>
 <div class="shr"><button id="shcopy" class="on">${tr("복사","Copy")}</button><button id="shsave">${tr("PNG 파일로 저장","Save as PNG")}</button><span id="shm"></span></div>
 <div id="shp"></div></div>`;
 const q=x=>document.getElementById(x),msg=t=>{q("shm").textContent=t};
 const keep=()=>{SHO.parts=parts;SHO.k=+q("shk").value;SHO.cap=q("shc").checked;SHO.clear=q("sht").checked;try{localStorage.setItem("donut.shot",JSON.stringify(SHO))}catch(e){}};
 const make=()=>{const n=++shSeq;el.querySelectorAll("[data-p]").forEach(b=>b.classList.toggle("on",b.dataset.p?!!parts&&parts.includes(b.dataset.p):!parts));msg(tr("그리는 중…","Drawing…"));
  shLast=shDraw(parts,SHO);shLast.then(b=>{if(n!==shSeq)return;const i=new Image();i.onload=()=>{if(n!==shSeq)return;q("shp").replaceChildren(i);msg(`${i.naturalWidth}×${i.naturalHeight} · ${b.size>1e6?(b.size/1e6).toFixed(1)+"MB":Math.round(b.size/1e3)+"KB"}`);setTimeout(()=>URL.revokeObjectURL(i.src),60000)};i.src=URL.createObjectURL(b)}).catch(e=>{if(n===shSeq)msg(tr("그리지 못했습니다: ","Could not draw it: ")+e.message)})};
 el.querySelectorAll("[data-p]").forEach(b=>b.onclick=()=>{const p=b.dataset.p;if(!p)parts=null;else{parts=parts?parts.includes(p)?parts.filter(x=>x!==p):[...parts,p]:[p];if(!parts.length)parts=null}keep();make()});
 ["shk","shc","sht"].forEach(x=>q(x).onchange=()=>{keep();make()});q("shx").onclick=shClose;
 q("shcopy").onclick=async()=>{try{await navigator.clipboard.write([new ClipboardItem({"image/png":shLast})]);msg(tr("✔ 복사했습니다 — 카톡·디스코드·글쓰기 창에 Ctrl+V","✔ Copied: paste it with Ctrl+V"))}
  catch(e){msg(tr("브라우저가 복사를 막았습니다 — 아래 그림을 오른쪽 클릭(폰은 길게) → 이미지 복사, 또는 파일로 저장","The browser blocked copying: right-click (long-press) the picture below → Copy image, or save it"))}};
 q("shsave").onclick=async()=>{try{const b=await shLast,a=document.createElement("a");a.href=URL.createObjectURL(b);a.download=shName();document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),5000)}catch(e){}};
 make()}
function shClose(){const el=document.getElementById("shot");if(el)el.hidden=true;shSeq++;shLast=null}
document.getElementById("snapb").onclick=shOpen;
// "집계 범위": per hero, every ability and talent — counted from the records for certain, estimated, or not known
// (coverage.json, judged from the game's data: does the effect leave a record, does it add to a score)
const COVALL=__COVALL__;
const COVS={ok:["확실","Certain","기록에 그대로 남음 — 정확히 집계","left in the records — counted exactly"],
 est:["추정","Estimated","일부만 기록되거나(군중 제어·특성 보너스·기록 안 되는 부분) 추산함","partly recorded (crowd control, talent bonuses, unrecorded parts): estimated"],
 none:["모름","Unknown","점수엔 들어가지만 기록이 없음 — '(기록 없음)' 조각의 후보","adds to the score but leaves no record — a candidate of the '(no record)' slice"],
 na:["해당 없음","Not measured","피해·치유·군중 제어가 없음(이동·시야·마나·재사용 등)","no damage / healing / crowd control (movement, vision, mana, cooldowns ...)"]};
const COVW={rec:["기록됨","recorded"],unrec:["기록 안 되는 부분 있음","has unrecorded parts"],cc:["군중 제어 시간 추정","CC time estimated"],in:["기술 합계에 포함(이 특성 몫만 따로 못 나눔)","inside the ability's total (this talent's share not separable)"]};
const IC=k=>k?(D&&D.icons&&D.icons[k])||"https://hotscrap.com/cdn/images/"+k:"";
// the table's state (kept between visits): whose rows — this game's ten (+ picked), every hero, or only the picked
// ones — which kinds of icons, a name search, icons or a named list (2026-12-09: "모든 영웅 집계범위도 · 원하는 영웅 ·
// 여러 영웅 · 확실/추정/모름 필터")
const COV=(()=>{const d={scope:"game",pick:[],st:["ok","est","none","na"],q:"",mode:"grid",pk:false};try{return Object.assign(d,JSON.parse(localStorage.getItem("donut.cov")||"{}"))}catch(e){return d}})();
const covSave=()=>{try{localStorage.setItem("donut.cov",JSON.stringify(COV))}catch(e){}};
const COVK=["ok","est","none","na"],COVC=new Proxy({},{get:(_,k)=>(document.querySelector(".viz-root.light")?{ok:"#178a48",est:"#9a6400",none:"#d0343f",na:"#6c6890"}:{ok:"#4fd18b",est:"#ffd27a",none:"#ff6b6b",na:"#8a85b0"})[k]}),COVG={ok:"✔",est:"≈",none:"✕",na:"–"};
function covIcon(c){const [k,n,ne,ic,w,st,why,pk,seen]=c,nm=LANG==="en"?ne:n,s=COVS[st]||COVS.na;
 const tip=`<b>${nm}</b>${k==="t"?` <span style="color:var(--text-secondary)">${tr(w+"레벨 특성","level "+w+" talent")}</span>`:""}<br><span style="color:${COVC[st]||COVC.na}">${COVG[st]||"–"} ${tr(s[0],s[1])}</span> — ${tr(s[2],s[3])}`+(why&&why.length?"<br>"+why.map(x=>COVW[x]?tr(COVW[x][0],COVW[x][1]):x).join(", "):"")+(pk?"<br>"+tr("이 경기에서 고름","picked this game"):"")+(seen?"<br>"+tr("이 경기 기록 있음","in this game's records"):"");
 return `<span class="cvi ${st}${pk?" pk":""}" data-tip="${tip.replace(/"/g,"&quot;")}">${ic&&IC(ic)?`<img src="${IC(ic)}" alt="" loading="lazy">`:`<i>${nm.slice(0,2)}</i>`}${st==="none"?"<b>✕</b>":""}</span>`}
function covName(c){const [k,n,ne,ic,w,st,,pk]=c,nm=LANG==="en"?ne:n;
 return `<span class="cvn ${st}${pk?" pk":""}">${covIcon(c)}<span>${nm}${k==="t"?`<small>${w}</small>`:""}</span></span>`}
function covSum(cv){const n={};cv.forEach(c=>n[c[5]]=(n[c[5]]||0)+1);return `<td class="cvsum">${COVK.filter(k=>n[k]).map(k=>`<span style="color:${COVC[k]}" title="${tr(COVS[k][0],COVS[k][1])}">${COVG[k]}${n[k]}</span>`).join(" ")}</td>`}
function covRow(name,team,icon,cv,all){const LV=[1,4,7,10,13,16,20],q=COV.q.trim().toLowerCase(),
  hit=c=>COV.st.includes(c[5]||"na")&&(!COV.pk||c[7]||c[0]==="a")&&(!q||all||(c[1]+" "+c[2]).toLowerCase().includes(q)),vis=cv.filter(hit);
 if(!vis.length)return "";
 const hc=`<td class="cvh">${icon?`<img class="por" src="${IC(icon)}" alt="" loading="lazy">`:""}<span>${name}</span></td>`;
 if(COV.mode==="list")return `<tr class="${team}">${hc}<td class="cvls" colspan="8">`+COVK.filter(k=>vis.some(c=>c[5]===k)).map(k=>`<div class="cvgrp"><em style="color:${COVC[k]}">${COVG[k]} ${tr(COVS[k][0],COVS[k][1])}</em>${vis.filter(c=>c[5]===k).map(covName).join("")}</div>`).join("")+`</td>${covSum(cv)}</tr>`;
 return `<tr class="${team}">${hc}<td class="cva">${vis.filter(c=>c[0]==="a").map(covIcon).join("")}</td>`+
  LV.map(l=>`<td class="cvl">${vis.filter(c=>c[0]==="t"&&c[4]===l).map(covIcon).join("")}</td>`).join("")+covSum(cv)+"</tr>"}
function covShow(){const el=document.getElementById("cov");el.style.display="block";
 const LV=[1,4,7,10,13,16,20],ALL=typeof COVALL==="object"&&COVALL?COVALL:{},G=D&&D.heroes?D.heroes:[],nm=u=>ALL[u][LANG==="en"?1:0];
 if(!G.length&&COV.scope==="game")COV.scope="all";
 COV.pick=COV.pick.filter(u=>ALL[u]);
 const unitOf=h=>Object.keys(ALL).find(u=>ALL[u][2]===h.icon),gu=new Map(G.map(h=>[unitOf(h),h]));   // this game's heroes by unit (their own rows know the picked talents)
 const row=u=>{const h=gu.get(u);if(h)return {u,name:hn(h),team:"t"+h.team,icon:h.icon,cv:h.cov||[]};const [ko,en,por,rows]=ALL[u];return {u,name:LANG==="en"?en:ko,team:"tx",icon:por,cv:rows.map(r=>[...r,0,0])}};
 const byName=(a,b)=>a.name.localeCompare(b.name);
 let R=COV.scope==="all"?Object.keys(ALL).map(row).sort(byName):COV.scope==="pick"?COV.pick.map(row):[...G.map(h=>({name:hn(h),team:"t"+h.team,icon:h.icon,cv:h.cov||[],u:unitOf(h)})),...COV.pick.filter(u=>!gu.has(u)).map(row)];
 const q=COV.q.trim().toLowerCase(),heroHit=r=>q&&(r.name+" "+(ALL[r.u]?ALL[r.u][0]+" "+ALL[r.u][1]:"")).toLowerCase().includes(q);
 const cnt={};R.forEach(r=>r.cv.forEach(c=>{if(!q||heroHit(r)||(c[1]+" "+c[2]).toLowerCase().includes(q))cnt[c[5]]=(cnt[c[5]]||0)+1}));
 const body=R.map(r=>covRow(r.name,r.team,r.icon,r.cv,heroHit(r))).join(""),shown=(body.match(/<tr /g)||[]).length;
 const B=(k,on,t,tip)=>`<button class="cvb${on?" on":""}" data-k="${k}"${tip?` title="${tip}"`:""}>${t}</button>`;
 const pick=COV.pick.map(u=>`<span class="cvchip">${ALL[u][2]?`<img src="${IC(ALL[u][2])}" alt="">`:""}${nm(u)}<button data-rm="${u}" title="${tr("빼기","Remove")}">✕</button></span>`).join("");
 el.innerHTML=`<div class="cvbox"><div class="cvtop"><b>${tr("집계 범위 — 영웅별 기술·특성","What is counted — abilities and talents per hero")}</b><button id="covx">${tr("닫기 ✕","Close ✕")}</button></div>
 <div class="cvleg">${COVK.map(k=>`<span class="cvi ${k}"><i></i>${k==="none"?"<b>✕</b>":""}</span> <b>${tr(COVS[k][0],COVS[k][1])}</b> ${tr(COVS[k][2],COVS[k][3])}`).join("<br>")}<br><span class="cvi ok pk"><i></i></span> ${tr("테두리: 이 경기에서 고른 특성","outline: the talent picked this game")} · ${tr("게임 자료(효과가 기록·점수에 남는지)로 판정, 아이콘에 마우스를 올리면 이유","judged from the game data (does each effect leave a record / add to a score); hover an icon for why")}</div>
 <div class="cvctl"><span class="cvlab">${tr("영웅","Heroes")}</span>${G.length?B("s:game",COV.scope==="game",tr("이 경기 10명","This game's 10")+(COV.pick.length?" + "+COV.pick.filter(u=>!gu.has(u)).length:"")):""}${B("s:all",COV.scope==="all",tr("모든 영웅","All heroes")+` (${Object.keys(ALL).length})`)}${B("s:pick",COV.scope==="pick",tr("고른 영웅만","Picked only")+` (${COV.pick.length})`)}<button class="cvb${COV.open?" on":""}" data-k="open">${tr("＋ 영웅 고르기","＋ Pick heroes")} ▾</button>${pick}${COV.pick.length?`<button class="cvb" data-k="clr">${tr("고른 영웅 모두 빼기","Clear picked")}</button>`:""}</div>
 <div class="cvpk${COV.open?" on":""}"><input id="covq2" type="search" placeholder="${tr("영웅 이름으로 찾기…","Find a hero…")}"><div class="g">${Object.keys(ALL).sort((a,b)=>nm(a).localeCompare(nm(b))).map(u=>`<button class="h${COV.pick.includes(u)?" on":""}${gu.has(u)?" here":""}" data-hu="${u}" data-n="${(ALL[u][0]+" "+ALL[u][1]).toLowerCase()}" title="${nm(u)}${gu.has(u)?tr(" (이 경기)"," (this game)"):""}"><img src="${IC(ALL[u][2])}" alt="" loading="lazy"><span>${nm(u)}</span></button>`).join("")}</div></div>
 <div class="cvctl"><span class="cvlab">${tr("보기","Show")}</span>${COVK.map(k=>`<button class="cvb cvf${COV.st.includes(k)?" on":""}" data-k="f:${k}" style="--c:${COVC[k]}" title="${tr("누르면 이것만 보기 (한 번 더 누르면 전부) · Ctrl/Shift 누르고 누르면 여러 종류","click: only this kind (again: all) · Ctrl/Shift+click: several kinds")}"><b>${COVG[k]}</b> ${tr(COVS[k][0],COVS[k][1])} <small>${cnt[k]||0}</small></button>`).join("")}${B("fall",COV.st.length===4,tr("전부","All kinds"))}
  <i class="cvsep"></i>${G.length?B("pk",COV.pk,tr("고른 특성만","Picked talents only"),tr("이 경기에서 고른 특성(테두리)과 기술만","only the talents picked this game (outlined) and the abilities")):""}
  <input id="covq" type="search" value="${COV.q.replace(/"/g,"&quot;")}" placeholder="${tr("기술·특성·영웅 이름 검색","Search an ability / talent / hero")}">
  <i class="cvsep"></i>${B("m:grid",COV.mode==="grid",tr("아이콘 표","Icon grid"))}${B("m:list",COV.mode==="list",tr("이름 목록","Named list"))}</div>
 <div class="cvnote">${tr(`${shown}명 표시`,`${shown} heroes shown`)}${COV.st.length<4?" · "+tr("고른 종류만 보이고 나머지 아이콘은 숨김","only the picked kinds; other icons hidden"):""}${q?" · "+tr(`"${COV.q}" 검색`,`search "${COV.q}"`):""}</div>
 <div class="cvwrap"><table class="cvt${COV.mode==="list"?" list":""}"><tr><th></th>${COV.mode==="list"?`<th colspan="8"></th>`:`<th>${tr("기술","Abilities")}</th>${LV.map(l=>`<th>${l}</th>`).join("")}`}<th title="${tr("확실 · 추정 · 모름 · 해당 없음 개수","counts: certain · estimated · unknown · not measured")}">${tr("개수","Counts")}</th></tr>${body||`<tr><td class="cvempty" colspan="10">${tr("맞는 것이 없습니다","Nothing matches")}</td></tr>`}</table></div></div>`;
 const close=()=>{el.style.display="none";hideTip()};document.getElementById("covx").onclick=close;el.onclick=e=>{if(e.target===el)close()};
 const redo=()=>{covSave();const y=el.scrollTop;covShow();el.scrollTop=y};
 el.querySelectorAll(".cvctl [data-k]").forEach(b=>b.onclick=ev=>{const k=b.dataset.k;
  if(k.startsWith("s:"))COV.scope=k.slice(2);else if(k==="open")COV.open=!COV.open;else if(k==="clr")COV.pick=[];
  else if(k.startsWith("f:")){const s=k.slice(2);
   if(ev.ctrlKey||ev.shiftKey||ev.metaKey){COV.st=COV.st.includes(s)?COV.st.filter(x=>x!==s):[...COV.st,s];if(!COV.st.length)COV.st=[s]}
   else COV.st=COV.st.length===1&&COV.st[0]===s?COVK.slice():[s]}
  else if(k==="fall")COV.st=COVK.slice();else if(k==="pk")COV.pk=!COV.pk;else if(k.startsWith("m:"))COV.mode=k.slice(2);
  redo()});
 el.querySelectorAll("[data-rm]").forEach(b=>b.onclick=()=>{COV.pick=COV.pick.filter(u=>u!==b.dataset.rm);redo()});
 el.querySelectorAll(".cvpk .h").forEach(b=>b.onclick=()=>{const u=b.dataset.hu;COV.pick=COV.pick.includes(u)?COV.pick.filter(x=>x!==u):[...COV.pick,u];if(COV.scope==="all")COV.scope="pick";redo()});
 const q2=document.getElementById("covq2");if(q2)q2.oninput=()=>{const v=q2.value.trim().toLowerCase();el.querySelectorAll(".cvpk .h").forEach(b=>b.hidden=!!v&&!b.dataset.n.includes(v))};
 const qi=document.getElementById("covq");let qt=0;qi.oninput=()=>{clearTimeout(qt);qt=setTimeout(()=>{COV.q=qi.value;covSave();const y=el.scrollTop;covShow();el.scrollTop=y;const n=document.getElementById("covq");n.focus();n.setSelectionRange(n.value.length,n.value.length)},250)};
 el.onmousemove=e=>{const t=e.target.closest&&e.target.closest("[data-tip]");if(t)showTip(e,t.dataset.tip);else hideTip()}}
document.getElementById("covb").onclick=covShow;
// "오차율 자세히": how the error rate is computed, per hero (check()'s detail in the .hsd) and per measure (records caught)
function relShow(){const el=document.getElementById("cov");el.style.display="block";const c=D.check||[],det=c[3]||{},H=det.h||{},K=det.k||{},f=v=>fmt(Math.round(v));
 const pc=x=>x==null?"—":Math.round(100*x)+"%",cls=x=>x==null?"":x>=0.95?"rg":x>=0.85?"ry":"rr",sc=(o,s)=>s?Math.max(0,1-Math.abs(o/s-1)):null;
 const cell=x=>`<td class="${cls(x)}">${pc(x)}</td>`,ecell=x=>`<td class="${cls(x)}">${x==null?"—":Math.round(100*(1-x))+"%"}</td>`;
 let hero="";
 if(det.h){let all=[];hero=`<div class="rlw"><table class="rlt"><tr><th></th><th>${tr("영웅 피해 기록","Hero dmg records")}</th><th>${tr("점수","score")}</th><th>${tr("오차","error")}</th><th>${tr("받은 피해 기록","Taken records")}</th><th>${tr("점수","score")}</th><th>${tr("오차","error")}</th><th>${tr("영웅 오차율","Hero error rate")}</th>${det.kn?`<th>${tr("10초 검산: 10% 안","10 s check: within 10%")}</th><th>${tr("평균 차이","mean gap")}</th>`:""}</tr>`+
  D.heroes.map(h=>{const v=H[h.p];if(!v)return "";const a=sc(v[0],v[1]),b=sc(v[2],v[3]),k=K[h.p];[a,b].forEach(x=>{if(x!=null)all.push(x)});const hr=[a,b].filter(x=>x!=null);
   return `<tr class="t${h.team}"><td class="cvh">${hn(h)}</td><td>${f(v[0])}</td><td>${f(v[1])}</td>${ecell(a)}<td>${f(v[2])}</td><td>${f(v[3])}</td>${ecell(b)}${ecell(hr.length?hr.reduce((s,x)=>s+x,0)/hr.length:null)}`+
    (det.kn?(k?`${cell(k[0]/k[1])}<td>${(100*k[2]/k[1]).toFixed(1)}%</td>`:`<td>—</td><td>—</td>`):"")+"</tr>"}).join("")+
  `<tr class="tot"><td class="cvh">${tr("전체 (오차율)","All (error rate)")}</td><td colspan="6"></td>${ecell(all.length?all.reduce((s,x)=>s+x,0)/all.length:null)}${det.kn?"<td colspan=2></td>":""}</tr></table></div>`}
 else hero=`<p class="rlx">${tr("이 결과 파일은 영웅별 값이 들어가기 전 판입니다 — 같은 경기를 다시 만들면 보입니다.","This result file is from before per-hero values were kept — make it again to see them.")}</p>`;
 // per measure: how much of each score the records caught (the rest is the "(no record)" slice / the adjust estimate)
 const MS=MET.filter(m=>m[0]!=="xp"&&!CCM(m[0])&&D.heroes.some(h=>h.m[m[0]]&&h.m[m[0]].raw)),XC=D.heroes.some(h=>h.m.xp&&h.m.xp.chk),nr=r=>D.sk[r[0]]&&/^\((기록 없음|점수 합계)\)/.test(D.sk[r[0]].n);
 const cap=(h,k)=>{const m=h.m[k];if(!m||!m.raw)return null;const T=m.raw.reduce((s,r)=>s+r[2],0);if(!(T>0))return null;return Math.min(1,m.raw.filter(r=>!nr(r)).reduce((s,r)=>s+r[2],0)/T)};
 const tot=MS.map(()=>[0,0]),xt=[0,0];
 const xcell=h=>{const c=h.m.xp&&h.m.xp.chk;if(!c||!(c[0]>0))return "<td>—</td>";const x=sc(c[1],c[0]);xt[0]+=x*c[0];xt[1]+=c[0];return `<td class="${cls(x)}" title="${tr("게임 점수","game score")} ${fmt(c[0])} · ${tr("이 규칙","this rule")} ${fmt(c[1])}">${pc(x)}</td>`};
 const meas=`<div class="rlw"><table class="rlt"><tr><th></th>${MS.map(m=>`<th>${tr(m[1],m[3])}</th>`).join("")}${XC?`<th>${tr("경험치 (점수와 맞음)","XP (matches score)")}</th>`:""}</tr>`+D.heroes.map(h=>`<tr class="t${h.team}"><td class="cvh">${hn(h)}</td>`+MS.map((m,i)=>{const x=cap(h,m[0]),mm=h.m[m[0]];if(x!=null){const T=mm.raw.reduce((s,r)=>s+r[2],0);tot[i][0]+=x*T;tot[i][1]+=T}return cell(x)}).join("")+(XC?xcell(h):"")+"</tr>").join("")+
  `<tr class="tot"><td class="cvh">${tr("전체","All")}</td>${tot.map(([a,b])=>cell(b>0?a/b:null)).join("")}${XC?cell(xt[1]>0?xt[0]/xt[1]:null):""}</tr></table></div>`;
 el.innerHTML=`<div class="cvbox"><div class="cvtop"><b>${tr("오차율 — 어떻게 매기나","Error rate — how it is scored")}</b><button id="covx">${tr("닫기 ✕","Close ✕")}</button></div>
 <div class="check ${c[0]===true?"ok":c[0]===false?"bad":"unk"}" style="cursor:default"><b>${c[0]===true?"✔":c[0]===false?"⚠":"?"}</b>${(LANG==="en"&&c[2]?c[2]:c[1]||"").replace(/^신뢰도 (\d+)%/,(m,n)=>"오차율 "+(100-n)+"%").replace(/^Reliability (\d+)%/,(m,n)=>"Error rate "+(100-n)+"%").replace(/</g,"&lt;")}</div>
 <ul class="rlx">${[
  tr("<b>정답</b> = 리플레이 파일에 저장된 게임의 경기 끝 점수(영웅 피해·받은 피해). 우리 값 = 재생하면서 모은 효과 기록의 합.","<b>Truth</b> = the game's end-of-game scores saved in the replay (hero damage, damage taken). Ours = the sum of the effect records collected during playback."),
  tr("<b>값 하나의 오차</b> = |기록 ÷ 점수 − 1| (최대 100%). 기록이 점수와 같으면 0%, 10% 모자라거나 넘치면 10%.","<b>Each value's error</b> = |records ÷ score − 1| (at most 100%): equal = 0%, 10% short or over = 10%."),
  tr("<b>오차율</b> = 영웅 10명 × (영웅 피해, 받은 피해) = 값 20개 오차의 평균. 정상 경기는 보통 1~5%, 8% 넘으면 의심.","<b>Error rate</b> = the mean error over 10 heroes × (hero damage, damage taken) = 20 values. Normal games: 1–5%; over 8% is suspect."),
  tr("<b>판정</b> ✔ 실제 경기와 같음 = 영웅 피해가 점수와 10% 안인 영웅이 70% 이상. 아니면 ⚠ 다르게 재생됨(원본 리플레이도 지금 게임에서 다른 경기로 재생되는 경우).","<b>Verdict</b> ✔ same as the real game = hero damage within 10% of the score for at least 70% of heroes; otherwise ⚠ played back differently (the replay itself plays a different game in today's client)."),
  tr("<b>10초 검산</b> = 재생 중 10초마다 게임이 들고 있는 영웅 피해 점수와 그때까지의 기록 합을 비교(점수 500 미만 구간은 뺌). 끝 점수만이 아니라 경기 내내 맞았는지 봅니다.","<b>10 s check</b> = every 10 s of playback, the game's own hero damage score vs the records up to then (stretches under 500 left out): right all game long, not only at the end."),
  tr("<b>0%가 안 되는 까닭</b>: 사라진 유닛의 기록, 기록 개수 상한, 보호막·방어력 처리 차이, 일부 기술은 기록이 없음(집계 범위 표의 ✕).","<b>Why not 0%</b>: records of removed units, the record cap, shield / armor handling, some skills leave no record (✕ in the What-is-counted table).")].map(x=>"<li>"+x+"</li>").join("")}</ul>
 <div class="rlh"><b>${tr("영웅별","Per hero")}</b></div>${hero}
 <div class="rlh"><b>${tr("항목별 — 기록이 잡은 몫","Per measure — share the records caught")}</b></div>
 <ul class="rlx"><li>${tr("항목 점수 중 효과 기록으로 잡힌 몫. 나머지는 '(기록 없음)' 조각이나 [보정 켬]의 추정으로 채웁니다 — 낮을수록 기술별 나눔에 추정이 많이 섞임. 합계 자체는 언제나 게임 점수.","The share of each score that effect records caught. The rest is the '(no record)' slice or the [Adjust on] estimate — the lower, the more of the per-skill split is estimated. The totals are always the game's scores.")}</li>
 ${XC?`<li>${tr("<b>경험치</b>는 효과 기록이 아니라 리플레이의 1분마다 팀 출처별 경험치를 이 칸의 규칙(구슬은 주운 사람, 처치 관여는 명수로 나눔, 캠프 8칸·전장 목표 12.75칸 안)으로 나눈 값 — 게임의 경험치 기여 점수와 맞는 정도(100% − |이 규칙 ÷ 점수 − 1|). 팀 합계는 리플레이 값 그대로이고, 차이는 영웅끼리 나누는 방식에서 나옵니다.","<b>XP</b> is not from effect records: the replay's per-minute team XP by source split by this view's rules (globes to the collector, kills shared by the heroes that took part, camps 8 / objectives 12.75 tiles) — how well it matches the game's XP contribution score (100% − |rule ÷ score − 1|). Team totals are the replay's own; the gap is only in how heroes share them.")}</li>`:""}
 <li><span class="rg">&nbsp;95%↑&nbsp;</span> <span class="ry">&nbsp;85~95%&nbsp;</span> <span class="rr">&nbsp;85%↓&nbsp;</span></li></ul>${meas}</div>`;
 document.getElementById("covx").onclick=()=>{el.style.display="none"};el.onclick=e=>{if(e.target===el)el.style.display="none"}}
// the size kept apart for the narrow panel inside the 2D replay
const ZK=document.documentElement.classList.contains("embed")?"donut.zoom.embed":"donut.zoom";
function setZoom(z){Z=Math.round(Math.max(0.7,Math.min(1.8,z))*10)/10;document.querySelector(".viz-root").style.zoom=Z;document.getElementById("zs").value=String(Z);
 try{localStorage.setItem(ZK,Z)}catch(e){}if(D){board();show()}}
document.getElementById("zs").onchange=e=>setZoom(+e.target.value);document.getElementById("zs").value="1";
try{const z=+localStorage.getItem(ZK);if(z)setTimeout(()=>setZoom(z))}catch(e){}
const SKD=()=>cur.m==="xp"&&cur.tab!=="death"?tr("출처","source"):tr("기술","skill");
const H=()=>D.heroes[cur.h], DL=h=>cur.sv?h.saves||[]:h.deaths,M=()=>cur.tab==="death"?DL(H())[cur.dj]:H().m[cur.m], MT=()=>{if(cur.tab==="death")return ["d",cur.sv?tr("넘긴 교전에서 받은 피해","Damage it lived through"):tr("죽은 원인","Death recap"),tr("때린 쪽","attacker")];const x=MET.find(x=>x[0]===cur.m);return [x[0],tr(x[1],x[3]),tr(x[2],x[4])]},
 CMP=()=>cur.tab!=="death"&&cur.view==="cmp"&&(cur.sel.size>0||cur.tab==="stat"),CMPT=()=>cur.tab==="stat"&&cur.view==="cmp", unit=()=>{if(VM()==="n")return tr("회"," hits");const m=CMP()?D.heroes[0].m[cur.m]:M();return m.unit?" "+(m.unit==="초"?tr("초","s"):m.unit):""};
// "보정" (estimates) on: rows as estimated (score-scaled, split), the breakdown strip; off: the plain rows ("raw")
const HASADJ=()=>D&&D.heroes.some(h=>Object.values(h.m).some(m=>m.raw||m.split)),ADJ=()=>cur.adj||!HASADJ(),RW=m=>!ADJ()?(m.raw||m.rows):(m.split||m.rows);
const GUESS={pre:1,nm:1,other:1};
// dim 0 = skill, 1 = other side
function name(dim,k){if(dim===0)return (LANG==="en"&&D.sk[k].e?D.sk[k].e:D.sk[k].n)+(!ADJ()&&GUESS[D.sk[k].u]?" ?":"");if(dim===2)return hn(D.heroes[k]);return (LANG==="en"&&D.whoE?D.whoE[k]:D.who[k])??tr("전체","All")}   // older files: a score with no records had no side
function icon(dim,k){if(dim===0)return D.sk[k].i;if(dim===2)return D.heroes[k].icon;const n=D.who[k];return D.whoIcon[n]||(n==="자신"&&!CMP()&&cur.h!==null?H().icon:null)}
function color(dim,k,rank){if(dim===2)return css(WC[D.heroes[k].name]||"--muted");if(dim===1){const n=D.who[k];return css(WCAT[n]||WC[n]||"--muted")}return css(COLORS[rank%8])}
function tag(dim,k){return dim!==0?"":(D.sk[k].t?'<span class="tag">'+tr("특성","Talent")+'</span>':"")+(D.sk[k].o?'<span class="tag obj">'+tr("전장 목표","Objective")+'</span>':"")+
 (D.sk[k].u&&ADJ()?`<span class="tag unc" data-u="${D.sk[k].u}" title="${WHYD()[D.sk[k].u].t} — ${tr("눌러서 근거 보기","click for the basis")}">${tr("추정","est.")} ?</span>`:"")}
const unc=(dim,k)=>dim===0&&D.sk[k].u&&ADJ()?D.sk[k].u:null;
function showWhy(u){const w=WHYD()[u];if(!w)return;document.getElementById("wt").textContent=w.t;document.getElementById("ww").textContent=w.why;document.getElementById("wh").textContent=w.how;document.getElementById("why").hidden=false}
document.addEventListener("click",e=>{const q=e.target.closest&&e.target.closest("[data-u]");if(q){e.stopPropagation();e.preventDefault();showWhy(q.dataset.u)}},true);
document.getElementById("why").onclick=e=>{if(e.target.id==="why"||e.target.classList.contains("x"))document.getElementById("why").hidden=true};
document.addEventListener("keydown",e=>{if(e.key==="Escape")document.getElementById("why").hidden=true});
// time / level range: rows carry a time slot (D.slot seconds); a level range is the selected hero's team's time
// between reaching the first level and reaching the one after the last
const mmss=v=>Math.floor(v/60)+":"+String(Math.floor(v%60)).padStart(2,"0");
function win(h){const g=cur.rg;h=h||(cur.h!==null?H():null);if(cur.tab==="death"||g.mode==="all"||!h)return null;
 if(g.mode==="time")return [g.lo*60,g.hi*60];
 if(g.mode==="split")return (g.tw&&g.tw[h.team])||[0,Infinity];
 const at=D.teams[g.base===0||g.base===1?g.base:h.team].at;return [at[g.lo]??Infinity,at[g.hi+1]??Infinity]}   // base: one team's level times for everyone, else each hero's own team
function inW(r,w){if(!w)return true;if(r[3]<0)return false;const t=(r[3]+0.5)*D.slot;return t>=w[0]&&t<w[1]}
function inR(r){return inW(r,win())}
// value shown: "abs" amounts, "pct" each slice's share, "n" hit counts (rows' 5th value; old / quick files have none)
// "avg": the donuts keep the amounts, the bars under them show each item's amount per hit (amount / records caught);
// not for measures scaled up to the score (siege, mercs: the amounts grow, the counts don't)
const AVGOFF=()=>{try{const m=M();return !m||m.est==="scaled"||CMP()}catch(e){return true}},   // death recap too (2026-12-11)
 // death recap: the hero's level and life max when it died (h.vit, read once a second while playing; 2026-12-11)
 DLV=()=>{if(cur.tab!=="death"||cur.h===null||cur.dj===null)return null;const h=H(),d=DL(h)[cur.dj];if(!d)return null;const ts=(d.loop-D.gates)/16,at=D.teams[h.team].at;
  let lv=1;for(const [L,t] of Object.entries(at))if(t<=ts&&+L>lv)lv=+L;let mx=0;const v=h.vit;if(v){for(let k=0;k<v.l.length&&v.l[k]<=d.loop;k++)if(v.mx[k]>0)mx=v.mx[k]}return {lv,mx}},
 HPD=()=>{if(cur.vm!=="hp")return 0;const x=DLV();return x&&x.mx>0?x.mx:0},
 VM=()=>cur.vm==="hp"?(HPD()?"pct":"abs"):(cur.vm==="n"||cur.vm==="avg")&&!(D&&D._cnt)?"abs":cur.vm==="avg"&&AVGOFF()?"abs":cur.vm,V=r=>VM()==="n"?(r[4]||0):r[2],
 ps=(v,t)=>{const d=HPD();t=d||t;return t>0?(v/t*100).toFixed(1)+"%":"-"},av=v=>fmt(Math.round(v*10)/10)+unit(),
 tipv=(v,t)=>VM()==="pct"?`${ps(v,t)} · ${av(v)}`:`${av(v)} (${ps(v,t)})`;
const ALL=[0,Infinity],rel=()=>cur.rel&&cur.rg.mode!=="all",pct=(v,f)=>f>0?(v/f*100).toFixed(v/f<0.1?1:0)+"%":"-";
// board cell under a window: counts from the death / revive events, amounts from the rows (null = not kept over time)
const BM={3:"siege",4:"hero",5:"healed",6:"self",7:"xp",8:"merc",9:"taken",10:"cch",11:"ccs"};
// CC in two (2026-12-14): hard = can break a channel, soft = usually can't. The data keeps one "cc"; its skill names end in the kind
const CCT2={cch:["정신집중을 끊을 수 있는 제어 (하드 CC): 기절·수면·침묵·변이·공포·도발·밀치기","CC that can break a channel: stun, sleep, silence, polymorph, fear, taunt, knockback"],ccs:["정신집중을 보통 못 끊는 제어 (소프트 CC): 감속·이동 불가·실명","CC that usually can't break a channel: slow, root, blind"]},CCM=k=>k==="cch"||k==="ccs";
function ccSplit(){D.heroes.forEach(h=>{const m=h.m.cc;if(!m||h.m.cch)return;const hd=r=>/\((기절|침묵|밀치기)\)$/.test((D.sk[r[0]]||{}).n||"");
 for(const k of ["cch","ccs"]){const f=r=>hd(r)===(k==="cch"),x=Object.assign({},m,{rows:m.rows.filter(f)});if(m.raw)x.raw=m.raw.filter(f);const cut=(s,e)=>k==="cch"&&s?s.replace(e,""):s||"";
  x.note=CCT2[k][0]+". "+cut(m.note,/^⚠[\s\S]*?(?=추정치)/);x.ne=CCT2[k][1]+". "+cut(m.ne,/^⚠[\s\S]*?(?=Estimate\.)/);if(k==="cch")delete x.over;h.m[k]=x}
 const H2=Math.min(h.sc[10]||0,Math.round(h.m.cch.rows.reduce((s,r)=>s+r[2],0)));h.sc=[...h.sc.slice(0,10),H2,(h.sc[10]||0)-H2,...h.sc.slice(11)]})}
function cellv(h,c,w){
 if(!w)return h.sc[c]||0;
 if(c===7&&h.xpw)return h.xpw.reduce((s,[b,v])=>s+(inW([0,0,0,b],w)?v:0),0);
 const n=a=>a.filter(t=>t>=w[0]&&t<w[1]).length;
 if(c===0)return n(h.ev.kill);if(c===1)return Math.max(0,n(h.ev.take)-n(h.ev.kill));if(c===2)return n(h.ev.death);
 if(c===12)return h.ev.dead.reduce((s,[a,b])=>s+Math.max(0,Math.min(b,w[1])-Math.max(a,w[0])),0);
 if(BM[c])return RW(h.m[BM[c]]).reduce((s,r)=>s+(inW(r,w)?r[2]:0),0);
 return null}
function rangeUI(){
 timeline();
 const el=document.getElementById("range"),g=cur.rg;el.style.display=cur.tab!=="death"?"":"none";if(cur.tab==="death")return;
 const maxLv=Math.max(...D.teams.map(t=>Math.max(...Object.keys(t.at).map(Number)))),endM=Math.ceil(D.end/60);
 el.innerHTML='<span class="team">'+tr("범위","Range")+'</span>';
 [["all",tr("전체 경기","Whole game")],["time",tr("시간","Time")],["level",tr("레벨","Level")]].forEach(([k,l])=>{const b=document.createElement("button");b.textContent=l;if(g.mode===k||k==="time"&&g.mode==="split")b.className="on";
  b.onclick=()=>{g.mode=k;if(k==="time"){g.lo=0;g.hi=Math.min(5,endM)}if(k==="level"){g.lo=1;g.hi=Math.min(4,maxLv)}cur.a=cur.b=null;refresh()};el.appendChild(b)});
 const set=(lo,hi)=>{g.lo=lo;g.hi=hi;cur.a=cur.b=null;refresh()};
 if(g.mode==="time"){
  el.insertAdjacentHTML("beforeend",`<input id="rlo" value="${mmss(g.lo*60)}"><span class="lbl">~</span><input id="rhi" value="${mmss(g.hi*60)}"><span class="lbl">${tr("(분:초)","(m:ss)")}</span>`);
  [[0,5],[5,10],[10,15],[15,20],[20,endM]].filter(([a])=>a<endM).forEach(([a,b])=>{const x=document.createElement("button");x.textContent=`${a}~${Math.min(b,endM)}${tr("분"," min")}`;if(g.lo===a&&g.hi===Math.min(b,endM))x.className="on";x.onclick=()=>set(a,Math.min(b,endM));el.appendChild(x)});
 }else if(g.mode==="split"){
  const E2=Math.max(D.end,1);el.insertAdjacentHTML("beforeend",D.teams.map((_,i)=>`<span class="lbl" style="color:${css(i?"--redline":"--blueline")}">${TS(i)}</span><input data-tl="${i}" value="${mmss(g.tw[i][0])}"><span class="lbl">~</span><input data-th="${i}" value="${mmss(Math.min(g.tw[i][1],E2))}">`).join(""));
  const rs=v=>{const [m,s]=String(v).split(":");return ((+m||0)*60+(+s||0))};
  el.querySelectorAll("[data-tl],[data-th]").forEach(inp=>inp.onchange=()=>{const i=+(inp.dataset.tl??inp.dataset.th);let a=rs(el.querySelector(`[data-tl="${i}"]`).value),b=rs(el.querySelector(`[data-th="${i}"]`).value);if(b<a)[a,b]=[b,a];if(b-a<1)b=a+1;g.tw[i]=[a,b];cur.a=cur.b=null;refresh()});
 }else if(g.mode==="level"){
  const opt=v=>Array.from({length:maxLv},(_,i)=>`<option${i+1===v?" selected":""}>${i+1}</option>`).join("");
  el.insertAdjacentHTML("beforeend",`<select id="rlo">${opt(g.lo)}</select><span class="lbl">${tr("레벨 ~","~")}</span><select id="rhi">${opt(g.hi)}</select><span class="lbl">${tr("레벨","")}</span>`);
  [[1,3],[4,6],[7,9],[10,12],[13,15],[16,19],[20,maxLv]].filter(([a])=>a<=maxLv).forEach(([a,b])=>{b=Math.min(b,maxLv);const x=document.createElement("button");x.textContent=a===b?`${a}`:`${a}~${b}`;if(g.lo===a&&g.hi===b)x.className="on";x.onclick=()=>set(a,b);el.appendChild(x)});
  el.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:10px">'+tr("기준","Basis")+'</span>');
  [["both",tr("양팀 각자","Each team")],[0,tr("파랑팀","Blue")],[1,tr("빨강팀","Red")]].forEach(([v,l])=>{const x=document.createElement("button");x.textContent=l;if((g.base??"both")===v)x.className="on";x.onclick=()=>{g.base=v;cur.a=cur.b=null;refresh()};el.appendChild(x)});
 }
 const lo=el.querySelector("#rlo"),hi=el.querySelector("#rhi");
 const rd=v=>{if(g.mode!=="time")return +v;const [m,s]=String(v).split(":");return (+m||0)+(+s||0)/60};
 if(lo){const ch=()=>{let a=rd(lo.value),b=rd(hi.value);if(b<a)[a,b]=[b,a];if(g.mode==="time"&&a===b)b=a+1;set(a,b)};lo.onchange=ch;hi.onchange=ch}
 const span=w=>w[0]===Infinity?tr("그 레벨에 못 감","level not reached"):mmss(w[0])+" ~ "+(w[1]===Infinity?tr("끝","end"):mmss(w[1]));
 if(g.mode==="time"||g.mode==="split"){el.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:10px">'+tr("양팀","Teams")+'</span>');
  [["time",tr("같이","Together")],["split",tr("따로","Apart")]].forEach(([k,l])=>{const x=document.createElement("button");x.textContent=l;if(g.mode===k)x.className="on";
   x.onclick=()=>{if(g.mode===k)return;if(k==="split"){const w=[g.lo*60,g.hi*60];g.tw=[w.slice(),w.slice()]}else{const w=g.tw[0];g.lo=w[0]/60;g.hi=Math.min(w[1],D.end)/60}g.mode=k;cur.a=cur.b=null;refresh()};el.appendChild(x)})}
 if(g.mode==="time")el.insertAdjacentHTML("beforeend",`<span class="now">${tr("경기 시계","Game clock")} ${span([g.lo*60,g.hi*60])}</span>`);
 if(g.mode==="split")el.insertAdjacentHTML("beforeend",`<span class="now">${tr("위 막대에서 팀 줄마다 따로 끌어서 정함","drag on each team's bar above")}</span>`);
 if(g.mode==="level")el.insertAdjacentHTML("beforeend",g.base===0||g.base===1?`<span class="now">${span(win(D.heroes[0]))} ${tr(`(${TN(g.base)} 레벨 기준, 양팀 같은 시간)`,`(${TN(g.base)}'s levels, the same time for both teams)`)}</span>`:`<span class="now">${TN(0)} ${span(win(D.heroes.find(h=>h.team===0)))} · ${TN(1)} ${span(win(D.heroes.find(h=>h.team===1)))} ${tr("(각 영웅은 자기 팀 레벨 기준)","(each hero by their own team's level)")}</span>`);
 if(D.quick&&g.mode!=="all")el.insertAdjacentHTML("beforeend",'<span class="now" style="color:var(--text-secondary)">'+tr("간이 통계: 범위는 처치·도움·죽음·죽어 있던 시간만 (피해·치유는 경기 끝 점수뿐)","Quick stats: a range covers kills, assists, deaths and time dead only (damage / healing are end-of-game scores)")+'</span>');
 if(g.mode!=="all"){el.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:14px">'+tr("표시","Show")+'</span>');
  [[false,tr("절대값","Absolute")],[true,tr("비율 (범위 / 전체)","Share (range / whole)")]].forEach(([v,l])=>{const b=document.createElement("button");b.textContent=l;if(cur.rel===v)b.className="on";b.onclick=()=>{cur.rel=v;refresh()};el.appendChild(b)})}
}
function refresh(){board();show();routeTell()}
// inside the 2D replay (hotscrap.com/replay, its route stats panel), by messages only (apps share no functions):
// {donut:"open",buf} opens a game, {donut:"range",r:[a,b]|null} sets the range (seconds from the gates, null = whole
// game); ours goes back as {donut:"range",r} (undefined: a level / per-team range the replay can't mark)
let routeQuiet=false;
addEventListener("message",async e=>{const m=e.data;if(e.origin!==location.origin||!m||!m.donut)return;
 if(m.donut==="open"){try{await openBytes(m.buf);e.source.postMessage({donut:"opened"},location.origin)}catch(x){e.source.postMessage({donut:"error",msg:String(x&&x.message||x)},location.origin)}}
 // {donut:"hero",player,team}: that player's donuts (a hero picked on the replay's side)
 else if(m.donut==="hero"&&D){const c=D.heroes.map((h,i)=>[h,i]).filter(([h])=>h.player===m.player),x=c.find(([h])=>h.team===m.team)||c[0];
  if(x&&cur.h!==x[1]&&cur.tab!=="death"){if(!PN().includes("donut"))cur.panes=[PN()[0],"donut"];cur.h=x[1];cur.a=cur.b=null;cur.view="one";refresh()}}
 // {donut:"shot",id,ask|parts,k,cap,clear}: what can be drawn now / that picture, for the replay's own "그림 복사"
 else if(m.donut==="shot"){const a={donut:"shot",id:m.id};try{if(!D)throw new Error("empty");if(m.ask)a.avail=shAvail();else a.blob=await shDraw(m.parts,m)}catch(x){a.err=String(x&&x.message||x)}e.source.postMessage(a,location.origin)}
 else if(m.donut==="range"&&D){const g=cur.rg;if(!m.r)g.mode="all";else{g.mode="time";g.lo=m.r[0]/60;g.hi=m.r[1]/60}cur.a=cur.b=null;routeQuiet=true;try{refresh()}finally{routeQuiet=false}}});
const ROUTE_HOST=document.documentElement.classList.contains("embed")?window.parent!==window?window.parent:window.opener:null;   // the replay page: around this one, or the one that opened it as a window
if(ROUTE_HOST&&ROUTE_HOST===window.opener)addEventListener("load",()=>{try{ROUTE_HOST.postMessage({donut:"ready"},location.origin)}catch(e){}});
function routeTell(){if(routeQuiet||!ROUTE_HOST)return;const g=cur.rg;try{ROUTE_HOST.postMessage({donut:"range",r:g.mode==="all"?null:g.mode==="time"?[g.lo*60,g.hi*60]:undefined},location.origin)}catch(e){}}
// what the panel shows on the stats tab: one hero (view "one") or the picked heroes of each team side by side ("cmp")
function show(){if(cur.tab==="death"){undoMark();return}if(CMP())drawCmp();else if(cur.h!==null)draw();save();undoMark()}
/* undo: every change of the view (picks, metric, tab, range, open panel ...) is remembered as a copy of `cur`;
   ↶ or Ctrl+Z puts the previous one back. Cleared when another game is opened. */
const UNDO=[];let UNDO_LAST=null,UNDO_BUSY=false;
const undoSnap=()=>JSON.stringify(cur,(k,v)=>v instanceof Set?{__set:[...v]}:v);
function undoBtn(){const b=document.getElementById("undob");if(b)b.disabled=!UNDO.length}
function undoMark(){if(UNDO_BUSY||!D)return;const s=undoSnap();if(UNDO_LAST!==null&&s!==UNDO_LAST){UNDO.push(UNDO_LAST);if(UNDO.length>100)UNDO.shift()}UNDO_LAST=s;undoBtn()}
function undoReset(){UNDO.length=0;UNDO_LAST=null;undoBtn()}
function undo(){const s=UNDO.pop();if(!s||!D)return undoBtn();UNDO_BUSY=true;
 try{Object.assign(cur,JSON.parse(s,(k,v)=>v&&typeof v==="object"&&Array.isArray(v.__set)?new Set(v.__set):v));board();if(cur.tab!=="death")show();else if(cur.h!==null&&cur.dj!==null)draw()}finally{UNDO_BUSY=false}
 UNDO_LAST=undoSnap();save();undoBtn()}
document.getElementById("undob").onclick=undo;
addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&!e.altKey&&(e.key==="z"||e.key==="Z")){const t=e.target;if(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)&&t.type!=="checkbox"&&t.type!=="range"&&t.type!=="button"))return;e.preventDefault();undo()}});
// the open panel is kept: across tabs, other games (same player, else same hero) and page reloads
const keyOf=h=>({p:h.player||"",n:h.name,t:h.team});
function findHero(k){if(!k)return null;let j=k.p?D.heroes.findIndex(h=>h.player===k.p):-1;if(j<0)j=D.heroes.findIndex(h=>h.name===k.n&&h.team===k.t);return j<0?null:j}
function save(){try{localStorage.setItem("donut.view",JSON.stringify({m:cur.m,panes:cur.panes,sc:cur.sc,scum:cur.scum,dim:cur.dim,cdim:cur.cdim,cd2:cur.cd2,rel:cur.rel,vm:cur.vm,adj:cur.adj,view:cur.view,
 h:cur.h!==null&&cur.tab!=="death"?keyOf(H()):null,...selSpec()}))}catch(e){}}
// a whole team picked is kept as "that team" (another game has other players), single picks by player / hero
function selSpec(){const full=[0,1].filter(t=>D.heroes.every((h,i)=>h.team!==t||cur.sel.has(i)&&SD(i)===t));
 return {selTeams:full,sel:[...cur.sel].filter(i=>!full.includes(D.heroes[i].team)).map(i=>keyOf(D.heroes[i])),sw:[...cur.sel].filter(i=>SD(i)!==D.heroes[i].team).map(i=>keyOf(D.heroes[i]))}}
function restore(){let s=null;try{s=JSON.parse(localStorage.getItem("donut.view")||"null")}catch(e){}
 cur.sel=new Set();cur.side={};cur.h=null;cur.keepH=null;cur.view=null;if(!s)return;
 if(s.m==="cc")s.m="cch";if(MET.some(x=>x[0]===s.m))cur.m=s.m;if(s.dim===0||s.dim===1)cur.dim=s.dim;if([0,1,2].includes(s.cdim))cur.cdim=s.cdim;if([0,1,2].includes(s.cd2))cur.cd2=s.cd2;cur.rel=!!s.rel;if(["abs","pct","n","avg","hp"].includes(s.vm))cur.vm=s.vm;if(s.adj===false)cur.adj=false;if(Array.isArray(s.panes)&&s.panes.length)cur.panes=s.panes.slice(0,2);if(typeof s.sc==="number")cur.sc=s.sc;cur.scum=!!s.scum;
 D.heroes.forEach((h,i)=>{if((s.selTeams||[]).includes(h.team))cur.sel.add(i)});(s.sel||[]).forEach(k=>{const j=findHero(k);if(j!==null)cur.sel.add(j)});(s.sw||[]).forEach(k=>{const j=findHero(k);if(j!==null&&cur.sel.has(j))cur.side[j]=1-D.heroes[j].team});const j=findHero(s.h);if(j!==null)cur.h=j;
 cur.view=s.view==="cmp"&&cur.sel.size?"cmp":cur.h!==null?"one":null;if(MOB()){cur.h=null;cur.view=null}}
// level timeline: one time bar per team with the talent tiers marked; drag on it to pick a time range (snaps to a
// tier mark within 10 px), click a stretch of a team's bar to pick that tier's time
const TIERS=[1,4,7,10,13,16,20];
// timeline events: each team's above / below its bar (kills from the heroes' deaths, the rest from D.events)
let TLEV=(()=>{try{return localStorage.getItem("donut.tlev2")!=="0"}catch(e){return true}})();   // on unless turned off
// timeline glyphs (also drawn in its legend)
const TLGL={fort:"M-3.5,4V-1H-4.5V-4.2H-2.6V-2.6H-.9V-4.2H.9V-2.6H2.6V-4.2H4.5V-1H3.5V4Z",
  tower:"M-1.9,4.2V-1.6H-2.9V-4.6H-1.6V-3.4H-.55V-4.6H.55V-3.4H1.6V-4.6H2.9V-1.6H1.9V4.2Z",
  keep:"M-4.9,4.2V-1.4H-3.8V-.4H-2.7V-1.4H-1.8V-3.6H-2.3V-5.2H-1.3V-4.4H-.45V-5.2H.45V-4.4H1.3V-5.2H2.3V-3.6H1.8V-1.4H2.7V-.4H3.8V-1.4H4.9V4.2H1V2.2A1,1 0 0 0 -1,2.2V4.2Z",
  c:"M-4,-4L4,4M4,-4L-4,4M-4.4,1.6L-1.6,4.4M4.4,1.6L1.6,4.4",siege:"M-.8,-2.4A3.2,3.2 0 1 1 -.81,-2.4ZM2.8,-5.2L3.4,-3.4L5.2,-2.8L3.4,-2.2L2.8,-.4L2.2,-2.2L.4,-2.8L2.2,-3.4Z",
  boss:"M-4.6,3.4V-2.6L-2.3,0L0,-4.4L2.3,0L4.6,-2.6V3.4Z",coin:"M0,-4.4A4.4,4.4 0 1 1 -.01,-4.4ZM0,-2.6A2.6,2.6 0 1 0 .01,-2.6Z",o:"M0,-4.6L1.3,-1.3L4.6,0L1.3,1.3L0,4.6L-1.3,1.3L-4.6,0L-1.3,-1.3Z"};
const tlBadge=(k,x,y,ring,gold)=>`<circle cx="${x}" cy="${y}" r="7.8" fill="${gold?"#f2c14e":"#0d0b22"}" stroke="${ring}" stroke-width="1.8"/>`+
  (k==="c"?`<path d="${TLGL.c}" transform="translate(${x},${y})" stroke="#e9e4ff" stroke-width="1.6" stroke-linecap="round" fill="none"/>`
  :`<path d="${TLGL[k]||TLGL.fort}" transform="translate(${x},${y}) scale(1.15)" fill="${gold?"#0d0b22":k==="boss"||k==="coin"||k==="keep"?"#f2c14e":"#e9e4ff"}" fill-rule="evenodd"/>`);
function tlEvents(X,HH,BY,BH,L,R,E){
 // a row per kind and team, outward from the team's bar: kills, structures, camps, objectives
 const P=21,off=k=>25+k*P,tc=["--blueline","--redline"],RY=[0,1,2,3].map(k=>[BY[0]-off(k),BY[1]+BH+off(k)]),[KY,SY,CY,OY]=RY,G="#f2c14e",DK="#0d0b22";
 let g=`<defs><clipPath id="evc" clipPathUnits="objectBoundingBox"><circle cx=".5" cy=".5" r=".5"/></clipPath><filter id="evdim"><feColorMatrix type="saturate" values=".7"/></filter></defs>`;
 const GL=TLGL,badge=tlBadge;
 const dur=s=>{s=Math.round(s);return LANG==="en"?mmss(s):[s>=60?Math.floor(s/60)+"분":"",s%60?s%60+"초":""].filter(Boolean).join(" ")},
  what=(e,d)=>d.a?tr(...d.a):tr(e[3],e[4]),cnt=d=>d.n?` (${tr(...d.n)})`:"",
  lab=(s,w)=>[...s].reduce((a,c)=>a+(c.charCodeAt(0)>255?9.6:5.8),0)<=w;
 const campK=en=>/Siege/.test(en)?"siege":/Boss/.test(en)?"boss":/Doubloon/.test(en)?"coin":"c";
 // the rows: a faint band each (behind everything), minute lines through them, the name and count at the left
 const EV=D.events||[],n=(k,t)=>D.events?EV.filter(e=>e[1]===k&&e[2]===t).length:"–",
  none=tr("이 파일엔 구조물·캠프·전장 목표 기록이 없음 — 프로그램(HotSDonut)을 켜면 리플레이에서 읽어 채웁니다","no structure / camp / objective records in this file: the program (HotSDonut) fills them in from the replay when it starts"),
  vs=(t,a,b)=>`${a}: ${TN(t)} ${b(t)} · ${TN(1-t)} ${b(1-t)}`;
 const ks=[[],[]];D.heroes.forEach(h=>(h.deaths||[]).forEach(d=>{const t=(d.loop-D.gates)/16;if(t>=0)ks[1-h.team].push({t,h})}));
 const rows=[[KY,tr("처치","Kills"),t=>ks[t].length,t=>vs(t,tr("처치","kills"),u=>ks[u].length)],
  [SY,tr("철거","Bldg."),t=>n("s",t),t=>D.events?vs(t,tr("철거한 구조물","structures destroyed"),u=>n("s",u)):none],
  [CY,tr("캠프","Camps"),t=>n("c",t),t=>D.events?vs(t,tr("점령한 용병 캠프","mercenary camps taken"),u=>n("c",u)):none],
  [OY,tr("전장 목표","Obj."),t=>n("o",t),t=>D.events?vs(t,tr("전장 목표","objectives"),u=>n("o",u)):none]];
 let bg="";
 rows.forEach(([Y,nm,c,tip],ri)=>[0,1].forEach(t=>{const y=Y[t],col=css(tc[t]),win=c(t)>c(1-t);
  bg+=`<rect x="${L}" y="${y-9.5}" width="${R-L}" height="19" rx="4" fill="${col}" opacity="${ri%2?.06:.12}"/><g class="evrow"><title>${tip(t)}</title><rect x="0" y="${y-9.5}" width="${L-2}" height="19" fill="transparent"/>`+
   `<text class="evr" x="${L-6}" y="${y+4}" text-anchor="end" style="fill:${col}">${nm} <tspan class="${win?"evw":""}">${c(t)}</tspan></text></g>`}));
 [[OY[0]-9.5,BY[0]-4],[BY[1]+BH+4,OY[1]+9.5]].forEach(([a,b])=>{for(let m=1;m*60<=E;m++){const x=X(m*60);bg+=`<line x1="${x}" x2="${x}" y1="${a}" y2="${b}" stroke="${css("--grid")}" stroke-width="${m%5?.5:1}" opacity="${m%5?.45:.8}" pointer-events="none"/>`}});
 g=bg+g;
 // runs first (under the badges): a bar from the first to the last, a cap at each end
 EV.filter(e=>e[5]).forEach(e=>{const [t,k,team,ko,en,t1]=e,d=e[6]||{},a=X(t),b=X(t1),y=team<0?OY[0]:OY[team],c=team<0?G:css(tc[team]),
  tt=`${mmss(t)} ${team<0?"":TN(team)+" — "}${what(e,d)}${cnt(d)}
${mmss(t1)} ${d.z?tr(...d.z):tr("끝","ended")} · ${tr(dur(t1-t)+" 동안","lasted "+dur(t1-t))}`,
  l1=`${tr(ko,en)} ${dur(t1-t)}`,l2=tr(ko,en),lb=lab(l1,b-a-14)?l1:lab(l2,b-a-14)?l2:"";
  g+=`<g class="ev"><title>${tt}</title><rect x="${a}" y="${y-3.5}" width="${Math.max(2,b-a)}" height="7" rx="3.5" fill="${c}" opacity=".55"/><rect x="${a}" y="${y-1}" width="${Math.max(2,b-a)}" height="2" fill="${G}" opacity=".85"/><rect x="${b-1.5}" y="${y-6}" width="3" height="12" rx="1" fill="${G}" stroke="${DK}" stroke-width=".8"/>${lb?`<text class="evl" x="${a+11}" y="${y+3.5}">${lb}</text>`:""}${badge("o",a,y,c,true)}</g>`});
 // kills: the victim's portrait in colour, ringed in the killing team's colour, a small red ✕ at its corner;
 // heroes dying within 8 s side by side
 ks.forEach((K,team)=>{K.sort((a,b)=>a.t-b.t);let c=null;const cl=[],endx=c=>X(c[0].t)+(Math.min(c.length,3)-1)*13;
  K.forEach(x=>{if(c&&(x.t-c[0].t<=8||X(x.t)-endx(c)<18))c.push(x);else cl.push(c=[x])});   // + badges that would overlap (phone: 2026-12-09)
  cl.forEach(c=>{const x=X(c[0].t),y=KY[team],n=c.length,ring=css(tc[team]),long=c[n-1].t-c[0].t>8,tt=`${mmss(c[0].t)}${long?"~"+mmss(c[n-1].t):""} ${TN(team)} ${tr("처치","kill")}${n>1?" "+n:""} — ${tr("죽은 영웅","died")}: `+c.map(z=>`${hn(z.h)} (${TS(z.h.team)})${long?" "+mmss(z.t):""}`).join(", ");
   const one=(x,h)=>`<circle cx="${x}" cy="${y}" r="9" fill="${DK}" stroke="${ring}" stroke-width="2"/>`+(h.icon?`<image href="${D.icons[h.icon]}" x="${x-7.6}" y="${y-7.6}" width="15.2" height="15.2" clip-path="url(#evc)" preserveAspectRatio="xMidYMid slice" filter="url(#evdim)"/>`:"")+
    `<circle cx="${x+6.2}" cy="${y+6.2}" r="3.6" fill="#d63c46" stroke="${DK}" stroke-width="1"/><path d="M${x+4.8},${y+4.8}L${x+7.6},${y+7.6}M${x+7.6},${y+4.8}L${x+4.8},${y+7.6}" stroke="#fff" stroke-width="1.2" stroke-linecap="round"/>`;
   const more=n>3?`<circle cx="${x+26}" cy="${y}" r="9" fill="${DK}" stroke="${ring}" stroke-width="2"/><text x="${x+26}" y="${y+3.6}" text-anchor="middle" font-size="10" font-weight="700" fill="${css("--text-primary")}">+${n-2}</text>`:"";
   g+=`<g class="ev"><title>${tt}</title>`+more+(n>3?c.slice(0,2):c).map((z,i)=>[x+i*13,z.h]).reverse().map(([xx,hh])=>one(xx,hh)).join("")+`</g>`})});
 // single events: structures, camps and objectives in their own rows; neutral ones (spawns) as a faint gold dashed line
 EV.filter(e=>!e[5]).forEach(e=>{const [t,k,team,ko,en]=e,d=e[6]||{},x=X(t),nm=tr(ko,en);
  if(team<0){g+=`<g class="ev"><title>${mmss(t)} ${what(e,d)}${cnt(d)}</title><line x1="${x}" x2="${x}" y1="${OY[0]+8}" y2="${OY[1]-8}" stroke="${G}" stroke-dasharray="2 3" opacity=".3"/><line x1="${x}" x2="${x}" y1="${OY[0]-8}" y2="${OY[1]+8}" stroke="transparent" stroke-width="7"/>`+
   [0,1].map(i=>`<path d="${GL.o}" transform="translate(${x},${OY[i]}) scale(.8)" fill="${G}" stroke="${DK}" stroke-width=".8" opacity=".75"/>`).join("")+`</g>`;return}
  const tt=k==="s"?`${mmss(t)} ${TN(team)} — ${d.w?tr(...d.w)+" · ":""}${nm}${tr(" 파괴"," destroyed")}`:k==="c"?`${mmss(t)} ${TN(team)} — ${nm}${tr(" 점령"," taken")}`:`${mmss(t)} ${TN(team)} — ${what(e,d)}${cnt(d)}`;
  g+=`<g class="ev"><title>${tt}</title>${badge(k==="c"?campK(en):k==="s"?d.g||"fort":k,x,k==="s"?SY[team]:k==="c"?CY[team]:OY[team],css(tc[team]),k==="o")}</g>`});
 return g}
const TL_HELP=()=>tr("파랑팀 것은 막대 위, 빨강팀 것은 아래 — 막대에서 바깥으로 처치 · 철거 · 캠프 · 전장 목표 줄. 처치 = 죽은 영웅 초상화(빨간 ✕, 테두리는 잡은 팀, 8초 안에 함께 죽으면 나란히) · 철거 = 탑/성/금빛 큰 성(포탑/요새/성채, 마우스를 올리면 진영·길) · 캠프 = 칼/폭탄/왕관/동전(투사/공성/우두머리/해적) · 전장 목표 = 금색 별(막대 = 획득~끝, 마우스를 올리면 무엇·어떻게 끝났는지·얼마 동안), 흐린 점선 = 전장 목표 등장",
 "Blue's above its bar, red's below — outward from the bar: kills · structures · camps · objectives. Kill = the dead hero's portrait (red ✕, ring = the killing team, deaths within 8 s side by side) · structure = turret / castle / gold keep (tower / fort / keep; hover for side and lane) · camp = swords / bomb / crown / coin (bruiser / siege / boss / doubloon) · objective = gold star (bar = taken to end; hover for what, how it ended, how long), faint dashes = objective spawns");
// the bars, level marks and (when on) the event rows for a width W -> the svg and its scale
function tlSvg(W,ev){
 const on=ev??TLEV,EO=on?120:18,L=on?84:40,Rp=12,E=Math.max(D.end,...D.teams.flatMap(t=>Object.values(t.at))),X=t=>L+(W-L-Rp)*Math.min(t,E)/E,T=x=>Math.max(0,Math.min(E,(x-L)/(W-L-Rp)*E));
 const BY=[13+EO,39+EO],BH=12,tc=["--blueline","--redline"],HH=on?BY[1]+BH+100:84;
 let h=`<svg width="${W}" height="${HH}" viewBox="0 0 ${W} ${HH}">`;
 for(let m=0;m*60<=E;m++){const x=X(m*60);h+=`<line x1="${x}" x2="${x}" y1="${BY[0]}" y2="${BY[1]+BH}" stroke="${css("--grid")}" stroke-width="${m%5?0.5:1}"/>`;if(m%5===0)h+=`<text x="${x}" y="${BY[0]+BH+11}" text-anchor="middle">${m}${tr("분","m")}</text>`}
 // selection
 const g=cur.rg,wins=[null,null];
 D.teams.forEach((t,i)=>{const hero=D.heroes.find(x=>x.team===i),w=hero&&win(hero);
  h+=`<text class="tnm" x="${L-6}" y="${BY[i]+10}" text-anchor="end" style="fill:${css(tc[i])}">${TS(i)}</text>`;
  h+=`<rect class="bar" data-t="${i}" x="${L}" y="${BY[i]}" width="${W-L-Rp}" height="${BH}" rx="3" fill="${css(i?"--red":"--blue")}"/>`;
  if(w&&w[0]<Infinity){const a=X(w[0]),b=X(Math.min(w[1],E));wins[i]=[w[0],Math.min(w[1],E)];
   h+=`<rect class="wsel" data-t="${i}" x="${a}" y="${BY[i]-2}" width="${Math.max(2,b-a)}" height="${BH+4}" rx="3" style="fill:var(--hi2);stroke:var(--hi)" stroke-width="1.5" pointer-events="none"/>`;
   [a,b].forEach((x,e)=>{h+=`<g class="hdl" data-t="${i}" data-e="${e}" transform="translate(${x},0)"><rect x="-9" y="${BY[i]-6}" width="18" height="${BH+12}" fill="transparent"/><rect x="-3" y="${BY[i]-5}" width="6" height="${BH+10}" rx="2" fill="#ffd27a" stroke="#1b1840" stroke-width="1"/><line x1="0" x2="0" y1="${BY[i]-1}" y2="${BY[i]+BH+1}" stroke="#1b1840" stroke-width="1"/></g>`})}
  Object.keys(t.at).map(Number).filter(lv=>!TIERS.includes(lv)).forEach(lv=>{const x=X(t.at[lv]),up=i===0;   // every other level: a small unlabeled tick
   h+=`<line x1="${x}" x2="${x}" y1="${up?BY[i]-3:BY[i]+BH}" y2="${up?BY[i]:BY[i]+BH+3}" stroke="${css(tc[i])}" stroke-width="1" opacity=".75" pointer-events="none"><title>${mmss(t.at[lv])} ${TN(i)} ${tr(lv+"레벨 도달","reached level "+lv)}</title></line>`});
  TIERS.forEach(lv=>{const at=t.at[lv];if(at===undefined)return;const x=X(at),up=i===0;
   h+=`<line x1="${x}" x2="${x}" y1="${BY[i]-(up?4:0)}" y2="${BY[i]+BH+(up?0:4)}" stroke="${css(tc[i])}" stroke-width="2" pointer-events="none"/>`;
   h+=`<text class="lv" x="${x}" y="${up?BY[i]-5:BY[i]+BH+13}" text-anchor="middle"><title>${mmss(at)} ${TN(i)} ${tr(lv+"레벨 도달","reached level "+lv)}
${lv===1?tr("경기 시작","game start"):tr("특성을 고르는 레벨 — 막대에서 이 구간을 누르면 그 레벨 동안만 봅니다","a talent tier: click this stretch of the bar to see only that level")}</title>${lv}</text>`})});
 if(on)h+=tlEvents(X,HH,BY,BH,L,W-Rp,E);
 h+=`<rect id="tlsel" y="${BY[0]-3}" height="${BY[1]+BH-BY[0]+6}" style="fill:var(--w13);stroke:var(--text-primary)" stroke-dasharray="3 2" display="none" pointer-events="none"/></svg>`;
 return {h,X,T,E,BY,BH,HH,wins,g}}
function timeline(){
 const el=document.getElementById("tl");el.style.visibility=cur.tab!=="death"?"":"hidden";if(cur.tab==="death")return;
 const W=Math.max(300,el.clientWidth),{h,X,T,E,BY,BH,HH,wins,g}=tlSvg(W);el.style.height=HH+"px";
 el.innerHTML=h;
 el.insertAdjacentHTML("afterbegin",`<button class="tlev${TLEV?" on":""}" title="${tr("이벤트 켜기/끄기 — ","Events on / off — ")+TL_HELP()+(D.events?"":tr(" (이 파일엔 킬만 — 철거·캠프·전장 목표는 프로그램이 리플레이에서 채움)"," (kills only in this file: the program fills in structures / camps / objectives from the replay)"))}">${tr("이벤트","Events")} <b>${TLEV?"ON":"OFF"}</b></button><button class="tlbig" title="${tr("타임라인을 화면 가득 크게 봅니다","Show the timeline full-window")}">⤢ ${tr("크게 보기","Large")}</button>`);
 el.querySelector(".tlbig").onclick=e=>{e.stopPropagation();tlBig()};
 el.querySelector(".tlev").onclick=e=>{e.stopPropagation();TLEV=!TLEV;try{localStorage.setItem("donut.tlev2",TLEV?"1":"0")}catch(_){}timeline()};
 const svg=el.querySelector("svg"),sel=el.querySelector("#tlsel"),snaps=[0,E,...D.teams.flatMap(t=>TIERS.map(l=>t.at[l]).filter(v=>v!==undefined))];
 const snap=x=>{let best=null;snaps.forEach(t=>{const d=Math.abs(X(t)-x);if(d<=10&&(!best||d<best[0]))best=[d,t]});return best?best[1]:T(x)};
 const px=e=>{const b=svg.getBoundingClientRect();return (e.clientX-b.left)*W/(b.width||W)};
 let x0=null,hd=null,t0=0;const sep=g.mode==="split"||g.mode==="level"&&(g.base??"both")==="both",rowOf=y=>y<(BY[0]+BH+BY[1])/2?0:1,
  py=e=>{const b=svg.getBoundingClientRect();return (e.clientY-b.top)*HH/(b.height||HH)},
  apart=(i,w)=>{const tw=[0,1].map(k=>wins[k]?wins[k].slice():[0,E]);tw[i]=w;g.tw=tw;g.mode="split"};
 // a handle at either end of the range: drag it to move that end (the range becomes a time range, the same for both teams)
 const hmove=e=>{const tm=snap(px(e)),w=hd.w.slice();w[hd.e]=tm;const a=Math.min(...w),b=Math.max(...w);hd.now=[a,b];
  svg.querySelectorAll(".wsel").forEach(r=>{if(sep&&+r.dataset.t!==hd.t)return;r.setAttribute("x",X(a));r.setAttribute("width",Math.max(2,X(b)-X(a)))});
  svg.querySelectorAll(".hdl").forEach(q=>{if(sep&&+q.dataset.t!==hd.t)return;q.setAttribute("transform",`translate(${X(+q.dataset.e?b:a)},0)`)})};
 svg.onpointerdown=e=>{const q=e.target.closest&&e.target.closest(".hdl");
  if(q){const w=wins[+q.dataset.t];if(!w)return;hd={t:+q.dataset.t,e:+q.dataset.e,w,now:w};svg.setPointerCapture(e.pointerId);e.preventDefault();return}
  x0=px(e);t0=rowOf(py(e));if(g.mode==="split"){sel.setAttribute("y",BY[t0]-3);sel.setAttribute("height",BH+6)}else{sel.setAttribute("y",BY[0]-3);sel.setAttribute("height",BY[1]+BH-BY[0]+6)}sel.setAttribute("display","none")};
 svg.onpointermove=e=>{if(hd)return hmove(e);if(x0===null)return;const a=X(snap(x0)),b=X(snap(px(e)));sel.setAttribute("x",Math.min(a,b));sel.setAttribute("width",Math.abs(b-a));sel.setAttribute("display","")};
 svg.onpointerup=e=>{if(hd){const [a,b]=hd.now,ht=hd.t;hd=null;if(b-a<1)return timeline();if(sep)apart(ht,[a,b]);else{g.mode="time";g.lo=a/60;g.hi=b/60}cur.a=cur.b=null;return refresh()}
  if(x0===null)return;const x1=px(e),a0=x0;x0=null;
  if(Math.abs(x1-a0)<4){const bar=e.target.closest&&e.target.closest("rect.bar");if(!bar)return;const t=D.teams[+bar.dataset.t],tm=T(x1);
   const pts=TIERS.map(l=>t.at[l]).filter(v=>v!==undefined);let s0=0,s1=E;pts.forEach(v=>{if(v<=tm)s0=v;else if(v<s1)s1=v});
   if(g.mode==="split")g.tw[+bar.dataset.t]=[s0,s1];else{g.mode="time";g.lo=s0/60;g.hi=s1/60}}
  else{let a=snap(a0),b=snap(x1);if(b<a)[a,b]=[b,a];if(g.mode==="split")g.tw[t0]=[a,b];else{g.mode="time";g.lo=a/60;g.hi=b/60}}
  cur.a=cur.b=null;refresh()};
 svg.onpointerleave=()=>{hideTip();if(x0!==null&&!hd){x0=null;sel.setAttribute("display","none")}};svg.style.touchAction="pan-y";
 tlTips(svg);tlLegend(el);
}
// timeline hovers: the svg <title>s become the page's own tooltip (shows at once, with a clock and the heroes'
// portraits) — 2026-12-09: "타임라인에 마우스 올리면 숫자가 뜨는데 뭔지 모르겠다"
function tlTipHtml(s){const e=x=>x.replace(/&/g,"&amp;").replace(/</g,"&lt;");let h=e(s).replace(/^(\d+:\d\d)/gm,`<span class="tm">⏱ $1</span>`);
 D.heroes.forEach(x=>{const n=e(hn(x));if(x.icon&&D.icons[x.icon]&&h.includes(n))h=h.split(n+" (").join(`<img class="p" src="${D.icons[x.icon]}" alt=""> ${n} (`)});
 return h.replace(/\n/g,"<br>")}
function tlTips(svg){svg.querySelectorAll("title").forEach(t=>{const p=t.parentNode;if(p&&p!==svg&&!p.dataset.tip){p.dataset.tip=t.textContent;t.remove()}});
 svg.addEventListener("pointermove",e=>{const g=e.target.closest&&e.target.closest("[data-tip]");if(g&&!e.buttons)showTip(e,tlTipHtml(g.dataset.tip));else hideTip()});
 svg.addEventListener("pointerleave",hideTip)}
// a legend under the timeline: every mark drawn the same as on the bar, with what it means
let TLLG=(()=>{try{return localStorage.getItem("donut.tllg")==="1"}catch(e){return false}})();
function tlLegend(el){if(!el.querySelector(".tlhelp")){const b=document.createElement("button");b.className="tlhelp";b.style.left=(el.querySelector(".tlbig").offsetLeft+el.querySelector(".tlbig").offsetWidth+6)+"px";el.appendChild(b)}
 const b=el.querySelector(".tlhelp");b.textContent=tr("? 아이콘 설명","? Legend");b.classList.toggle("on",TLLG);b.title=tr("타임라인의 표시가 각각 무엇인지","What each mark on the timeline means");
 b.onclick=e=>{e.stopPropagation();TLLG=!TLLG;try{localStorage.setItem("donut.tllg",TLLG?"1":"0")}catch(_){}tlLegend(el)};
 let lg=document.getElementById("tllg");if(!lg){lg=document.createElement("div");lg.id="tllg";el.parentNode.insertBefore(lg,el.nextSibling)}
 lg.classList.toggle("on",TLLG);if(!TLLG)return;
 const B=css("--blueline"),Rd=css("--redline"),ic=(k,ring,gold)=>`<svg width="20" height="20" viewBox="-10 -10 20 20">${tlBadge(k,0,0,ring,gold)}</svg>`,
  kill=`<svg width="22" height="20" viewBox="-11 -10 22 20"><circle r="9" fill="#0d0b22" stroke="${B}" stroke-width="2"/><circle cx="6.2" cy="6.2" r="3.6" fill="#d63c46" stroke="#0d0b22"/><path d="M4.8,4.8L7.6,7.6M7.6,4.8L4.8,7.6" stroke="#fff" stroke-width="1.2" stroke-linecap="round"/></svg>`,
  run=`<svg width="40" height="20" viewBox="-10 -10 40 20"><rect x="0" y="-3.5" width="26" height="7" rx="3.5" fill="${B}" opacity=".55"/><rect x="24.5" y="-6" width="3" height="12" rx="1" fill="#f2c14e"/>${tlBadge("o",0,0,B,true)}</svg>`,
  lv=`<svg width="26" height="20" viewBox="-13 -10 26 20"><rect x="-13" y="0" width="26" height="8" rx="2" fill="${css("--blue")}"/><line x1="0" x2="0" y1="-4" y2="8" stroke="${B}" stroke-width="2"/><text x="0" y="-3" text-anchor="middle" style="font-size:9px;font-weight:700;fill:var(--text-primary)">10</text></svg>`,
  it=(i,t)=>`<span>${i}${t}</span>`;
 lg.innerHTML=`<b>${tr("타임라인 읽는 법","Reading the timeline")}</b>`+
  it(lv,tr("막대 위 숫자 = 그 팀이 그 레벨에 닿은 때 (1·4·7·10·13·16·20 = 특성 레벨)","number on a bar = when that team reached the level (1·4·7·10·13·16·20 = talent tiers)"))+
  it(kill,tr("처치 — 죽은 영웅 초상화, 테두리 = 잡은 팀","kill — the dead hero's portrait, ring = the killing team"))+
  it(ic("tower",B)+ic("fort",B)+ic("keep",B),tr("철거 — 포탑 · 요새 · 성채","structures — tower · fort · keep"))+
  it(ic("c",B)+ic("siege",B)+ic("boss",B)+ic("coin",B),tr("캠프 — 투사 · 공성 · 우두머리 · 해적","camps — bruiser · siege · boss · doubloon"))+
  it(run,tr("전장 목표 — 별 = 얻음, 막대 = 이어진 시간","objective — star = taken, bar = how long it lasted"))+
  it(`<svg width="14" height="20" viewBox="-7 -10 14 20"><line x1="0" x2="0" y1="-9" y2="9" stroke="#f2c14e" stroke-dasharray="2 3"/><path d="${TLGL.o}" transform="scale(.8)" fill="#f2c14e"/></svg>`,tr("흐린 금색 점선 = 전장 목표 등장","faint gold dashes = objective spawns"))+
  it(`<span class="dot" style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${B}"></span><span class="dot" style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${Rd}"></span>`,tr("파랑팀 것은 막대 위쪽, 빨강팀 것은 아래쪽","blue's above the bars, red's below"))+
  it("",tr("막대를 끌면 그 시간만, 숫자 사이를 누르면 그 레벨만 봅니다 · 마우스를 올리면 자세히","drag on a bar for a time range, click between numbers for one level · hover for details"))}
// the timeline large: a full-window overlay, more room per minute (scrolls sideways), bigger marks, a time guide
function tlBig(){
 const root=document.querySelector(".viz-root");let ov=document.getElementById("tlbig");
 if(!ov){ov=document.createElement("div");ov.id="tlbig";root.appendChild(ov)}
 const Z=MOB()?1.15:1.4,E=Math.max(D.end,...D.teams.flatMap(t=>Object.values(t.at))),W=Math.round(Math.max((innerWidth-48)/Z,84+12+E/60*(MOB()?44:62))),s=tlSvg(W,true);
 ov.innerHTML=`<div class="bx"><div class="hd"><b>${tr("타임라인 크게 보기","Timeline, large")}</b><span class="lg">${TL_HELP()}</span><button class="x" title="${tr("닫기 (Esc)","Close (Esc)")}">✕</button></div>`+
  `<div class="tlx sc"><div class="in" style="width:${W*Z}px;height:${s.HH*Z}px">${s.h.replace(/^<svg width="[^"]*" height="[^"]*"/,`<svg width="${W*Z}" height="${s.HH*Z}"`)}<div class="gd" hidden><i></i><span></span></div></div></div></div>`;
 ov.hidden=false;document.body.style.overflow="hidden";tlTips(ov.querySelector("svg"));
 const close=()=>{ov.hidden=true;ov.innerHTML="";document.body.style.overflow="";removeEventListener("keydown",esc)},esc=e=>{if(e.key==="Escape")close()};
 addEventListener("keydown",esc);ov.querySelector(".x").onclick=close;ov.onclick=e=>{if(e.target===ov)close()};
 const inn=ov.querySelector(".in"),gd=ov.querySelector(".gd"),gl=gd.querySelector("span");
 inn.onpointermove=e=>{const b=inn.getBoundingClientRect(),x=e.clientX-b.left,t=s.T(x/Z);if(x/Z<84){gd.hidden=true;return}gd.hidden=false;gd.style.left=x+"px";gl.textContent=mmss(t)};
 inn.onpointerleave=()=>{gd.hidden=true};
 // the row names stay at the left while it scrolls
 const sc=ov.querySelector(".sc"),sv=inn.querySelector("svg");inn.querySelectorAll(".evrow,.tnm").forEach(n=>sv.appendChild(n));sc.onscroll=()=>{const d=sc.scrollLeft/Z;inn.querySelectorAll(".evrow,.tnm").forEach(n=>n.setAttribute("transform",`translate(${d},0)`))};
 // start at the selected range, if any
 const w=s.wins.find(Boolean);if(w)sc.scrollLeft=Math.max(0,s.X(w[0])*Z-120)}
// whole-game value of each item (f) and of all of them (full), for the relative view
function ann(items,all){const m=new Map(all.map(x=>[x.k,x.v]));items.forEach(x=>x.f=m.get(x.k)||0);items.full=all.reduce((s,x)=>s+x.v,0);return items}
function group(dim,filt,all){const m=new Map(),J=new Map(),C=new Map();RW(M()).forEach(r=>{if(!all&&cur.tab!=="death"&&!inR(r)||filt&&r[filt[0]]!==filt[1])return;m.set(r[dim],(m.get(r[dim])||0)+V(r));C.set(r[dim],(C.get(r[dim])||0)+(r[4]||0));jadd(J,r[dim],r)});
 return [...m].map(([k,v])=>({k,v,c:C.get(k),j:J.get(k)})).filter(x=>x.v>0).sort((a,b)=>b.v-a.v)}
// estimated breakdown: rows' record sums ([base, talents, attacker, target, rest, shield, overkill] for damage,
// [base, healing up/down, rest] for healing) added per slice; shown as shares of the slice's own value
function jadd(J,k,r){if(!r[5])return;const a=J.get(k);if(!a){J.set(k,r[5].slice());return}r[5].forEach((x,i)=>a[i]+=x)}
const BK=()=>cur.m==="hero"||cur.tab==="death"?[["기본(레벨)","Base (level)","#6f95c4"],["특성","Talents","#e2b74c"],["공격자 강화","Attacker buffs","#e0784a"],["대상 방어·감소","Target armor etc.","#a97fd8"],["기타","Other","#8a8f98"]]
 :[["기본(레벨)","Base (level)","#6f95c4"],["치유 증감","Healing up/down","#5fbf8f"],["기타","Other","#8a8f98"]];
function bkParts(j){const n=BK().length,p=j.slice(0,n),net=p.reduce((s,x)=>s+x,0),pos=p.map(x=>Math.max(0,x)),G=pos.reduce((s,x)=>s+x,0),C=G-net;return {p,pos,G,C,net}}
function bkStrip(j){if(!j||!ADJ()||VM()==="n")return"";const b=bkParts(j);if(b.G<=0)return"";
 return '<div class="bk">'+b.pos.map((x,i)=>x>0?`<i style="width:${x/b.G*100}%;background:${BK()[i][2]}"></i>`:"").join("")+(b.C>0.5?`<i class="cut" style="width:${b.C/b.G*100}%"></i>`:"")+"</div>"}
function bkTip(j,v){if(!j||!ADJ())return"";const b=bkParts(j),f=b.net?v/b.net:0,sg=x=>(x>0?"+":x<0?"−":"")+fmt(Math.round(Math.abs(x*f)));
 let t='<br><span class="bkt">'+tr("추정 나눔","Estimated split")+"</span>"+b.p.map((x,i)=>Math.abs(x)>0.5?`<br><i class="sq" style="background:${BK()[i][2]}"></i>${tr(BK()[i][0],BK()[i][1])} ${i?sg(x):fmt(Math.round(x*f))}`:"").join("");
 if(j.length>5&&(j[5]>=1||j[6]>=1))t+="<br>"+[[5,"보호막에 막힘","shields"],[6,"넘친 피해","overkill"]].filter(([i])=>j[i]>=1).map(([i,k,e])=>tr(k,e)+" "+fmt(Math.round(j[i]*f))).join(" · ");return t}
function bkHead(items){const J=items.filter(x=>x.j);if(!J.length||!ADJ()||VM()==="n")return"";const s=J[0].j.map((_,i)=>J.reduce((a,x)=>a+x.j[i],0)),b=bkParts(s);if(!b.net)return"";
 return '<div class="bkh">'+b.p.map((x,i)=>Math.abs(x)>0.5?`<span><i class="sq" style="background:${BK()[i][2]}"></i>${tr(BK()[i][0],BK()[i][1])} ${i&&x>0?"+":x<0?"−":""}${(Math.abs(x)/b.net*100).toFixed(Math.abs(x)/b.net<0.1?1:0)}%</span>`:"").join("")
  +(b.C>0.005*b.net?`<span><i class="sq cut"></i>${tr("깎인 몫","cut")}</span>`:"")
  +(s.length>5?[[5,"보호막에 막힘","Shields"],[6,"넘친 피해","Overkill"]].filter(([i])=>s[i]>=0.0005*b.net).map(([i,k,e])=>`<span class="fact">${tr(k,e)} ${(s[i]/b.net*100).toFixed(1)}%</span>`).join(""):"")+"</div>"}
function arc(a0,a1,r0,r1){const p=(a,r)=>[Math.sin(a)*r,-Math.cos(a)*r];const L=a1-a0>Math.PI?1:0;
 const [x0,y0]=p(a0,r1),[x1,y1]=p(a1,r1),[x2,y2]=p(a1,r0),[x3,y3]=p(a0,r0);
 return `M${x0},${y0}A${r1},${r1} 0 ${L} 1 ${x1},${y1}L${x2},${y2}A${r0},${r0} 0 ${L} 0 ${x3},${y3}Z`}
const NS="http://www.w3.org/2000/svg";
function svgEl(tag,at){const e=document.createElementNS(NS,tag);for(const k in at)e.setAttribute(k,at[k]);return e}
// donut with each slice named right next to it: icon + name + % outside the ring, joined by a thin line in the
// slice's color (slices under 2.5% only in the list below). Hovering a slice or a list row lights up both.
function donut(el,lg,items,dim,sel,onpick,caption,size,SIDE){
 const R=size/2,W=size+2*SIDE,H=size+30,tot=items.reduce((s,x)=>s+x.v,0);
 el.style.width=W+"px";
 el.innerHTML=`<svg width="${W}" height="${H}" viewBox="${-W/2} ${-H/2} ${W} ${H}"></svg><div class="center" style="left:${SIDE}px;top:15px;width:${size}px;height:${size}px"><b>${fmt(Math.round(tot*10)/10)}${unit()}</b><span>${caption}${rel()&&items.full?"<br>"+OFW(pct(tot,items.full)):""}</span></div>`;
 const svg=el.querySelector("svg"),paths=[],rowsEl=[];let a=0;
 svg.innerHTML='<defs><pattern id="uncpat" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="2.2" height="6" fill="rgba(0,0,0,.55)"/></pattern><pattern id="objpat" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="8" height="8" fill="#b8860b"/><rect width="3" height="8" fill="#ffd27a"/></pattern></defs>';
 const lit=k=>{paths.forEach(p=>p.setAttribute("opacity",k===null?(sel!==null&&sel!==p._k?0.35:1):(p._k===k?1:0.25)));
  rowsEl.forEach(d=>d.classList.toggle("hov",d._k===k))};
 const labels=[];
 items.forEach((x,i)=>{const f=tot?x.v/tot:0,a1=a+f*2*Math.PI,big=sel===x.k?7:0,c=color(dim,x.k,i);
  const p=svgEl("path",{d:items.length===1?arc(0,2*Math.PI-1e-4,R*0.6,R-8+big):arc(a,a1,R*0.6,R-8+big),class:"slice",fill:c});
  p._k=x.k;if(sel!==null&&sel!==x.k)p.setAttribute("opacity","0.35");
  if(dim===0&&D.sk[x.k].o){p.setAttribute("fill","url(#objpat)");p.setAttribute("style","stroke:#ffd27a;stroke-width:2.5;stroke-dasharray:5 3")}
  const u=unc(dim,x.k);
  p.onmousemove=e=>{lit(x.k);showTip(e,`<b>${name(dim,x.k)}</b><br>${tipv(x.v,tot)}`+(u?`<br><span style="color:var(--pu)">${tr("빗금 = 추정","Hatched = estimate")}: ${WHYD()[u].t} ${tr("(눌러서 근거)","(click for the basis)")}</span>`:""))};p.onmouseleave=()=>{lit(null);hideTip()};
  p.onclick=()=>{onpick(x.k);if(u)showWhy(u)};svg.appendChild(p);paths.push(p);
  if(u){const o=svgEl("path",{d:p.getAttribute("d"),fill:"url(#uncpat)","pointer-events":"none"});o._k=x.k;if(sel!==null&&sel!==x.k)o.setAttribute("opacity","0.35");svg.appendChild(o);paths.push(o)}
  if(f>=0.025&&SIDE>40){const m=(a+a1)/2,y=-Math.cos(m)*(R+4);labels.push({x,c,m,f,right:Math.sin(m)>=0,y,y0:y})}
  a=a1});
 // label size: big when few and the donut is big, back to the small size as more pile up on one side
 // two lines (name over a bold share) when there is room for them, else the old single line
 const nside=Math.max(1,...[true,false].map(sd=>labels.filter(l=>l.right===sd).length)),TWO=SIDE>=110&&(H-20)/(nside*30)>=1,
  K=TWO?Math.max(1,Math.min(size>=260?1.6:1.35,(H-20)/(nside*30),(SIDE-16)/95)):1,NK=Math.min(K,1.2),GAP=(TWO?5:2)*K;
 // each label is built first and measured (its real box, whatever the font), then stacked by those boxes: never past
 // the top or bottom of the picture (2026-12-09: "돌격병·구조물 22%" was cut at the bottom). A side with more labels than
 // fit drops the smallest slices' labels — the list under the donut still names every slice
 const mk=l=>{const side=l.right,g=svgEl("g",{class:"lab"});let x0=0;
   const ic=icon(dim,l.x.k),CMP=MOB()&&ic&&D.icons[ic];   // phone: icon + share only, the list below names it
   if(CMP){const IS=24,nm=name(dim,l.x.k);g.appendChild(svgEl("image",{href:D.icons[ic],x:side?0:-IS,y:-IS/2-6,width:IS,height:IS}));   // the share under the icon: narrow enough for a phone
    const t=svgEl("text",{x:side?IS/2:-IS/2,y:IS/2+7,"text-anchor":"middle",fill:css("--text-primary"),"font-size":11.5,"font-weight":700});t.textContent=(l.f*100).toFixed(0)+"%";g.appendChild(t);
    const ti=svgEl("title",{});ti.textContent=nm+" "+(l.f*100).toFixed(1)+"%";g.appendChild(ti);svg.appendChild(g);
    g.style.cursor="pointer";g.onclick=()=>onpick(l.x.k);let bb=null;try{bb=g.getBBox()}catch(e){}
    if(bb&&bb.height>0){l.t=bb.y;l.b=bb.y+bb.height}else{l.t=-IS/2-6;l.b=IS/2+10}
    if(bb&&bb.width>SIDE-17)l.drop=true;l.g=g;return l}
   if(ic&&D.icons[ic]){const IS=(TWO?26:22)*K;const im=svgEl("image",{href:D.icons[ic],x:side?0:-IS,y:-IS/2,width:IS,height:IS});g.appendChild(im);x0=IS+4*K}
   const nm=name(dim,l.x.k),t=svgEl("text",{x:side?x0:-x0,y:TWO?-2*K:4,"text-anchor":side?"start":"end",fill:css("--text-primary"),"font-size":12*NK});
   const cut=Math.max(5,Math.floor((SIDE-(TWO?30:66)*K)/(12*NK)));t.textContent=(nm.length>cut?nm.slice(0,cut-1)+"…":nm)+" ";const ts=svgEl("tspan",TWO?{x:side?x0:-x0,dy:15*K,fill:css("--text-primary"),"font-size":14*K,"font-weight":700}:{fill:css("--text-primary"),"font-weight":700});ts.textContent=(l.f*100).toFixed(0)+"%";t.appendChild(ts);
   g.appendChild(t);svg.appendChild(g);const room=SIDE-16-x0-4;for(let n=Math.min(nm.length,cut)-1;n>=1&&(TWO?t.getSubStringLength(0,t.firstChild.textContent.length):t.getComputedTextLength())>room;n--)t.firstChild.textContent=nm.slice(0,n)+"… ";   // a label never runs past the edge
   if(t.firstChild.textContent.trim()!==nm){const ti=svgEl("title",{});ti.textContent=nm+" "+(l.f*100).toFixed(1)+"%";g.appendChild(ti)}   // cut name: the whole name on hover
   // still wider than the room beside the donut (narrow compare donuts): the share alone, then without the icon, else no label
   const wid=()=>{try{return g.getBBox().width}catch(e){return 0}},lim=SIDE-17;
   if(wid()>lim){t.firstChild.textContent="";if(!g.querySelector("title")){const ti=svgEl("title",{});ti.textContent=nm+" "+(l.f*100).toFixed(1)+"%";g.appendChild(ti)}}
   if(wid()>lim){const im=g.querySelector("image");if(im){im.remove();t.setAttribute("x",0);const sp=t.querySelector("tspan");if(sp&&TWO)sp.setAttribute("x",0)}}
   if(wid()>lim)l.drop=true;
   g.style.cursor="pointer";g.onclick=()=>onpick(l.x.k);g.onmouseenter=()=>lit(l.x.k);g.onmouseleave=()=>lit(null);
   let bb=null;try{bb=g.getBBox()}catch(e){}
   if(bb&&bb.height>0){l.t=bb.y;l.b=bb.y+bb.height}else{l.t=TWO?-15*K:-11;l.b=TWO?18*K:5}   // not laid out (hidden): the old estimate
   l.g=g;return l};
 [true,false].forEach(side=>{const L=labels.filter(l=>l.right===side).map(mk).filter(l=>{if(l.drop)l.g.remove();return !l.drop}).sort((p,q)=>p.y-q.y),top=-H/2+2,bot=H/2-2;
  for(;;){
   const dn=()=>{for(let i=1;i<L.length;i++)L[i].y=Math.max(L[i].y,L[i-1].y+L[i-1].b+GAP-L[i].t)},
    up=()=>{for(let i=L.length-2;i>=0;i--)L[i].y=Math.min(L[i].y,L[i+1].y+L[i+1].t-GAP-L[i].b)};
   // push only as far as needed from the end that overflows (a whole-side shift dropped labels that fit: 2026-12-09)
   dn();if(L.length&&L[L.length-1].y+L[L.length-1].b>bot){L[L.length-1].y=bot-L[L.length-1].b;up()}
   if(L.length&&L[0].y+L[0].t<top){L[0].y=top-L[0].t;dn()}   // nor above the top
   if(!L.length||L[L.length-1].y+L[L.length-1].b<=bot+.5)break;
   const j=L.reduce((m,l,i)=>l.f<L[m].f?i:m,0);L[j].g.remove();L.splice(j,1);L.forEach(l=>l.y=l.y0)}   // too many: the smallest goes
  L.forEach(l=>{const sx=Math.sin(l.m)*(R-6),sy=-Math.cos(l.m)*(R-6),ex=(side?1:-1)*(R+10),tx=(side?1:-1)*(R+16);
   svg.insertBefore(svgEl("polyline",{points:`${sx},${sy} ${Math.sin(l.m)*(R+2)},${-Math.cos(l.m)*(R+2)} ${ex},${l.y}`,fill:"none",stroke:l.c,"stroke-width":1.5}),l.g);
   l.g.setAttribute("transform",`translate(${tx},${l.y})`)})});
 lg.innerHTML="";const AI=anyIc(dim,items);
 items.forEach((x,i)=>{const d=document.createElement("div");if(sel===x.k)d.className="sel";d._k=x.k;
  d.innerHTML=`<span class="sw${unc(dim,x.k)?" unc":""}" style="background-color:${color(dim,x.k,i)}"></span>${imgP(icon(dim,x.k),AI)}<span class="nm">${name(dim,x.k)}${tag(dim,x.k)}</span><span class="v">${VM()==="pct"?ps(x.v,tot)+(rel()&&x.f!==undefined?" · "+OFW(pct(x.v,x.f)):""):av(x.v)+" · "+(rel()&&x.f!==undefined?OFW(pct(x.v,x.f)):ps(x.v,tot))}</span>`;
  d.onclick=()=>onpick(x.k);d.onmouseenter=()=>lit(x.k);d.onmouseleave=()=>lit(null);lg.appendChild(d);rowsEl.push(d)});
 if(!items.length)lg.innerHTML="<div>"+(VM()==="n"?tr("횟수 없음 — 이 항목은 잡힌 기록 없이 점수로만 채워짐 (절대값·비율로 보세요)","No counts: this item is filled from the score only, no records caught (see Amount / Share)"):tr("기록 없음","No records"))+"</div>";
}
function bars(title,items,dim,det){
 det=det||document.getElementById("detail");if(VM()==="avg")return barsAvg(title,items,dim,det);const AI=anyIc(dim,items),mx=items.length?items[0].v:1,st=items.reduce((s,x)=>s+x.v,0);
 det.innerHTML=`<h2>${title}</h2>`+bkHead(items)+items.map((x,i)=>`<div class="bar"><span class="lab" title="${dim===0?D.sk[x.k].id:""}">${imgP(icon(dim,x.k),AI)}${name(dim,x.k)}${tag(dim,x.k)}</span>
  <div class="tr"><div class="f${unc(dim,x.k)?" unc":""}" style="width:${x.v/mx*100}%;background-color:${color(dim,x.k,i)}"></div><div style="width:${x.v/mx*100}%">${bkStrip(x.j)}</div></div><span class="n">${VM()==="pct"?ps(x.v,st):av(x.v)}${rel()&&x.f!==undefined?" · "+pct(x.v,x.f):""}</span></div>`).join("")||"<div>"+tr("기록 없음","No records")+"</div>";
 det.querySelectorAll(".bar").forEach((b,i)=>{const x=items[i];b.onmousemove=e=>showTip(e,`<b>${name(dim,x.k)}</b>${dim===0?"<br>"+D.sk[x.k].id:""}<br>${tipv(x.v,st)}${VM()==="n"?"":bkTip(x.j,x.v)}`);b.onmouseleave=hideTip});
}
// the bars as amount per hit: largest average first, the average in bold, hits and the total under it. Items with
// no count (score-filled: no record / skill unknown; the auto-attack bonus) can't be averaged: named under the bars
const cnt=c=>c<0.5?"<1":fmt(Math.round(c)),   // counts split by an estimate (self healing's targets) are fractions
 avf=v=>v>=100?fmt(Math.round(v)):fmt(Math.round(v*10)/10);
function barsAvg(title,items,dim,det){
 const ok=items.filter(x=>x.c>0).map(x=>Object.assign({},x,{a:x.v/x.c})).sort((p,q)=>q.a-p.a),no=items.filter(x=>!(x.c>0)),
  mx=ok.length?ok[0].a:1,AI=anyIc(dim,ok),u=unit(),cc=CCM(cur.m);
 det.innerHTML=`<h2>${title} · ${tr("1회 평균","per hit")}</h2><div class="avgnote">${cc?tr("1회 평균 = CC 시간 ÷ 걸린 횟수","per hit = CC time ÷ times applied"):tr("1회 평균 = 합계 ÷ 맞힌 횟수 (지속 피해·치유는 틱마다 1회, 여러 명을 맞히면 1명마다 1회)","per hit = total ÷ hits caught (over-time effects: each tick; several targets: one each)")}</div>`
  +ok.map((x,i)=>`<div class="bar avg"><span class="lab" title="${dim===0?D.sk[x.k].id:""}">${imgP(icon(dim,x.k),AI)}${name(dim,x.k)}${tag(dim,x.k)}</span>
  <div class="tr"><div class="f${unc(dim,x.k)?" unc":""}" style="width:${x.a/mx*100}%;background-color:${color(dim,x.k,items.indexOf(items.find(y=>y.k===x.k)))}"></div></div><span class="n"><b>${avf(x.a)}${u}</b><small>${cnt(x.c)}${tr("회","×")} · ${tr("합","total")} ${fmt(Math.round(x.v))}${u}</small></span></div>`).join("")
  +(no.length?`<div class="avgnote">${tr("횟수가 없어 평균 없음","no count, no average")}: ${no.map(x=>name(dim,x.k)+" "+fmt(Math.round(x.v))+u).join(" · ")}</div>`:"")
  +(ok.length||no.length?"":"<div>"+tr("기록 없음","No records")+"</div>");
 det.querySelectorAll(".bar").forEach((b,i)=>{const x=ok[i];b.onmousemove=e=>showTip(e,`<b>${name(dim,x.k)}</b>${dim===0?"<br>"+D.sk[x.k].id:""}<br>${tr("1회 평균","per hit")} ${avf(x.a)}${u} = ${fmt(Math.round(x.v))}${u} ÷ ${cnt(x.c)}${tr("회","")}`);b.onmouseleave=hideTip});
}
// scoreboard like the game's own: solo kills, assists, deaths, siege, hero damage, healing, self healing, experience
const COLS=["처치","도움","죽음","공성 피해","영웅 피해","치유","자신 치유","경험치 기여","용병 피해","받은 피해","강한 제어","약한 제어","죽어 있던 시간"],NB=8,
 COLSE=["Kills","Assists","Deaths","Siege dmg","Hero dmg","Healing","Self heal","XP","Merc dmg","Dmg taken","Hard CC","Soft CC","Time dead"],COLN=()=>LANG==="en"?COLSE:COLS;
const secs=v=>Math.floor(v/60)+":"+String(Math.round(v%60)).padStart(2,"0");
const clock=loop=>{const v=Math.max(0,(loop-D.gates)/16);return Math.floor(v/60)+":"+String(Math.floor(v%60)).padStart(2,"0")};   // game clock: 0:00 when the gates open
const INL=()=>MOB(),BELOW=()=>!MOB()&&matchMedia("(max-width:1559px)").matches;   // phones / PC middle width: the panel sits under the board
let FOLD=(()=>{try{return JSON.parse(localStorage.getItem("donut.fold")||"{}")}catch(e){return {}}})();
function folds(){const root=document.querySelector(".viz-root");
 [["r",tr("범위 · 타임라인","Range · timeline"),cur.rg.mode==="all"?tr("경기 전체","whole game"):tr("범위 지정 중","range set")],
  ["c",tr("묶어 비교","Compare groups"),cur.sel.size?tr(cur.sel.size+"명 고름",cur.sel.size+" picked"):""],
  ["i",tr("경기 안내 · 설명","Game check · notes"),""]].forEach(([k,t,sub])=>{let b=document.getElementById("ff-"+k);
  if(!b){b=document.createElement("button");b.id="ff-"+k;b.className="fold";root.appendChild(b);
   b.onclick=()=>{FOLD[k]=!FOLD[k];document.body.classList.toggle("f-"+k,!!FOLD[k]);try{localStorage.setItem("donut.fold",JSON.stringify(FOLD))}catch(e){}if(k==="r"&&FOLD[k])timeline()}}
  document.body.classList.toggle("f-"+k,!!FOLD[k]||k==="c"&&CMPT());document.body.classList.toggle("cmpt",CMPT());b.innerHTML=`<span>${t}</span><small>${sub}</small><i>▾</i>`;
  b.classList.toggle("off",k==="c"&&cur.tab!=="stat"||k==="r"&&cur.tab==="death")})}
function board(){if(cur.tab!=="death"&&!D.heroes.some(h=>h.m[cur.m]))cur.m="hero";undoMark();
 LAY=layKey();folds();
 const t=document.getElementById("teams");
 t.innerHTML=D.teams.map((x,i)=>`<span class="t${i}">${TN(i)} <b>${x.kills}</b> ${tr("처치","kills")} · ${tr(x.level+" 레벨","level "+x.level)}${x.win?`<em class="win"><i>${tr("승리","Victory")}</i></em>`:""}</span>`).join("");
 const tg=document.getElementById("tabs");tg.innerHTML="";
 [["stat",tr("통계","Stats")],["cmp",tr("비교","Compare")],["tal",tr("특성","Talents")],["death",tr("죽은 원인","Deaths")]].forEach(([k,l])=>{const b=document.createElement("button");b.textContent=l;if(k==="cmp"?CMPT():k==="stat"?cur.tab==="stat"&&!CMPT():k===cur.tab)b.className="on";
  if(k==="cmp")b.title=tr("왼쪽·오른쪽에 아무 영웅이나 넣어 도넛을 나란히 비교 (같은 팀끼리도 됨)","Put any heroes on the left / right and compare their donuts side by side (teammates too)");
  b.onclick=()=>{if(cur.tab!=="death")cur.keepH=cur.h;const was=cur.tab,t=k==="cmp"?"stat":k;if(k==="cmp"){cur.view="cmp";cur.ca=[null,null]}else if(k==="stat")cur.view=cur.h!==null?"one":null;cur.tab=t;cur.h=t==="death"?null:cur.keepH;cur.dj=null;cur.sv=false;if(was==="death"||t==="death")cur.a=cur.b=null;if(k==="stat"&&cur.h===null&&cur.keepH!==null){cur.h=cur.keepH}if(k==="stat")cur.view=cur.h!==null?"one":null;board();show()};tg.appendChild(b)});
 if(cur.tab!=="death"){const pb=document.createElement("span");pb.className="panes";pb.innerHTML=`<span class="pl">${tr("보기","Show")}</span>`+PANES.map(([k,ko,en])=>`<button data-p="${k}" class="${PN().includes(k)?"on":""}" title="${tr("1~2개를 골라 나란히 봄 (셋째를 켜면 먼저 켠 것이 꺼짐)","Pick 1-2 to see side by side (a third switches off the first)")}">${tr(ko,en)}</button>`).join("");tg.appendChild(pb);
  pb.querySelectorAll("button").forEach(b=>b.onclick=()=>{const k=b.dataset.p;let s=PN().filter(x=>x!==k);if(s.length===PN().length){s.push(k);if(s.length>2)s.shift()}if(!s.length)return;cur.panes=s;save();board();show()})}
 cmpBar();bmbar();for(const id of ["tstat","board"]){const e=document.getElementById(id);e.className="board";e.onclick=null}
 document.getElementById("tstat").innerHTML="";
 {const vb=document.getElementById("vitb");if(vb&&cur.tab!=="tal")vb.remove();const tf=document.getElementById("talfx");if(tf&&cur.tab!=="tal")tf.remove();const qg=document.getElementById("questseg");if(qg&&cur.tab!=="tal")qg.remove()}
 if(cur.tab==="death")return deaths();
 rangeUI();
 if(cur.tab==="tal")return talents();
 const ix=IDX(),bd=document.getElementById("board");if(ix.length)scores(bd,ix);else bd.innerHTML=HINT();
 panel();
}
// scoreboard rows of the heroes in idx (best values marked over all ten)
function scores(tb,idx){
 const W=D.heroes.map(h=>win(h)),R=rel();
 const val=D.heroes.map((h,i)=>COLS.map((_,c)=>{const v=cellv(h,c,W[i]);if(v===null)return null;return R?(cellv(h,c,ALL)>0?v/cellv(h,c,ALL):null):v}));
 const best=COLS.map((_,c)=>Math.max(...val.map(x=>x[c]||0)));
 if(MOB())return (VW()<600&&tb.id==="board"?(BMODE==="one"&&idx.length===1?tcard:tscores):mscores)(tb,idx,val,best,W,R);
 tb.className="board";
 // the open donut's measure in the open heroes' rows: gold box, header too (2026-12-11)
 const GC=cur.tab==="stat"?+(Object.keys(BM).find(c=>BM[c]===cur.m)??-1):-1,GH=i=>GC>=0&&(CMP()?cur.sel.has(i):(cur.h===i||inMore(i)));
 const gAny=idx.some(GH);
 tb.innerHTML="<tr><th></th><th></th>"+COLN().map((c,i)=>`<th class="${i>=NB?"exh":""}${i===NB?" ex1":""}${gAny&&i===GC?" gold":""}"${CCT2[BM[i]]?` title="${tr(...CCT2[BM[i]])}"`:""}>${c}</th>`).join("")+"<th></th></tr>";
 idx.forEach(i=>{const h=D.heroes[i];
  const r=tb.insertRow();r.className="hr t"+h.team;
  r.innerHTML=`<td>${h.icon?`<img class="por" src="${D.icons[h.icon]}" alt="">`:""}</td><td class="who">${hn(h)}<small>${h.player||""}</small></td>`+
   val[i].map((v,c)=>{const ex=c===NB?" ex1":"";if(v===null)return `<td class="dash${ex}${GH(i)&&c===GC?" gold":""}" title="${c===7?tr("경험치 기여는 경기 끝 점수만 있어 범위로 나눌 수 없음","XP is only an end-of-game score: no range split"):tr("전체 0","0 in the whole game")}">-</td>`;if(c>=3&&!v||R&&!v&&!cellv(h,c,ALL))return `<td class="dash${ex}${GH(i)&&c===GC?" gold":""}">-</td>`;
    const hi=(c>=3&&c!==12&&v===best[c]?"top":"")+(GH(i)&&c===GC?" gold":""),bar=c>=3&&c<10&&!R&&best[c]>0?` style="--p:${(100*v/best[c]).toFixed(1)}%"`:"";const ov=c===11&&!R&&(h.m.ccs||{}).over;return `<td class="${hi}${ex}${bar?" db":""}"${bar}${ov?` style="cursor:help" title="${tr(`감속 점수 ${fmt(ov[0])}초 — 게임이 장판처럼 계속 거는 감속을 다시 걸릴 때마다 더해서 실제보다 큼`,`Slow score ${fmt(ov[0])} s: the game adds an area's slow again each time it is applied, so it runs high`)}${ov[1]!=null?tr(`. 적 5명이 실제로 느려져 있던 시간은 팀 전체 합쳐 ${fmt(ov[1])}초`,`. The five enemies were slowed for ${fmt(ov[1])} s by the whole team together`):""}"`:""}>${R?(v*100).toFixed(v<0.1&&v>0?1:0)+"%":c>=10?secs(v)+(ov?" ⚠":""):fmt(Math.round(v))}</td>`}).join("")+
   `<td><button class="tog" title="${tr("Shift/Ctrl 누르고 누르면 지금 도넛 아래에 같이 띄움","Shift/Ctrl-click: show below the open donuts")}">${!CMP()&&(cur.h===i||inMore(i))?tr("세부 닫기 ◀","Close ◀"):tr("세부 열기 ▶","Detail ▶")}</button><button class="pick${cur.sel.has(i)?" on s"+SD(i):""}" title="${tr("비교에 넣기: 누를 때마다 제 팀 쪽 → 반대쪽 → 빼기","Compare: each click puts it on its team's side → the other side → off")}">${PK(i)}</button></td>`;
  r.querySelector(".tog").onclick=e=>openH(i,e);
  r.querySelector(".pick").onclick=()=>pickH(i);
  if(!CMP()&&(cur.h===i||inMore(i)))r.classList.add("cur");if(cur.sel.has(i))r.classList.add("pk")});
}
// the board: all rows / one row (the hero picked, or the compare group) / folded; a strip of portraits picks the hero
let BMODE=(()=>{try{return localStorage.getItem("donut.bm")||"all"}catch(e){return "all"}})();
const IDX=()=>BMODE!=="one"?D.heroes.map((_,i)=>i):CMP()&&cur.tab==="stat"||cur.tab==="tal"&&CMP()?[...cur.sel].sort((a,b)=>a-b):cur.h!==null?[cur.h]:[];
const HINT=()=>`<tr><td class="tsh" style="font-weight:400" colspan="20">${tr("위 초상화에서 영웅을 고르세요","Pick a hero from the portraits above")}</td></tr>`;
function bmbar(){
 const el=document.getElementById("bmbar");document.body.classList.toggle("bm-fold",BMODE==="fold");document.body.classList.toggle("bm-one",BMODE==="one");
 const on=i=>cur.tab!=="death"&&CMP()?cur.sel.has(i):cur.h===i;
 el.innerHTML=`<span class="bseg">${[["all",tr("전체","All")],["one",tr("한 줄","One row")],["fold",tr("접기","Fold")]].map(([k,l])=>`<button data-bm="${k}" class="${k===BMODE?"on":""}">${l}</button>`).join("")}</span>`+
  (BMODE==="all"?"":`<span class="bstrip">${D.heroes.map((h,i)=>`<button data-h="${i}" class="t${h.team}${on(i)?" on":""}" title="${hn(h)} ${h.player||""}">${h.icon?`<img src="${D.icons[h.icon]}" alt="">`:hn(h).slice(0,2)}</button>`).join("")}</span>`);
 el.onclick=e=>{const b=e.target.closest("[data-bm]");
  if(b){BMODE=b.dataset.bm;try{localStorage.setItem("donut.bm",BMODE)}catch(_){}board();if(cur.tab!=="death")show();return}
  const x=e.target.closest("[data-h]");if(!x)return;const i=+x.dataset.h;
  if(cur.tab==="death"){const n=D.heroes[i].deaths.length,same=cur.h===i;cur.h=i;cur.dj=n?(same&&cur.dj!==null&&!cur.sv?cur.dj:n-1):null;cur.sv=false;cur.a=cur.b=null;deaths();if(cur.dj!==null)draw();return}
  if(CMP())return pickH(i);cur.h=i;cur.view="one";cur.a=cur.b=null;board();show()}}
// one hero on an upright phone: his twelve numbers as a 6 x 2 card
function tcard(tb,idx,val,best,W,R){const i=idx[0],h=D.heroes[i],N=LANG==="en"?MSHE:MSH,K=[tr("처치","Kills"),tr("도움","Assists"),tr("죽음","Deaths")];
 tb.className="board tp1";tb.onclick=null;
 tb.innerHTML=`<tr class="hr t${h.team}"><td><div class="tp1g">${[0,1,2,4,3,5,9,7,6,8,10,11,12].map(c=>{const v=c<3?cellv(h,c,W[i]):val[i][c];
  const s=v===null||c>=3&&!v?"-":c<3?fmt(Math.round(v)):R?(v*100).toFixed(v<0.1&&v>0?1:0)+"%":c>=10?secs(v):kfmt(v);
  return `<span class="${c>=3&&c!==12&&v&&val[i][c]===best[c]?"top":""}"><small>${c<3?K[c]:N[c]}</small><b>${s}</b></span>`}).join("")}</div></td></tr>`}
const openH=(i,e)=>{if(!CMP()&&cur.h===i){if(cur.more.length){const s=cur.more.shift();cur.h=s.h;cur.a=s.a;cur.b=s.b}else{cur.h=null;cur.view=null}}
 else if(!CMP()&&inMore(i))cur.more=cur.more.filter(s=>s.h!==i);
 else if(e&&(e.shiftKey||e.ctrlKey||e.metaKey)&&!CMP()&&cur.h!==null&&cur.tab!=="death"&&!MOB())addMore([i]);
 else{cur.more=cur.more.filter(s=>s.h!==i);cur.h=i;cur.view="one";cur.a=cur.b=null}board();show()};
// compare sides: a hero sits on his team's side unless moved (cur.side), so teammates can face each other
const SD=i=>cur.side[i]!==undefined?cur.side[i]:D.heroes[i].team,PK=i=>cur.sel.has(i)?(SD(i)?tr("오","R"):tr("왼","L")):"＋",
 natural=()=>[...cur.sel].every(i=>SD(i)===D.heroes[i].team),SN=s=>natural()?TS(s):s?tr("오른쪽","Right"):tr("왼쪽","Left"),
 putS=(i,s)=>{if(s===null||cur.sel.has(i)&&SD(i)===s){cur.sel.delete(i);delete cur.side[i]}else{cur.sel.add(i);if(s===D.heroes[i].team)delete cur.side[i];else cur.side[i]=s}cur.ca=[null,null];cur.view="cmp";board();show()};
const pickH=i=>putS(i,!cur.sel.has(i)?D.heroes[i].team:SD(i)===D.heroes[i].team?1-D.heroes[i].team:null);
const MORD=[4,3,5,9,7,6,8,10,11,12],MSH=["","","","공성","영웅 피해","치유","자신 치유","경험치","용병","받은 피해","강한 제어","약한 제어","죽은 시간"],
 MSHE=["","","","Siege","Hero dmg","Heal","Self heal","XP","Merc","Taken","Hard CC","Soft CC","Dead"];
const kfmt=v=>v>=100000?Math.round(v/1000)+"k":v>=1000?(v/1000).toFixed(1)+"k":fmt(Math.round(v));
// upright phone: the board turned on its side — heroes are columns (portraits), stats are rows; a cell's shade = its
// share of the row's best, so who did most reads at a glance
const PORT=()=>matchMedia("(orientation:portrait)").matches;
function tscores(tb,idx,val,best,W,R){
 tb.className="board tp";const N=LANG==="en"?MSHE:MSH,K=[tr("처치","Kills"),tr("도움","Assists"),tr("죽음","Deaths")],ROWS=[0,1,2,4,3,5,9,7,6,8,10,11,12];
 const tb2=i=>idx.indexOf(i)>0&&D.heroes[i].team!==D.heroes[idx[idx.indexOf(i)-1]].team?" tb":"",on=i=>!CMP()&&cur.h===i?" on":"";
 tb.innerHTML=`<tr class="tph"><th></th>${idx.map(i=>{const h=D.heroes[i];return `<th class="t${h.team}${tb2(i)}${on(i)}" data-i="${i}" title="${hn(h)} ${h.player||""}">${h.icon?`<img src="${D.icons[h.icon]}" alt="">`:hn(h).slice(0,2)}</th>`}).join("")}</tr>`+
  ROWS.map(c=>{const mx=Math.max(...idx.map(i=>val[i][c]||0));
   return `<tr><th>${c<3?K[c]:N[c]}</th>`+idx.map(i=>{const h=D.heroes[i],v=c<3?cellv(h,c,W[i]):val[i][c];
    if(v===null||(c>=3&&!v)||R&&c>=3&&!cellv(h,c,ALL))return `<td class="dash${tb2(i)}${on(i)}" data-i="${i}">-</td>`;
    const a=mx>0&&v>0?(c<3?v/mx:val[i][c]/mx):0,col=h.team?"255,77,122":"56,182,255";
    return `<td class="${c>=3&&c!==12&&val[i][c]===best[c]?"top":""}${tb2(i)}${on(i)}" data-i="${i}" style="background:rgba(${col},${(0.08+0.5*a).toFixed(2)})">${c<3?fmt(Math.round(v)):R?(v*100).toFixed(v<0.1&&v>0?1:0)+"%":c>=10?secs(v):kfmt(v)}</td>`}).join("")+"</tr>"}).join("")+
  `<tr class="tpk"><th>${tr("비교","Compare")}</th>${idx.map(i=>`<td class="${tb2(i).trim()}"><button class="pick${cur.sel.has(i)?" on s"+SD(i):""}" data-p="${i}">${PK(i)}</button></td>`).join("")}</tr>`;
 tb.onclick=e=>{const b=e.target.closest("[data-p]");if(b)return pickH(+b.dataset.p);const c=e.target.closest("[data-i]");if(c)openH(+c.dataset.i)};
}
function mscores(tb,idx,val,best,W,R){
 tb.className="board mob";const N=LANG==="en"?MSHE:MSH;
 tb.innerHTML=`<tr><th class="mh"></th><th>${tr("처치/도움/죽음","K/A/D")}</th>${MORD.map(c=>`<th>${N[c]}</th>`).join("")}<th></th></tr>`;
 idx.forEach(i=>{const h=D.heroes[i],r=tb.insertRow();r.className="hr t"+h.team;
  const kda=[0,1,2].map(k=>{const x=cellv(h,k,W[i]);return x===null?"-":fmt(Math.round(x))}).join("/");
  r.innerHTML=`<td class="mh"><div>${h.icon?`<img class="por" src="${D.icons[h.icon]}" alt="">`:""}<span>${hn(h)}<small>${h.player||""}</small></span></div></td><td class="kda">${kda}</td>`+
   MORD.map(c=>{const v=val[i][c];if(v===null||!v||R&&!v&&!cellv(h,c,ALL))return '<td class="dash">-</td>';
    return `<td class="${c!==12&&v===best[c]?"top":""}">${R?(v*100).toFixed(v<0.1&&v>0?1:0)+"%":c>=10?secs(v):kfmt(v)}</td>`}).join("")+
   `<td class="pkc"><button class="pick${cur.sel.has(i)?" on s"+SD(i):""}" title="${tr("비교에 넣기: 누를 때마다 제 팀 쪽 → 반대쪽 → 빼기","Compare: each click puts it on its team's side → the other side → off")}">${PK(i)}</button></td>`;
  r.onclick=e=>{if(!e.target.closest(".pick"))openH(i)};r.querySelector(".pick").onclick=()=>pickH(i);
  if(!CMP()&&(cur.h===i||inMore(i)))r.classList.add("cur");if(cur.sel.has(i))r.classList.add("pk")});
}
function cmpBar(){const el=document.getElementById("cmpbar");el.style.display=cur.tab==="stat"?"":"none";if(cur.tab!=="stat")return;
 el.innerHTML='<span class="lbl">'+tr("비교 — 왼쪽·오른쪽 줄에서 초상화를 누르면 그쪽에 넣기/빼기 (같은 팀끼리도 됨). 영웅 줄 끝 버튼도 누를 때마다 제 팀 쪽 → 반대쪽 → 빼기","Compare — click a portrait in the left / right row to put it on / take it off that side (teammates too). The button at a hero row's end cycles: its team's side → the other side → off")+'</span>'+(CMPT()?
  [0,1].map(s=>`<span class="cslot s${s}"><b>${s?tr("오른쪽","Right"):tr("왼쪽","Left")}</b>${D.heroes.map((h,i)=>`<button data-s="${s}" data-i="${i}" class="t${h.team}${cur.sel.has(i)&&SD(i)===s?" on":""}" title="${hn(h)} ${h.player||""}">${h.icon?`<img src="${D.icons[h.icon]}" alt="">`:hn(h).slice(0,2)}</button>`).join("")}</span>`).join(""):"");
 el.querySelectorAll(".cslot button").forEach(b=>b.onclick=()=>putS(+b.dataset.i,+b.dataset.s));
 const ids=t=>D.heroes.map((h,i)=>[h,i]).filter(([h])=>t<0||h.team===t).map(([,i])=>i),go=()=>{cur.ca=[null,null];cur.view="cmp";board();show()},btn=(l,f)=>{const b=document.createElement("button");b.textContent=l;b.onclick=()=>{f();go()};el.appendChild(b)};
 btn(tr("파랑팀 전원 (제자리)","All blue (own side)"),()=>ids(0).forEach(i=>{cur.sel.add(i);delete cur.side[i]}));
 btn(tr("빨강팀 전원 (제자리)","All red (own side)"),()=>ids(1).forEach(i=>{cur.sel.add(i);delete cur.side[i]}));
 btn(tr("양팀 전원","Both teams"),()=>{cur.sel=new Set(ids(-1));cur.side={}});
 if(cur.sel.size){btn(tr("좌우 바꾸기","Swap sides"),()=>{[...cur.sel].forEach(i=>{const s=1-SD(i);if(s===D.heroes[i].team)delete cur.side[i];else cur.side[i]=s})});
  btn(tr("모두 빼기","Clear"),()=>{cur.sel.clear();cur.side={}})}}
const PHONE="(max-width:1023px),(max-height:500px) and (max-width:1100px)",MOB=()=>matchMedia(PHONE).matches;
// phones: the full-screen panel is one history step, so the phone's back button closes it
let PST=false;
// (closing by its button leaves the step in place and the next opening reuses it: going back here would arrive late and close a panel opened meanwhile)
function backHook(open){if(!MOB())open=false;if(open&&!PST){if(!(history.state&&history.state.dp))history.pushState({dp:1},"");PST=true}else if(!open)PST=false}
addEventListener("popstate",()=>{if(!PST)return;PST=false;const x=document.querySelector("#phead .x");if(x&&document.getElementById("panel").style.display!=="none")x.click()});
const VW=()=>document.documentElement.clientWidth||innerWidth;let LAY="";const layKey=()=>MOB()?(VW()<600?"p":"l"):"w";   // the board is drawn per layout: redraw when it changes
let LAYT=0;const relayout=()=>{clearTimeout(LAYT);LAYT=setTimeout(()=>{if(D&&LAY&&layKey()!==LAY)refresh()},120)};   // board() records the layout it drew; any size change re-checks it once things settle
addEventListener("resize",relayout);matchMedia(PHONE).addEventListener("change",relayout);if(window.ResizeObserver)new ResizeObserver(relayout).observe(document.documentElement);
addEventListener("keydown",e=>{const x=document.querySelector("#phead .x");if(e.key==="Escape"&&x&&document.getElementById("panel").style.display!=="none")x.click()});
document.addEventListener("error",e=>{const x=e.target;if(x.tagName==="IMG"&&x.classList.contains("ic")){const s=document.createElement("span");s.className="ic noic";x.replaceWith(s)}else if(x.tagName==="image")x.remove()},true);   // an icon the image library does not have yet: a blank square, not a broken picture
{let st=0;addEventListener("scroll",()=>{if(!MOB())return;document.body.classList.add("scrolling");clearTimeout(st);st=setTimeout(()=>document.body.classList.remove("scrolling"),700)},{passive:true})}   // the site's ← button steps aside while scrolling
document.addEventListener("click",e=>{const c=e.target.closest(".check");if(c&&MOB())c.classList.toggle("open");else if(c&&D&&!D.quick&&typeof relShow==="function")relShow()});
// the three views of a game: the whole board ("전체 통계"), the donuts of the picked hero(es) and the step chart
// by level band ("누적 그래프"); one or two of them side by side, in the order picked (board first when on)
const PANES=[["board","전체 통계","Board"],["donut","도넛","Donuts"],["stair","누적 그래프","Growth chart"]];
const PN=()=>{const s=(cur.panes||["board","donut"]).filter(k=>PANES.some(p=>p[0]===k));return cur.tab==="death"?["board","donut"]:s.length?s:["board","donut"]};
function applyPanes(){const s=PN(),on=k=>s.includes(k),wr=document.querySelector(".wrap");
 ["tstat","board","bmbar"].forEach(id=>{const e=document.getElementById(id);if(e)e.style.display=on("board")?"":"none"});
 const hp=document.getElementById("heropick"),hpOn=!on("board")&&on("donut");hp.style.display=hpOn?"":"none";
 if(hpOn){hp.innerHTML=`<span class="pl">${tr("영웅","Hero")}</span>`+D.heroes.map((h,i)=>`<button data-i="${i}" class="t${h.team}${(CMP()?cur.sel.has(i):cur.h===i)?" on":""}" title="${hn(h)}">${h.icon?`<img src="${D.icons[h.icon]}" alt="">`:hn(h)}</button>`).join("");
  hp.querySelectorAll("button").forEach(b=>b.onclick=()=>{const i=+b.dataset.i;if(CMP())return pickH(i);else{cur.h=cur.h===i?null:i;cur.view=cur.h===null?null:"one"}cur.a=cur.b=null;board();show()})}
 wr.classList.toggle("stairleft",on("stair")&&!on("board"));wr.classList.toggle("single",s.length===1);wr.classList.toggle("noboard",!on("board"));
 const sb=document.getElementById("stairbox");sb.hidden=!on("stair");if(on("stair"))stair()}
function panel(extra){
 applyPanes();
 const pn=document.getElementById("panel"),cm=CMP(),was=pn.style.display;pn.style.display=(cur.h===null&&!cm)||!PN().includes("donut")?"none":"";
 const op=pn.style.display!=="none",inl=INL();document.body.style.overflow=MOB()&&!inl&&op?"hidden":"";backHook(op&&!inl);if(MOB()&&!inl&&was==="none"&&op)pn.scrollTop=0;
 const key=op?(cm?"cmp":cur.h)+"/"+cur.tab+"/"+cur.dj:null;if((inl||BELOW())&&op&&key!==panel.last)requestAnimationFrame(()=>{const b=MOB()&&PORT()&&[...document.querySelectorAll("#board,#tstat")].find(e=>e.offsetHeight);(b&&pn.offsetTop-b.offsetTop<innerHeight*0.6?b:pn).scrollIntoView({behavior:"smooth",block:"start"})});panel.last=key;
 document.querySelector("#panel>.main").style.display=cm?"none":"";document.getElementById("more").style.display=cm?"none":"";document.getElementById("cmp").style.display=cm?"":"none";
 if(cm){const n=t=>[...cur.sel].filter(i=>SD(i)===t).length;
  document.getElementById("phead").innerHTML=`<b>${tr("비교","Compare")}</b> <span style="color:var(--blueline)">${SN(0)} ${tr(n(0)+"명",n(0))}</span> vs <span style="color:var(--redline)">${SN(1)} ${tr(n(1)+"명",n(1))}</span> <button class="tog x">${tr("닫기 ✕","Close ✕")}</button>`;
  document.querySelector("#phead .x").onclick=()=>{cur.sel.clear();cur.side={};cur.view=cur.h!==null?"one":null;board();show()};return}
 if(cur.h!==null){const h=D.heroes[cur.h],can=cur.tab!=="death"&&!MOB(),left=D.heroes.map((_,i)=>i).filter(i=>i!==cur.h&&!inMore(i));
  const add=can&&left.length?`<select class="addm" title="${tr("다른 영웅 도넛을 아래에 같이 띄우기 (영웅 줄의 '세부 열기'를 Shift/Ctrl 누르고 눌러도 됨)","Show another hero's donuts below (or Shift/Ctrl-click a row's Detail button)")}"><option value="">${tr("＋ 도넛 같이 보기","＋ Add donuts")}</option>`
   +left.map(i=>`<option value="${i}">${TS(D.heroes[i].team)} · ${hn(D.heroes[i])}</option>`).join("")
   +`<option value="t">${tr("같은 팀 모두","Whole team")}</option><option value="a">${tr("10명 모두","All ten")}</option>${cur.more.length?`<option value="c">${tr("같이 보기 모두 닫기","Close the added ones")}</option>`:""}</select>`:"";
  document.getElementById("phead").innerHTML=`${h.icon?`<img class="ic" src="${D.icons[h.icon]}" alt="">`:""}<b>${hn(h)}</b> <span class="px">${extra||tr("세부","detail")}</span> ${add}<button class="tog x">${tr("닫기 ✕","Close ✕")}</button>`;
  const sl=document.querySelector("#phead .addm");if(sl)sl.onchange=()=>{const v=sl.value;if(v==="c")cur.more=[];else if(v==="t")addMore(D.heroes.map((x,i)=>x.team===h.team?i:-1).filter(i=>i>=0));else if(v==="a")addMore(D.heroes.map((_,i)=>i));else if(v!=="")addMore([+v]);board();show()};
  document.querySelector("#phead .x").onclick=()=>{if(cur.tab!=="death"&&cur.more.length){const s=cur.more.shift();cur.h=s.h;cur.a=s.a;cur.b=s.b;board();show();return}cur.h=null;cur.dj=null;if(cur.tab!=="death")cur.view=null;board();save()}}
}
const who=(h,i)=>`<td>${h.icon?`<img class="por" src="${D.icons[h.icon]}" alt="">`:""}</td><td class="who">${hn(h)}<small>${h.player||""}</small></td>`;
// talents: one column per tier, like the game's talent tab
// 특성 찍기로 — 이 경기에서 고른 특성 그대로(리플레이 뷰어와 같은 주소: ?hero=<한글 이름>&picks=이름|이름). 앱끼리는 주소로만 잇는다.
// hotscrap.com 에서만(../builds/ 는 사이트에만 있음; 2026-12-09 사이트에 직접 넣었던 것을 여기로 옮김)
const buildGo=h=>{if(!window.DONUT_SITE)return"";const ps=h.talents.map(TLN).filter(Boolean);return h.name&&ps.length?`<td class="tc go"><a class="bgo" href="../builds/?hero=${encodeURIComponent(h.name)}&picks=${encodeURIComponent(ps.join("|"))}" target="_blank" rel="noopener" title="${tr("이 경기에서 고른 특성 그대로 특성 찍기에서 열기","Open these picked talents in the talent builder")}">${tr("특성 찍기 ›","Build ›")}</a></td>`:'<td></td>'};
// "레벨 구간": one column of the board by talent tier band (1-3, 4-6 ... 20+), each band = the hero's team's time
// between reaching its first level and the next band's; "누적" adds the bands up (how a number grows, step by step)
const BANDS=[[1,3],[4,6],[7,9],[10,12],[13,15],[16,19],[20,99]],bandW=(h,b)=>{const at=D.teams[h.team].at,nx=BANDS[b+1];const a=b===0?0:at[BANDS[b][0]];return a===undefined?null:[a,nx&&at[nx[0]]!==undefined?at[nx[0]]:Infinity]};
const SCOLS=()=>D.quick?[0,1,2,12]:[0,1,2,3,4,5,6,7,8,9,10,11,12];
function stairVals(h){const c=cur.sc,v=BANDS.map((_,b)=>{const w=bandW(h,b);return w?cellv(h,c,w)||0:null});
 if(!cur.scum)return v;let s=0;return v.map(x=>x===null?null:(s+=x))}
const sfmt=v=>v===null?"-":cur.sc===12?mmss(v):cur.sc===10||cur.sc===11?(Math.round(v*10)/10)+tr("초","s"):fmt(Math.round(v)),
 sfmtK=v=>v!==null&&cur.sc<10&&Math.abs(v)>=1e4&&innerWidth<760?(Math.abs(v)>=1e5?Math.round(v/1000):(Math.round(v/100)/10))+"K":sfmt(v);   // phone: the level-band cells as 21.6K (21,619 broke over two lines)
function stair(){if(typeof hideTip==="function")hideTip();
 if(!SCOLS().includes(cur.sc))cur.sc=D.quick?0:4;
 if(!cur.gsel)cur.gsel=new Set();const G=cur.gsel;
 const link=()=>{if(PN().includes("donut")&&cur.tab==="stat"){const s=cur.glv,tp=Math.max(1,...Object.keys(D.teams[cur.gbt===1?1:0].at).map(Number));cur.rg=s?{mode:"level",lo:s[0],hi:Math.min(s[1],tp),base:cur.gbt===1?1:0}:{mode:"all",lo:0,hi:5};if(BM[cur.sc])cur.m=BM[cur.sc];const f=[...G].sort((a,b)=>a-b);if(f.length&&!CMP()){if(!f.includes(cur.h)){cur.h=f[0];cur.view="one";cur.a=cur.b=null}cur.more=f.filter(i=>i!==cur.h).map(i=>cur.more.find(s=>s.h===i)||{h:i,a:null,b:null})}else cur.a=cur.b=null;refresh()}stair()};
 let sb=document.getElementById("stairbox");sb.innerHTML='<div class="row sub stctl"></div><div class="row sub stpick"></div><div class="stc"></div><table class="board tal stair"></table>';
 const ctl=sb.children[0],pick=sb.children[1],box=sb.children[2],tb=sb.children[3];
 // controls: the measure as a list, per level / cumulative
 const GRP=[[0,1,2],[4,3,8,9],[5,6],[10,11,12]],sc=SCOLS();
 ctl.innerHTML=GRP.map(g=>g.filter(c=>sc.includes(c))).filter(g=>g.length).map(g=>g.map(c=>`<button data-sc="${c}" class="${c===cur.sc?"on":""}">${COLN()[c]}</button>`).join("")).join('<i class="stsep"></i>')
  +(D.quick?`<span class="now" style="color:var(--text-secondary);margin-left:8px">${tr("간이 통계: 처치·도움·죽음·죽어 있던 시간만","Quick stats: kills, assists, deaths and time dead only")}</span>`:"");
 ctl.querySelectorAll("[data-sc]").forEach(b=>b.onclick=()=>{cur.sc=+b.dataset.sc;save();link()});
 ctl.querySelectorAll("[data-cum]").forEach(b=>b.onclick=()=>{cur.scum=b.dataset.cum==="1";save();stair()});
 // who is drawn: nobody = both teams' totals; quick picks for all / one team / clear, then each hero on / off
 const setG=ids=>{G.clear();ids.forEach(i=>G.add(i));link()},team=k=>D.heroes.map((h,i)=>h.team===k?i:-1).filter(i=>i>=0),same=ids=>ids.length===G.size&&ids.every(i=>G.has(i));
 pick.innerHTML=`<span class="pl">${tr("선","Lines")}</span>`
  +`<button data-g="t" class="${!G.size?"on":""}">${tr("팀 합계","Team totals")}</button>`
  +`<button data-g="a" class="${same(D.heroes.map((_,i)=>i))?"on":""}">${tr("모두","All")}</button>`
  +`<button data-g="0" class="${G.size&&same(team(0))?"on":""}">${tr("파랑팀","Blue")}</button>`
  +`<button data-g="1" class="${G.size&&same(team(1))?"on":""}">${tr("빨강팀","Red")}</button>`
  +`<span class="chips">${D.heroes.map((h,i)=>`<button data-i="${i}" class="hc t${h.team}${G.has(i)?" on":""}" title="${hn(h)}">${h.icon?`<img src="${D.icons[h.icon]}" alt="">`:hn(h)}</button>`).join("")}</span>`;
 pick.querySelectorAll("[data-g]").forEach(b=>b.onclick=()=>{const g=b.dataset.g;setG(g==="t"?[]:g==="a"?D.heroes.map((_,i)=>i):team(+g))});
 pick.querySelectorAll("[data-i]").forEach(b=>b.onclick=()=>{const i=+b.dataset.i;G.has(i)?G.delete(i):G.add(i);link()});
 // over time: every line is the running total (one point per time slot); behind it each level of one team is a
 // band (that team reaching L to reaching L+1); click a band (shift: a run of them) for its share of each total
 const E=Math.max(D.slot,D.end),NS=Math.ceil(E/D.slot),TT=[...Array(NS+1)].map((_,k)=>Math.min(E,k*D.slot));
 const cumOf=h=>{let s=0;const o=[0];for(let k=1;k<=NS;k++){s+=cellv(h,cur.sc,[TT[k-1],k===NS?Infinity:TT[k]])||0;o.push(s)}return o};
 const CU=D.heroes.map(cumOf),ids=[...G].sort((a,b)=>a-b);
 const ser=ids.length?ids.map((i,j)=>({hs:[i],n:hn(D.heroes[i]),c:css(COLORS[j%8]),v:CU[i],w:ids.length<=4?4:3,d:j>=8?"6 4":""}))
  :D.teams.map((t,k)=>({hs:D.heroes.map((h,i)=>h.team===k?i:-1).filter(i=>i>=0),n:TN(k),c:css(k?"--redline":"--blueline"),v:TT.map((_,x)=>D.heroes.reduce((s,h,i)=>s+(h.team===k?CU[i][x]:0),0)),w:4}));
 if(cur.gbt!==0&&cur.gbt!==1)cur.gbt=ids.length&&ids.every(i=>D.heroes[i].team===1)?1:0;
 const bt=cur.gbt,at=D.teams[bt].at,top=Math.max(1,...Object.keys(at).map(Number)),lvT=L=>L<=1?0:at[L]??E,lvEnd=L=>L>=top?E:at[L+1]??E;
 const W=Math.max(260,Math.min(1200,(sb.clientWidth||620)-26)),HH=270,Lp=W<480?46:58,Rr=ser.length<=4?(W<480?58:96):14,Tp=22,Bt=24,my0=Math.max(1,...ser.flatMap(s=>s.v)),ystep=(()=>{const raw=my0/4;if(cur.sc===12)return [5,10,15,30,60,120,300,600,900].find(s=>s>=raw)||Math.ceil(raw/600)*600;const e=10**Math.floor(Math.log10(raw)),f=raw/e;return Math.max(1,(f<=1?1:f<=2?2:f<=5?5:10)*e)})(),my=Math.ceil(my0/ystep-1e-9)*ystep;
 const X=tm=>Lp+(W-Lp-Rr)*tm/E,Y=v=>Tp+(HH-Tp-Bt)*(1-v/my);
 const smooth=pts=>{const n=pts.length;if(!n)return "";if(n===1)return `M${pts[0][0]},${pts[0][1]}`;const dx=[],m=[],tg=[];
  for(let i=0;i<n-1;i++){dx.push(pts[i+1][0]-pts[i][0]);m.push((pts[i+1][1]-pts[i][1])/(dx[i]||1))}
  tg[0]=m[0];tg[n-1]=m[n-2];for(let i=1;i<n-1;i++)tg[i]=m[i-1]*m[i]<=0?0:(m[i-1]+m[i])/2;
  for(let i=0;i<n-1;i++){if(m[i]===0){tg[i]=tg[i+1]=0;continue}const a=tg[i]/m[i],b=tg[i+1]/m[i],s=a*a+b*b;if(s>9){const k=3/Math.sqrt(s);tg[i]=k*a*m[i];tg[i+1]=k*b*m[i]}}
  let d=`M${pts[0][0]},${pts[0][1]}`;for(let i=0;i<n-1;i++){const h=dx[i]/3;d+=`C${pts[i][0]+h},${pts[i][1]+tg[i]*h} ${pts[i+1][0]-h},${pts[i+1][1]-tg[i+1]*h} ${pts[i+1][0]},${pts[i+1][1]}`}return d};
 const sel=cur.glv&&cur.glv[0]<=top?[cur.glv[0],Math.min(cur.glv[1],top)]:null;
 let g=`<svg width="${W}" height="${HH}" class="stairsvg">`;
 for(let L=1;L<=top;L++){const x0=X(lvT(L)),x1=X(lvEnd(L)),on=sel&&L>=sel[0]&&L<=sel[1];
  g+=`<rect class="lvb" data-l="${L}" x="${x0}" y="${Tp}" width="${Math.max(1,x1-x0)}" height="${HH-Tp-Bt}" style="fill:${on?"var(--hi3)":L%2?"var(--w06)":"transparent"}" ${on?'stroke="var(--hi)" stroke-width="1"':""}/>`;
  if(TIERS.includes(L))g+=`<line x1="${x0}" x2="${x0}" y1="${Tp-6}" y2="${HH-Bt}" stroke="${css(bt?"--redline":"--blueline")}" stroke-width="1" opacity=".6"/><text x="${x0+3}" y="${Tp-8}" style="fill:${css(bt?"--redline":"--blueline")}">${L}</text>`;
  else g+=`<line x1="${x0}" x2="${x0}" y1="${Tp-3}" y2="${Tp}" stroke="${css(bt?"--redline":"--blueline")}" opacity=".7"/>`}
 for(let k=0,K=Math.round(my/ystep);k<=K;k++){const v=k*ystep,y=Y(v);g+=`<line x1="${Lp}" x2="${W-Rr}" y1="${y}" y2="${y}" stroke="${css("--grid")}" stroke-width="${k?0.5:1}" pointer-events="none"/><text x="${Lp-6}" y="${y+4}" text-anchor="end">${sfmt(v)}</text>`}
 for(let m=0;m*60<=E;m+=5)g+=`<text x="${X(m*60)}" y="${HH-6}" text-anchor="middle">${m}${tr("분","m")}</text>`;
 ser.forEach(s=>{const pts=s.v.map((v,k)=>[X(TT[k]),Y(v)]);g+=`<path d="${smooth(pts)}" fill="none" stroke="${s.c}" stroke-width="${s.w}" stroke-linejoin="round" pointer-events="none" ${s.d?`stroke-dasharray="${s.d}"`:""}/>`;
  const e=pts[pts.length-1];g+=`<circle cx="${e[0]}" cy="${e[1]}" r="${s.w>3?4.5:3.5}" fill="${s.c}"/>`});
 if(ser.length<=4){const lb=ser.map(s=>({s,y:Y(s.v[NS])})).sort((a,b)=>a.y-b.y);for(let i=1;i<lb.length;i++)lb[i].y=Math.max(lb[i].y,lb[i-1].y+26);
  const over=lb.length?lb[lb.length-1].y-(HH-Bt):0;if(over>0)lb.forEach(l=>l.y-=over);
  lb.forEach(l=>{const x=W-Rr+8;g+=`<text x="${x}" y="${l.y-2}" class="elab">${l.s.n.length>7?l.s.n.slice(0,7)+"…":l.s.n}</text><text x="${x}" y="${l.y+11}" class="elab v">${sfmt(l.s.v[NS])}</text>`})}
 g+=`<line class="hx" x1="0" x2="0" y1="${Tp}" y2="${HH-Bt}" stroke="${css("--text-secondary")}" stroke-dasharray="3 3" visibility="hidden" pointer-events="none"/></svg>`;
 const val=(s,a,b)=>{const at2=x=>{const k=Math.min(NS,x/D.slot),i=Math.floor(k),f=k-i;return i>=NS?s.v[NS]:s.v[i]+(s.v[i+1]-s.v[i])*f};return at2(b)-at2(a)};   // between slot points: linear
 box.innerHTML=`<div class="row sub" style="margin:0 0 4px"><span class="sth" style="margin:0">${tr("성장 그래프","Growth chart")} · ${COLN()[cur.sc]} · ${tr("누적","cumulative")}</span>`
  +`<span class="pl" style="margin-left:12px">${tr("레벨 영역","Level bands")}</span><button data-bt="0" class="${bt===0?"on":""}">${tr("파랑팀 레벨","Blue levels")}</button><button data-bt="1" class="${bt===1?"on":""}">${tr("빨강팀 레벨","Red levels")}</button>`
  +(sel?`<button data-clr="1">${tr("선택 해제","Clear")}</button>`:"")+`</div>`+g
  +`<div class="slg">${ser.map(s=>`<span><i style="border-top:${s.w}px ${s.d?"dashed":"solid"} ${s.c}"></i>${s.n}</span>`).join("")}</div>`
  +`<div class="sth" style="font-weight:400">${tr("가로 = 경기 시간. 줄무늬 = 고른 팀의 레벨(그 레벨에 닿은 때부터 다음 레벨까지). 영역을 누르면 그 레벨, Shift+누르기로 여러 레벨 — 아래 표에 전체 대비 몇 %인지 나옴","Across = game time. Stripes = the picked team's levels (reaching it to reaching the next). Click a band for that level, Shift+click for a run — the table below shows its share of each total")}${PN().includes("donut")?tr(" · 도넛도 같은 구간·고른 영웅들로 바뀜 (영웅마다 하나씩)"," · the donuts follow: same range, one per picked hero"):""}</div>`;
 box.querySelectorAll("[data-bt]").forEach(b=>b.onclick=()=>{cur.gbt=+b.dataset.bt;link()});
 const cb=box.querySelector("[data-clr]");if(cb)cb.onclick=()=>{cur.glv=null;link()};
 const svg=box.querySelector("svg"),hx=svg.querySelector(".hx");
 svg.querySelectorAll(".lvb").forEach(r=>r.onclick=e=>{const L=+r.dataset.l;if(e.shiftKey&&sel)cur.glv=[Math.min(sel[0],L),Math.max(sel[1],L)];else cur.glv=sel&&sel[0]===L&&sel[1]===L?null:[L,L];link()});
 svg.onmousemove=e=>{const r=svg.getBoundingClientRect(),x=(e.clientX-r.left)*W/(r.width||W);if(x<Lp||x>W-Rr){hx.setAttribute("visibility","hidden");hideTip();return}
  const tm=(x-Lp)/(W-Lp-Rr)*E;let L=1;for(let l=1;l<=top;l++)if(lvT(l)<=tm)L=l;hx.setAttribute("x1",x);hx.setAttribute("x2",x);hx.setAttribute("visibility","visible");
  // what the three numbers are (2026-12-09): the game clock, the picked team's level at that moment, then each line's
  // running total from the start to here — said in words, with the line's colour and the hero's portrait
  const lvS=lvT(L),rows=ser.map(s=>[s,val(s,0,tm),val(s,Math.min(lvS,tm),tm)]).sort((a,b)=>b[1]-a[1]),ic=s=>s.hs.length===1&&D.heroes[s.hs[0]].icon?`<img class="p" src="${D.icons[D.heroes[s.hs[0]].icon]}" alt="" style="box-shadow:0 0 0 2px ${s.c}">`:`<span class="dot" style="background:${s.c}"></span>`;
  showTip(e,`<span class="tm"><svg class="tmi" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" fill="none" stroke="#ffd56a" stroke-width="1.6"/><path d="M8 4.5V8.3L10.6 9.8" fill="none" stroke="#ffd56a" stroke-width="1.6" stroke-linecap="round"/></svg>${tr("경기 시간","Game time")} ${mmss(tm)}</span>`
   +` <span class="lvd" style="background:${css(bt?"--redline":"--blueline")}">${L}</span>${tr(TN(bt)+" "+L+"레벨 구간","level "+L+" for "+TN(bt))}`
   +`<div class="gh">${COLN()[cur.sc]} — ${tr("경기 시작부터 이 시점까지 누적","total from the start up to this moment")}</div><div class="gt">`
   +rows.map(([s,v,d])=>`${ic(s)}<span>${s.n}</span><span class="v">${sfmt(v)}</span>`+(d>0&&L>1?`<span class="d">${tr(L+"레벨 들어 +"+sfmt(d),"+"+sfmt(d)+" since level "+L)}</span>`:"")).join("")+`</div>`
   +(rows.length===2?`<div class="gh">${tr("차이","Gap")} ${sfmt(Math.abs(rows[0][1]-rows[1][1]))} · ${rows[0][0].n} ${tr("앞섬","ahead")}</div>`:""))};
 svg.onmouseleave=()=>{hx.setAttribute("visibility","hidden");hideTip()};
 // the table: each line's total, the picked band's share (when picked), and the talent-tier bands as share of total
 const reach=b=>at[BANDS[b][0]]!==undefined||b===0,nb=BANDS.filter((_,b)=>reach(b)).length,lab=b=>{const lo=BANDS[b][0],hi=Math.min(BANDS[b][1],top);return BANDS[b][1]>=99&&top>lo?lo+"+":hi>lo?lo+"~"+hi:""+lo};
 const bw=b=>[lvT(BANDS[b][0]),b+1<nb?lvT(BANDS[b+1][0]):E],sw=sel?[lvT(sel[0]),lvEnd(sel[1])]:null,pc=(v,t)=>t>0?(v/t*100).toFixed(1)+"%":"-";
 const ex=(s,a,b)=>s.hs.reduce((q,i)=>q+(cellv(D.heroes[i],cur.sc,[a,b>=E?Infinity:b])||0),0);
 const cell=(v,t,hi)=>`<td class="tc sv${hi?" selc":""}" title="${sfmt(v)}">${sfmtK(v)}<small>${pc(v,t)}</small><i style="width:${t>0?Math.max(0,v/t*100):0}%"></i></td>`;
 tb.innerHTML=`<tr><th class="tl" colspan="2">${tr(TS(bt)+"팀 레벨 기준",TS(bt)+" team's levels")}</th><th class="tc">${tr("전체","Total")}</th>`
  +(sw?`<th class="tc selc">${tr("선택 "+(sel[0]===sel[1]?sel[0]:sel[0]+"~"+sel[1])+"레벨","Picked lv "+(sel[0]===sel[1]?sel[0]:sel[0]+"-"+sel[1]))}<small>${mmss(sw[0])}~${mmss(sw[1])}</small></th>`:"")
  +BANDS.slice(0,nb).map((_,b)=>`<th class="tc">${tr(lab(b)+"레벨","Lv "+lab(b))}</th>`).join("")+"</tr>";
 ser.forEach((s,j)=>{const T=s.v[NS],r=tb.insertRow(),i=ids[j];r.className="hr"+(i!==undefined?" t"+D.heroes[i].team:" t"+j);
  r.innerHTML=(i!==undefined?who(D.heroes[i],i):`<td><i class="sw" style="background:${s.c}"></i></td><td class="who">${s.n}</td>`)
   +`<td class="tc sv"><b>${sfmt(T)}</b></td>`+(sw?cell(ex(s,sw[0],sw[1]),T,1):"")+BANDS.slice(0,nb).map((_,b)=>{const w=bw(b);return cell(ex(s,w[0],w[1]),T)}).join("");
  if(i!==undefined){r.style.cursor="pointer";r.title=tr("눌러서 이 영웅 선을 빼기","Click to drop this hero's line");r.onclick=()=>{G.delete(i);link()}}});
}
// quest stacks (h.quest, "fullposq" playbacks): [talent id, target, cap, [[loop, count], ...changes]]
const QOF=(h,x)=>(h.quest||[]).find(q=>q[0]===x.id),QAT=(ch,lp)=>{let v=0;for(const [l,n] of ch){if(l>lp)break;v=n}return v};
// done = an exact completion only (the replay records it: q[5].x, quest_table.exact_done, or the globe count reaching
// the target: q[5].g, quest_table.globe_quest); reach = the estimate
// got to the target (shown "≈", never ✔) (2026-12-11)
function QSTAT(q){const ch=q[3]||[],fin=ch.length?ch[ch.length-1][1]:0,mx=Math.max(0,...ch.map(c=>c[1])),tg=q[1],x=q[5]&&q[5].x,done=x?[x,tg]:null,reach=!x&&tg?ch.find(c=>c[1]>=tg):null;return {fin,mx,tg,done,reach}}
// the hero's own quest (no talent, the "!" column of the game's panel): q[6] = [name ko, en, icon], shown as a talent of level 0
const QBX=q=>q&&q[6]?{id:q[0],name:q[6][0],ne:q[6][1],icon:q[6][2],loop:0,lv:0}:undefined,QBASE=h=>QBX((h.quest||[]).find(q=>q[6]));
const QNO=q=>q[4]===3||!q[3];   // a quest we can't count
// how a quest was counted when not by hits (quest_extra.EXACT / HOW); q[5].r = this game lacks the record it needs
const QHOW={3:()=>tr("리플레이의 유닛 기록으로 셈 (정확)","counted from the replay's unit records (exact)"),4:()=>tr("죽은 횟수로 셈 (정확)","counted from the deaths (exact)"),
 5:()=>tr("영웅 위치와 돌격병·영웅이 죽은 기록으로 셈","counted from the hero's position and the minions' and heroes' deaths"),6:()=>tr("1초마다 읽은 체력·기력으로 셈","counted from the life / energy read every second")};
const QWHY=q=>q[5]&&q[5].r===2?tr("명령 기록으로 세는 퀘스트 — 컴퓨터가 조종한 영웅은 리플레이에 명령이 안 남음","counted from the player's commands — the replay holds none for a computer-controlled hero"):q[5]&&q[5].r?tr("이 경기는 필요한 기록(위치·체력·기력)이 없이 분석됨 — 다시 분석하면 나옴","this game was analysed without the record it needs (position, life, energy) — analyse it again to get it"):tr("추적 못 함 — 리플레이 기록으로 스택을 셀 수 없는 퀘스트","not tracked — the replay's records can't count this quest");
const QQ=`<span class="qno" title="${tr("추적 못 하는 퀘스트 — 리플레이 기록으로 스택을 셀 수 없음","quest we can't track — the replay's records can't count its stacks")}">?</span>`;
function QCELL(h,x){const q=QOF(h,x);if(!q)return "";const s=QSTAT(q);
 if(QNO(q))return s.done?`<div class="qst ok"><i style="width:100%"></i><span>✔ ${clock(s.done[0])}</span></div>`:`<div class="qst" title="${QWHY(q)}">${QQ}<span>${q[5]&&q[5].r===1?tr("다시 분석 필요","analyse again"):tr("추적 못 함","not tracked")}</span></div>`;const w=win(h);
 let t=s.done?`✔ ${clock(s.done[0])}`:s.reach?`${s.fin}/${s.tg} · ${tr("도달","reached")} ${clock(s.reach[0])}`:s.tg?`${s.fin}/${s.tg}`:`${s.fin}`+(s.mx>s.fin?` (${tr("최대","max")} ${s.mx})`:"");
 if(w){const a=QAT(q[3],D.gates+w[0]*16),b=QAT(q[3],D.gates+Math.min(w[1],D.end)*16);t+=` · ${tr("구간","range")} ${b-a>=0?"+":""}${b-a}`}
 const f=s.tg?Math.min(1,s.mx/s.tg):1;return `<div class="qst${s.done?" ok":""}"><i style="width:${Math.round(f*100)}%"></i><span>${q[4]?"≈ ":""}${t}</span></div>`}
function QTIP(h,x){const q=QOF(h,x);if(!q)return "";const s=QSTAT(q);
 if(QNO(q))return " — "+tr("퀘스트","Quest")+": "+QWHY(q)+(s.done?tr(` · ${clock(s.done[0])}에 완료 (리플레이 기록, 정확)`,` · completed at ${clock(s.done[0])} (in the replay, exact)`):"");
 return " — "+tr("퀘스트","Quest")+": "+(s.done?tr(`${clock(s.done[0])}에 완료 (리플레이 기록, 정확)`,`completed at ${clock(s.done[0])} (in the replay, exact)`):s.reach?tr(`${clock(s.reach[0])}에 목표 ${s.tg} 도달 (추정 — 완료 시점은 리플레이에 기록되지 않음)`,`reached ${s.tg} at ${clock(s.reach[0])} (estimate — the replay doesn't record completion)`):s.tg?tr(`${s.fin}/${s.tg} 진행, 미완료`,`${s.fin}/${s.tg}, not completed`):tr(`끝 ${s.fin} · 최대 ${s.mx}`,`end ${s.fin} · max ${s.mx}`))
 +(q[5]&&QHOW[q[5].g]?" — "+QHOW[q[5].g]():q[5]&&q[5].g===2?" — "+tr("리플레이의 처치 관여 기록으로 셈 (정확)","counted from the replay's takedowns (exact)"):q[5]&&q[5].g===1?" — "+tr("재생 구슬 줍기 기록으로 셈 (정확)","counted from the regeneration globes picked up (exact)"):"")
 +(q[4]&&!(q[5]&&q[5].g)?" — "+tr("맞힌 횟수로 센 추정","estimated from the hits")+(q[4]===2?tr(" (죽으면 줄어드는 몫은 빠짐)"," (stacks lost on death not taken off)"):""):"")}
// life / CC once a second (h.vit, "passq" playbacks): one row a hero, over the range (or the whole game)
function VITT(ix){let t=document.getElementById("vitb");
 if(!D.heroes.some(h=>h.vit)||!ix.length){if(t)t.remove();return}
 if(!t){t=document.createElement("table");t.id="vitb";t.className="board vitb";document.getElementById("board").after(t)}
 // columns: one state each, or a few summed (title lists the parts). Keys: hsd vit (pos_script.QCC_KEYS)
 const CC=[[["st"],"기절","Stun"],[["ro"],"이동 불가","Root"],[["si"],"침묵","Silence"],[["sl"],"감속","Slow"],
  [["bl","ta","fe","zz","sx","ts"],"그 외 제어","Other CC",[["bl","실명","Blind"],["ta","도발당함","Taunt"],["fe","공포","Fear"],["zz","수면","Sleep"],["sx","정지","Stasis"],["ts","시간 정지","Time stop"]]],
  [["vu"],"취약","Vulnerable"],[["un"],"저지 불가","Unstoppable"],[["iv","pr"],"무적·보호","Invulnerable",[["iv","무적","Invulnerable"],["pr","보호","Protected"]]],
  [["pc","tc"],"은신","Stealth",[["pc","은신","Stealth"],["tc","잠깐 은신","Brief stealth"]]],[["mo"],"탈것","Mounted"]].filter(c=>D.heroes.some(h=>h.vit&&c[0].some(k=>h.vit[k])));
 const sec=v=>v>=60?mmss(v):(Math.round(v*10)/10)+tr("초","s");
 // fights a hero nearly died in (h.cl: survive.py): [first hit, last hit, damage, life then, lowest %, over, died, lowest % standing, its loop, 1: by structures / minions / mercs]
 const CL=D.heroes.some(h=>h.cl),LP=l=>(l-D.gates)/16,clc=(h,w,f,say)=>{if(!h.cl)return '<td class="dash">-</td>';
  const xs=h.cl.filter(x=>f(x)&&(!w||LP(x[0])>=w[0]&&LP(x[0])<w[1])),ok=xs.filter(x=>!x[6]);if(!xs.length)return '<td><span class="dash">-</span></td>';
  return `<td title="${ok.map(x=>mmss(Math.max(0,LP(x[0])))+" "+say(x)).join("&#10;")}"><b>${ok.length}</b><small>/${xs.length} · ${Math.round(100*ok.length/xs.length)}%</small></td>`};
 let html=`<tr><td colspan="${4+CC.length+1+(CL?2:0)}" class="tsh">${tr("생존·상태","Life & states")}${cur.rg.mode!=="all"?" · "+tr("범위 지정 중","range set"):""} <small style="font-weight:400">${tr("1초마다 읽은 체력, 1/8초마다 센 상태 — 그 상태로 있던 시간","life read every second, states counted every 1/8 s — time spent under each")}</small></td></tr>`
  +`<tr><th></th><th></th><th>${tr("평균 체력","Avg life")}</th><th>${tr("최저 체력","Lowest")}</th>${CL?`<th title="${tr("적 영웅·구조물·돌격병·용병에게 맞아 체력이 20% 아래로 떨어진 교전 중 살아남은 횟수(한 번에 죽은 교전은 뺌). 119경기(영웅 교전만)에서 재 보니 20% 아래로 떨어진 뒤 39%가 죽음. 10·5·3·1% 는 [죽은 원인] 탭에서","Fights with enemy heroes, structures, minions or mercenaries where life fell under 20%: how many it lived through (killed in one go: left out). 39% died after falling under 20% over 119 games (fights with heroes only). 10, 5, 3 and 1%: the [Deaths] tab")}">${tr("위기 생존","Close calls")}</th><th title="${tr("한 교전에서 시작할 때 체력+보호막보다 많은 피해를 받은 횟수 중 살아남은 횟수. 치유나 보호막이 없었으면 죽었을 교전","Fights where the hero took more damage than the life + shield it began with: how many it lived through. Without healing or shields it would have died")}">${tr("체력 넘게 맞고 생존","Outlived its life")}</th>`:""}${CC.map(c=>`<th>${tr(c[1],c[2])}</th>`).join("")}<th>${tr("평균 이동 속도","Avg speed")}</th></tr>`;
 D.heroes.forEach((h,i)=>{if(!ix.includes(i)||!h.vit)return;const v=h.vit,w=win(h),L=v.l.length;
  let a=0,b=L-1;if(w){const lo=D.gates+w[0]*16,hi=D.gates+Math.min(w[1],1e6)*16;while(a<L&&v.l[a]<lo)a++;while(b>=a&&v.l[b]>hi)b--}
  if(b<a){html+=`<tr class="hr t${h.team}">${who(h,i)}<td colspan="${3+CC.length+(CL?2:0)}" class="dash">-</td></tr>`;return}
  let s=0,n=0,mn=1,sp=0,ns=0;for(let k=a;k<=b;k++){if(v.mx[k]>0&&v.hp[k]>0){const f=v.hp[k]/v.mx[k];s+=f;n++;if(f<mn)mn=f}if(v.sp&&v.sp[k]>0){sp+=v.sp[k];ns++}}
  const d=key=>v[key]?Math.max(0,v[key][b]-(a>0?v[key][a-1]:0))/8:null;
  html+=`<tr class="hr t${h.team}">${who(h,i)}<td>${n?Math.round(100*s/n)+"%":"-"}</td><td>${n?Math.round(100*mn)+"%":"-"}</td>${CL?clc(h,w,x=>x.length>7?x[7]<20:x[6]||x[4]<20,x=>tr("체력 ","life ")+PC(x.length>7?x[7]:x[4])+(x[9]?tr(" (구조물·돌격병·용병)"," (structures, minions, mercs)"):""))+clc(h,w,x=>x[5],x=>tr("피해 ","damage ")+fmt(x[2])+tr(" / 체력 "," / life ")+fmt(x[3])):""}${CC.map(c=>{const xs=c[0].map(d),x=xs.some(y=>y!==null)?xs.reduce((p,y)=>p+(y||0),0):null;
   const tip=c[3]?` title="${c[3].map(([k,ko,en])=>tr(ko,en)+" "+sec(d(k)||0)).join(" · ")}"`:"";
   return `<td${tip}>${x===null?"-":x?sec(x):'<span class="dash">0</span>'}</td>`}).join("")}<td title="${tr("움직인 동안의 평균","average while moving")}">${ns?(sp/ns/100).toFixed(2):"-"}</td></tr>`});
 t.innerHTML=html}
// talent effects (2026-12-11): what each talent's own effects did, every measure at once — the records whose skill is
// a talent (D.sk[k].t), summed per hero over the range, with the hits; matched to the picked talent by name for its level
function TALFX(ix){let t=document.getElementById("talfx");
 // cast = times it went off (its records stopping for over 1.5 s = a new one; h.tf), hit = its records on enemies
 // (heroes, structures / minions, mercs: each target, each tick), given = its records on allies or itself (heals)
 const ms=MET.filter(m=>m[0]!=="xp"&&m[0]!=="taken"&&m[0]!=="kdmg"),ENEMY=["hero","siege","merc"],ALLY=["healed","self"],rows=[];
 D.heroes.forEach((h,i)=>{if(!ix.includes(i))return;const w=win(h),acc=new Map();
  for(const m of ms){const mm=h.m[m[0]];if(!mm)continue;for(const r of (mm.raw||mm.rows)){const sk=D.sk[r[0]];if(!sk||!sk.t||!inW(r,w)||!(r[2]>0))continue;
   const a=acc.get(r[0])||{};const c=a[m[0]]||[0,0];c[0]+=r[2];c[1]+=r[4]||0;a[m[0]]=c;acc.set(r[0],a)}}
  const tOf=k=>{const n=D.sk[k].n;return h.talents.find(y=>y.name===n||n.startsWith(y.name)||y.name.startsWith(n))},lvOf=k=>{const x=tOf(k);return x?x.lv:99};
  [...acc.keys()].sort((a,b)=>lvOf(a)-lvOf(b)).forEach(k=>{const f=(h.tf||{})[D.sk[k].n],a=acc.get(k),n=ks=>ks.reduce((s,x)=>s+(a[x]?a[x][1]:0),0);
   rows.push([h,i,k,a,lvOf(k),tOf(k),f?f.filter(lp=>!w||(lp-D.gates)/16>=w[0]&&(lp-D.gates)/16<w[1]).length:null,n(ENEMY),n(ALLY)])})});
 const used=ms.filter(m=>rows.some(r=>r[3][m[0]]));
 if(!rows.length){if(t)t.remove();return}
 if(!t){t=document.createElement("table");t.id="talfx";t.className="board vitb";const v=document.getElementById("vitb");(v||document.getElementById("board")).after(t)}
 const cnt=x=>x?`<b>${fmt(x)}</b>`:'<span class="dash">-</span>';
 let html=`<tr><td colspan="${7+used.length}" class="tsh">${tr("특성 효과","Talent effects")}${cur.rg.mode!=="all"?" · "+tr("범위 지정 중","range set"):""} <small style="font-weight:400">${tr("시전 = 특성이 발동한 횟수(추정: 기록이 1.5초 넘게 끊기면 새 시전, 아무것도 못 맞힌 시전은 안 셈) · 적중 = 적(영웅·구조물·돌격병·용병)에게 터진 횟수(대상마다·틱마다) · 부여 = 아군이나 자신에게 준 횟수(치유 틱마다). 기본 기술을 키우는 특성은 그 기술 기록에 섞여 여기 안 나올 수 있음","Cast = times the talent went off (estimate: its records stopping for over 1.5 s = a new cast; casts that touched nothing are not seen) · Hit = times it landed on enemies (heroes, structures, minions, mercs; each target, each tick) · Given = times it went to allies or itself (each heal tick). Talents that only boost a basic ability stay in that ability's records")}</small></td></tr>`
  +`<tr><th></th><th></th><th>${tr("레벨","Lv")}</th><th>${tr("효과","Effect")}</th><th>${tr("시전","Cast")}</th><th>${tr("적중","Hit")}</th><th>${tr("부여","Given")}</th>${used.map(m=>`<th>${tr(m[1],m[3])}</th>`).join("")}</tr>`;
 let last=-1;rows.forEach(([h,i,k,a,lv,tx,nf,ne,na])=>{const sk=D.sk[k],ic=tx&&tx.icon?D.icons[tx.icon]:null;
  html+=`<tr class="hr t${h.team}">${i!==last?who(h,i):"<td></td><td></td>"}<td>${lv<99?lv:"-"}</td><td style="text-align:left">${ic?`<img src="${ic}" alt="" style="width:20px;height:20px;vertical-align:middle;margin-right:4px;border-radius:3px">`:""}${LANG==="en"&&sk.e?sk.e:sk.n}</td>`
   +`<td>${nf==null?'<span class="dash">-</span>':cnt(nf)}</td><td>${cnt(ne)}</td><td>${cnt(na)}</td>`
   +used.map(m=>{const c=a[m[0]];return c?`<td>${CCM(m[0])?(Math.round(c[0]*10)/10)+tr("초","s"):fmt(Math.round(c[0]))}</td>`:'<td class="dash">-</td>'}).join("")+"</tr>";last=i});
 t.innerHTML=html}
// quest stacks by section (2026-12-11): one row a quest, a column a section — every 5 minutes or the team's talent
// tiers (1·4·7·10·13·16·20). Cell = stacks gained in it (big) and held at its end (small); ✔ = completed there
function QSEG(ix){let t=document.getElementById("questseg");
 const rows=[];D.heroes.forEach((h,i)=>{if(!ix.includes(i))return;(h.quest||[]).forEach(q=>{if(!QNO(q)&&!q[3].length&&!(q[5]&&q[5].x))return;const x=h.talents.find(y=>y.id===q[0])||QBX(q);rows.push([h,i,q,x])})});
 if(!rows.length){if(t)t.remove();return}
 if(!t){t=document.createElement("table");t.id="questseg";t.className="board vitb";const v=document.getElementById("talfx")||document.getElementById("vitb");(v||document.getElementById("board")).after(t)}
 const md=cur.qseg||"time",end=D.end;   // D.end: seconds from the gates
 const cuts=team=>{if(md==="time"){const c=[];for(let s=0;s<end;s+=300)c.push([s,Math.min(end,s+300),`${s/60}~${Math.min(Math.ceil(end/60),s/60+5)}${tr("분","m")}`]);return c}
  const at=(D.teams[team]||{}).at||{},T=[1,4,7,10,13,16,20].filter(l=>l===1||at[l]!==undefined);
  return T.map((l,k)=>{const n=T[k+1];return [l===1?0:at[l],n!==undefined?at[n]:end,n!==undefined?`Lv ${l}~${n-1}`:`Lv ${l}~`]})};
 const ncol=Math.max(...rows.map(r=>cuts(r[0].team).length));
 const btn=(k,ko,en)=>`<button class="mini${md===k?" on":""}" data-qseg="${k}">${tr(ko,en)}</button>`;
 let html=`<tr><td colspan="${4+ncol}" class="tsh">${tr("퀘스트 스택 구간별","Quest stacks by section")} ${btn("time","5분마다","every 5 min")} ${btn("lv","레벨 구간","level tiers")} <small style="font-weight:400">${tr("큰 숫자 = 그 구간에 쌓은 스택, 작은 숫자 = 구간 끝에 가진 스택. ✔ = 그 구간에 완료(리플레이에 기록된 정확한 완료만 — 지금은 나지바 대유행뿐), ≈도달 = 추정 스택이 목표에 닿음(완료 시점은 리플레이에 안 남음). 레벨 구간은 그 팀이 특성 레벨에 닿은 때로 나눔. ≈ = 맞힌 횟수로 센 추정, ? = 셀 수 없음","big = stacks gained in the section, small = held at its end. ✔ = completed there (only completions the replay records — now Nazeebo's Pandemic), ≈reached = the estimate reached the target (completion isn't recorded). Level tiers: when the team reached each talent level. ≈ = estimated from the hits, ? = can't be counted")}</small></td></tr>`;
 let last=-1,lt=-1;rows.forEach(([h,i,q,x])=>{const c=cuts(h.team),ic=x&&x.icon?D.icons[x.icon]:null,tg=q[1];
  if(last<0||(md==="lv"&&h.team!==lt))html+=`<tr><th></th><th></th><th>${tr("퀘스트","Quest")}</th><th>${tr("끝","End")}</th>${c.map(z=>`<th>${z[2]}</th>`).join("")}${"<th></th>".repeat(ncol-c.length)}</tr>`;
  const X=q[5]&&q[5].x?(q[5].x-D.gates)/16:null;   // exact completion, game seconds
  if(QNO(q)){html+=`<tr class="hr t${h.team}">${who(h,i)}<td style="text-align:left">${ic?`<img src="${ic}" alt="" style="width:20px;height:20px;vertical-align:middle;margin-right:4px;border-radius:3px">`:""}${QQ} ${x?(LANG==="en"&&x.ne?x.ne:x.name):q[0]}${x&&x.lv?` <small>(${x.lv})</small>`:""}</td><td>${QQ}</td>${X!=null?c.map(([a,b])=>`<td${X>=a&&X<b?"":' class="dash"'}>${X>=a&&X<b?`✔ ${mmss(X)}`:"-"}</td>`).join("")+'<td></td>'.repeat(ncol-c.length):`<td colspan="${ncol}" class="dash" style="text-align:left">${QWHY(q)}</td>`}</tr>`;last=i;lt=h.team;return}
  const S=sec=>QAT(q[3],D.gates+sec*16),fin=S(end);
  html+=`<tr class="hr t${h.team}">${who(h,i)}<td style="text-align:left">${ic?`<img src="${ic}" alt="" style="width:20px;height:20px;vertical-align:middle;margin-right:4px;border-radius:3px">`:""}${q[4]?"≈ ":""}${x?(LANG==="en"&&x.ne?x.ne:x.name):q[0]}${x&&x.lv?` <small>(${x.lv})</small>`:""}</td><td><b>${fmt(fin)}</b>${tg?`<small>/${tg}</small>`:""}</td>`
   +c.map(([a,b])=>{if(x&&D.gates+b*16<x.loop)return '<td class="dash">-</td>';const va=S(a),vb=S(b),g=vb-va,dn=X!=null&&X>=a&&X<b,rc=X==null&&tg&&va<tg&&vb>=tg;
    return `<td${g||dn?"":' class="dash"'}>${g?`<b>${g>0?"+":""}${fmt(g)}</b>`:"0"}${dn?` ✔`:rc?` <span title="${tr("추정 스택이 목표에 닿음 (완료 시점은 리플레이에 기록되지 않음)","the estimate reached the target (completion isn't recorded)")}">≈${tr("도달","reached")}</span>`:""}<br><small>${fmt(vb)}</small></td>`}).join("")+'<td></td>'.repeat(ncol-c.length)+"</tr>";last=i;lt=h.team});
 t.innerHTML=html;t.querySelectorAll("[data-qseg]").forEach(b=>b.onclick=()=>{cur.qseg=b.dataset.qseg;QSEG(ix)})}
function talents(){
 const tb=document.getElementById("board"),T=[1,4,7,10,13,16,20],BQ=D.heroes.some(QBASE);tb.className="board tal";
 tb.innerHTML="<tr><th></th><th></th>"+(BQ?`<th class="tc" title="${tr("영웅 기본 퀘스트 (특성 없이 처음부터)","The hero's own quest (no talent needed)")}">${tr("기본 퀘스트","Own quest")}</th>`:"")+T.map(t=>`<th class="tc">${tr(t+"레벨","Level "+t)}</th>`).join("")+(window.DONUT_SITE?"<th></th>":"")+"</tr>";
 const ix=IDX();if(!ix.length)tb.innerHTML+=HINT();
 D.heroes.forEach((h,i)=>{if(!ix.includes(i))return;const r=tb.insertRow();r.className="hr t"+h.team;
  r.innerHTML=who(h,i)+(BQ?[0]:[]).concat(T).map(t=>{const x=t?h.talents.find(y=>y.lv===t):QBASE(h);
   return x?`<td class="tc" title="${TLN(x)}${t?` (${clock(x.loop)})`:""}${QTIP(h,x)}">${x.icon?`<img class="tal" src="${D.icons[x.icon]}" alt="">`:""}<small>${TLN(x)}</small>${QCELL(h,x)}</td>`:'<td class="tc dash">-</td>'}).join("")+buildGo(h);
  r.style.cursor="pointer";r.title=tr("눌러서 이 영웅의 세부 통계","Click for this hero's detail stats");if(!CMP()&&cur.h===i)r.classList.add("cur");if(cur.sel.has(i))r.classList.add("pk");
  r.onclick=e=>{if(e.target.closest("button,a"))return;if(!CMP()&&cur.h===i){cur.h=null;cur.view=null}else{cur.h=i;cur.view="one";cur.a=cur.b=null}board();show()}});
 VITT(ix.length?ix:D.heroes.map((_,i)=>i));TALFX(ix.length?ix:D.heroes.map((_,i)=>i));QSEG(ix.length?ix:D.heroes.map((_,i)=>i));
 const pick=CMP()?[...cur.sel].sort((a,b)=>a-b):cur.h!==null?[cur.h]:[],ts=document.getElementById("tstat");
 if(pick.length){scores(ts,pick);ts.insertRow(0).innerHTML=`<td colspan="${COLS.length+3}" class="tsh">${tr("통계","Stats")}${cur.rg.mode!=="all"?" · "+tr("범위 지정 중","range set"):""}</td>`}
 else ts.innerHTML=`<tr><td class="tsh" style="font-weight:400">${tr("영웅 줄을 누르면 그 영웅의 통계와 도넛이 나옵니다","Click a hero row for their stats and donuts")}</td></tr>`;
 panel();
}
// death recap: every death of every hero; a click opens what hit him in the seconds before, in the side panel
function deaths(){
 bmbar();const tb=document.getElementById("board"),ix=IDX();tb.className="board";
 tb.innerHTML="<tr><th></th><th></th><th class=\"tl\">"+tr("죽은 시각 — 경기 시계 기준 (누르면 죽기 전 받은 피해)","Deaths — game clock (click: damage taken before the death)")+"</th></tr>";
 if(!ix.length)tb.innerHTML+=HINT();
 D.heroes.forEach((h,i)=>{if(!ix.includes(i))return;const r=tb.insertRow();r.className="hr t"+h.team+(cur.h===i?" cur":"");
  r.innerHTML=who(h,i)+`<td class="tl">${h.deaths.map((d,j)=>`<button class="chip${cur.h===i&&!cur.sv&&cur.dj===j?" on":""}" data-j="${j}" title="${tr("처치","Killed by")}: ${KL(d).join(", ")}">${clock(d.loop)}</button>`).join("")||'<span class="dash">'+tr("죽지 않음","No deaths")+'</span>'}</td>`;
  r.querySelectorAll(".chip").forEach(b=>b.onclick=()=>{cur.h=i;cur.sv=false;cur.dj=+b.dataset.j;cur.a=cur.b=null;deaths();draw()})});
 SAVES(tb,ix);
 const d=cur.h!==null&&cur.dj!==null?DL(D.heroes[cur.h])[cur.dj]:null;
 panel(d&&cur.sv?SVT(d):d?`${clock(d.loop)} ${tr("죽음","death")} · ${tr("처치","killed by")} ${KL(d).join(", ")}`:"");
}
// fights a hero nearly died in and lived (h.saves: survive.py), under the deaths: pick how low its life went
const LTS=[20,10,5,3,1],PC=x=>x<.1?"<0.1%":(x<10?Math.round(x*10)/10:Math.round(x))+"%",SVOK=(s,t)=>t==="o"?s.over:s.low<t,
 SVT=d=>{const hl=d.heal.reduce((s,x)=>s+x[1],0);return `${clock(d.loop)} ${tr("살아남음","lived")} · ${tr("최저 체력","lowest life")} ${PC(d.low)} · ${d.npc?tr("받은 피해","damage taken"):tr("적 영웅에게 받은 피해","damage from heroes")} ${fmt(d.dmg)}${d.life?` / ${tr("시작 체력+보호막","life + shield at the start")} ${fmt(d.life)}`:""}`
  +(d.killers.length?` · ${d.npc?tr("때린 쪽","hit by"):tr("때린 영웅","hit by")} ${KL(d).join(", ")}`:"")+(hl?` · ${tr("받은 치유","healed")} ${fmt(hl)} (${d.heal.slice(0,3).map(x=>name(1,x[0])+" "+fmt(x[1])).join(", ")})`:"")+(d.shield?` · ${tr("보호막이 막음","shields took")} ${fmt(d.shield)}`:"")};
// what "lived 3 of 9" means, and how it goes with the deaths listed above
const SVN=(h,T,n)=>{const cl=h.cl.filter(x=>T==="o"?x[5]:x[7]<T),ok=cl.filter(x=>!x[6]).length,dd=n-ok,all=h.deaths.length;
 return (T==="o"?tr(`시작 체력+보호막보다 많이 맞은 교전 ${n}번: ${ok}번 살아남고(왼쪽 버튼) ${dd}번 죽음.`,`${n} fights with more damage than the life + shield at the start: lived ${ok} (the buttons), died ${dd}.`)
  :tr(`체력이 ${T}% 아래로 떨어진 교전 ${n}번: ${ok}번 살아남고(왼쪽 버튼) ${dd}번 그대로 죽음.`,`${n} fights where life fell under ${T}%: lived ${ok} (the buttons), died ${dd}.`))
  +(dd&&all>=dd?tr(` 이 ${dd}번은 위 표의 죽음 ${all}번에 들어 있음.`,` Those ${dd} are among the ${all} deaths listed above.`)
   +(all>dd?(T==="o"?tr(` 나머지 ${all-dd}번은 그보다 적게 맞고 죽음(체력이 이미 낮았음 등).`,` The other ${all-dd}: killed by less than that (life already low, for one).`)
    :tr(` 나머지 ${all-dd}번은 체력이 ${T}% 위일 때 한 번에 죽어서 여기에 안 셈.`,` The other ${all-dd}: killed in one go from over ${T}%, not counted here.`)):""):"")};
function SAVES(tb,ix){const has=D.heroes.some(h=>h.saves),r0=tb.insertRow(),T=cur.lt;
 const TIP=tr("체력이 이 아래로 떨어지고도 살아남은 교전. 적 영웅과 싸운 교전에, 구조물·돌격병·용병 때문에 떨어진 것도 더함(점선). 20% 에는 10·5·3·1% 도 들어 있음. 119경기(영웅 교전만)에서 재 보니 한 영웅이 한 경기에 20% 는 2.7번, 10% 는 1.4번, 5% 는 0.7번, 3% 는 0.5번, 1% 는 0.2번쯤 살아남음. 1초마다 읽은 체력에 그 사이 맞은 피해와 치유를 더해 셈","Fights where life fell under this and the hero lived: with enemy heroes, or (dashed) because of structures, minions and mercenaries. 20% holds 10, 5, 3 and 1% too. Over 119 games (fights with heroes only) a hero lived through about 2.7 (20%), 1.4 (10%), 0.7 (5%), 0.5 (3%) and 0.2 (1%) a game. Life read once a second, plus the hits and heals between two readings");
 r0.innerHTML=`<td colspan="3" class="tsh" style="padding-top:14px"><b>${tr("죽을 피해를 넘긴 사례","Close calls lived through")}</b> `+(has?`<span title="${TIP}">${tr("최저 체력","Lowest life")}</span> `+LTS.map(t=>`<button class="mini${T===t?" on":""}" data-t="${t}" title="${TIP}">${t}%↓</button>`).join(" ")
  +` <button class="mini${T==="o"?" on":""}" data-t="o" title="${tr("한 교전에서 시작할 때 체력+보호막보다 많은 피해를 받고도 살아남음 — 치유·보호막이 없었으면 죽었을 교전","Took more damage in one fight than the life + shield it began with, and lived: without healing or shields it would have died")}">${tr("체력보다 많이 맞음","Outlived its life")}</button> <small style="font-weight:400">${tr("버튼 = 살아남은 교전(누르면 그때 받은 피해). 오른쪽 = 그 아래로 떨어진 교전 중 생존·죽음, 죽음은 위 표에 있음","button = a fight it lived through (click: damage taken). Right = lived / died of the fights that went under; the deaths are in the table above")}</small>`
  :`<small style="font-weight:400">${tr("체력 기록이 없는 경기 — 재생해서 자세한 통계를 새로 만들면 나옴","No life record in this game: make the full stats again by playing the replay")}</small>`)+"</td>";
 if(!has)return;r0.querySelectorAll("[data-t]").forEach(b=>b.onclick=()=>{cur.lt=b.dataset.t==="o"?"o":+b.dataset.t;if(cur.sv){cur.h=cur.dj=null;cur.sv=false;cur.a=cur.b=null}deaths();save()});
 D.heroes.forEach((h,i)=>{if(!ix.includes(i))return;const r=tb.insertRow(),xs=(h.saves||[]).map((s,j)=>[s,j]).filter(x=>SVOK(x[0],T)),cl=(h.cl||[]).filter(x=>T==="o"?x[5]:x[7]<T),n=cl.length,sv=cl.filter(x=>!x[6]).length;r.className="hr t"+h.team+(cur.h===i&&cur.sv?" cur":"");
  r.innerHTML=who(h,i)+`<td class="tl">${xs.map(([s,j])=>`<button class="chip${cur.h===i&&cur.sv&&cur.dj===j?" on":""}"${s.npc?' style="border-style:dashed"':""} data-j="${j}" title="${SVT(s)}">${clock(s.loop)} <small>${T==="o"?tr("체력의 ","")+Math.round(100*s.dmg/Math.max(1,s.life))+"%"+tr(""," of life"):PC(s.low)}</small></button>`).join("")||'<span class="dash">-</span>'}${n?` <small class="px" style="cursor:help" title="${SVN(h,T,n)}">${tr(`${n}번 중 ${sv}번 생존`,`lived ${sv} of ${n}`)}${n>sv?tr(` · ${n-sv}번 죽음`,` · died ${n-sv}`):""}</small>`:""}</td>`;
  r.querySelectorAll(".chip").forEach(b=>b.onclick=()=>{cur.h=i;cur.sv=true;cur.dj=+b.dataset.j;cur.a=cur.b=null;deaths();draw()})})}
function head(cmp){
 const m=document.getElementById("metrics");m.innerHTML="";
 // a stat with nothing for the hero(es) shown (in the range set) gets ✕ and can't be picked; the shown one moves off it
 const who=cmp?[...cur.sel]:cur.h!==null?[cur.h]:[],ok=k=>who.some(i=>{const h=D.heroes[i],x=h.m[k],w=win(h);return !!x&&RW(x).some(r=>r[2]>0&&inW(r,w))});
 if(cur.tab!=="death"&&who.length&&!ok(cur.m)){const f=MET.find(x=>ok(x[0]));if(f){cur.m=f[0];cur.a=cur.b=null}}
 if(cur.tab!=="death")MET.forEach(([k,l,_,le])=>{if((k==="hcut"||k==="kdmg")&&!D.heroes.some(h=>h.m[k]))return;const b=document.createElement("button");b.textContent=tr(l,le);if(CCT2[k])b.title=tr(...CCT2[k]);if(k===cur.m)b.className="on";
  if(who.length&&!ok(k)){b.disabled=true;b.className="none";b.textContent+=" ✕";b.title=tr("기록 없음 (이 범위)","Nothing recorded (in this range)")}
  b.onclick=()=>{cur.m=k;cur.a=cur.b=null;const c=Object.keys(BM).find(x=>BM[x]===k);if(c!==undefined&&cur.tab!=="death")cur.sc=+c;if(cur.tab==="death")draw();else{board();show();save()}};m.appendChild(b)});   // board: the gold box follows the measure
 const lab=MT()[2],ds=document.getElementById("dims");ds.innerHTML='<span class="team">'+(cmp?tr("나누기","Split"):tr("먼저","First"))+'</span>';
 (cmp?[[By(tr("영웅","hero")),2],[By(SKD()),0],[By(lab),1]]:[[By(SKD()),0],[By(lab),1]]).forEach(([l,d])=>{const b=document.createElement("button");b.textContent=l;if(d===(cmp?cur.cdim:cur.dim))b.className="on";
  b.onclick=()=>{if(cmp)cur.cdim=d;else cur.dim=d;cur.a=cur.b=null;cur.ca=[null,null];if(cur.tab==="death")draw();else show()};ds.appendChild(b)});
 if(cmp){if(cur.cd2===cur.cdim)cur.cd2=cur.cdim===0?1:0;ds.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:14px">'+tr("그다음","Then")+'</span>');
  [[By(tr("영웅","hero")),2],[By(SKD()),0],[By(lab),1]].filter(([_,d])=>d!==cur.cdim).forEach(([l,d])=>{const b=document.createElement("button");b.textContent=l;if(d===cur.cd2)b.className="on";
   b.onclick=()=>{cur.cd2=d;show()};ds.appendChild(b)})}
 ds.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:14px">'+tr("값","Value")+'</span>');
 [["abs",tr("절대값","Amount")],["pct",tr("비율","Share")],["n",tr("횟수","Count")],["avg",tr("평균","Average")]].forEach(([k,l])=>{const b=document.createElement("button");b.textContent=l;if(k===VM()&&!HPD())b.className="on";
  if(k==="avg"){b.title=tr("도넛은 합계 그대로, 아래 막대는 1회 평균(합계 ÷ 맞힌 횟수)","Donuts keep the totals; the bars below show the amount per hit (total ÷ hits)");
   if(D._cnt&&AVGOFF()){b.disabled=true;b.title=CMP()?tr("평균은 영웅 한 명의 통계 화면에서만","Averages only in one hero's stats"):tr("점수에 맞춰 늘린 값이라 평균이 커 보임 — 영웅 피해·치유·자신 치유·받은 피해·강한/약한 제어에서만","Scaled up to the score, an average would read high: hero damage, healing, self healing, damage taken and CC only")}}
  if((k==="n"||k==="avg")&&!D._cnt){b.disabled=true;b.title=D.quick?tr("간이 통계엔 횟수가 없음 — 재생해서 자세한 통계를 만드세요","Quick stats have no counts: make the full stats by playing the replay"):tr("이 파일엔 횟수가 없음 — 다시 만들면 생김","This file has no counts: make it again")}
  b.onclick=()=>{cur.vm=k;if(cur.tab==="death")draw();else show()};ds.appendChild(b)});
 if(cur.tab==="death"){const x=DLV(),b=document.createElement("button");b.textContent=tr("체력 대비","% of life");if(cur.vm==="hp"&&HPD())b.className="on";
  b.title=x&&x.mx?tr(`받은 피해 ÷ 그때 최대 체력 (${x.lv}레벨 · ${fmt(Math.round(x.mx))})`,`damage taken ÷ life max then (level ${x.lv} · ${fmt(Math.round(x.mx))})`):tr("이 결과엔 체력 기록이 없음 — 새로 재생해서 만든 결과에만 있음","No life record in this result: only in results made by a new playback");
  if(!(x&&x.mx))b.disabled=true;b.onclick=()=>{cur.vm="hp";draw()};ds.appendChild(b);
  if(x)ds.insertAdjacentHTML("beforeend",`<span class="team" style="margin-left:14px">${cur.sv?tr(`그때 ${x.lv}레벨`,`Level ${x.lv} then`):tr(`죽을 때 ${x.lv}레벨`,`Level ${x.lv} at death`)}${x.mx?` · ${tr("최대 체력","life max")} <b>${fmt(Math.round(x.mx))}</b>`:""}</span>`)}
 if(HASADJ()&&cur.tab!=="death"){ds.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:14px" title="'+tr("켬: 추정을 넣어 나눔(점수에 맞춤·기본/특성/방어 나눔·군중 제어 기술별). 끔: 게임 기록 그대로만","On: estimates added (scaled to the score, split into base / talents / armor, CC by skill). Off: the game's records only")+'">'+tr("보정","Estimates")+'</span>');
  [[true,tr("켬","On")],[false,tr("끔","Off")]].forEach(([k,l])=>{const b=document.createElement("button");b.textContent=l;if(k===cur.adj)b.className="on";b.onclick=()=>{cur.adj=k;cur.a=cur.b=null;cur.ca=[null,null];refresh()};ds.appendChild(b)})}
 else if(D.quick&&cur.tab!=="death"){ds.insertAdjacentHTML("beforeend",'<span class="team" style="margin-left:14px">'+tr("보정","Estimates")+'</span>');const b=document.createElement("button");b.textContent=tr("없음","None");b.disabled=true;b.title=tr("간이 통계는 점수 합계뿐이라 보정할 것이 없음 — 재생해서 자세한 통계를 만들면 켜고 끌 수 있음","Quick stats are score totals only, nothing to estimate: make the full stats to switch estimates on / off");ds.appendChild(b)}
 const MM=cmp?D.heroes[cur.sel.size?[...cur.sel][0]:0].m[cur.m]:M();
 const nt=(VM()==="n"?tr("횟수 = 잡힌 기록 수 (지속 피해·치유는 틱마다 1회, CC 는 걸린 횟수, 일반 공격 추가분은 0회). 점수로 채운 몫(기록 없음·기술 미확인)은 횟수 없음. 공성은 구조물·돌격병에 피해 비율로 나눔. ","Count = records caught (damage / healing over time: one per tick; CC: times applied; the auto-attack bonus: 0). Score-filled shares (no record / skill unknown) have none. Siege counts are split between structures and minions by damage. "):"")+(!ADJ()&&MM.raw?tr("보정 끔: 게임 기록 그대로 — 점수에 맞춰 늘리지 않고, 기록에 없는 점수는 '(기록 없음)' 한 조각. CC 는 게임 점수의 종류별 합계만. 이름 뒤 ? 는 기록 번호로 짐작한 이름. ","Estimates off: the game's records as they are — not scaled to the score; score without records is one '(no record)' slice. CC: the score's totals by kind only. A ? after a name: named from the record number by a guess. "):(NOTE(MM)||""))+((cmp?cur.rg.mode!=="all":win())?tr(" — 범위 지정 중: 기록이 없는 몫(기록 없음·기술 미확인)은 빠지고, 점수로 맞춘 항목은 경기 전체 비율을 그대로 씀"," — range set: shares without records (no record / skill unknown) drop out; score-scaled items keep the whole-game scale"):"");
 document.getElementById("mform").innerHTML=cmp?"":formula(MM);
 const mn=document.getElementById("mnote"),es=cur.tab==="death"||!ADJ()&&MM.raw?null:MM.est;mn.innerHTML=(es?`<button class="mest" data-u="${es}">${WHYD()[es].t} ?</button>`:"")+'<span></span>';mn.lastChild.textContent=nt;mn.title=nt;
 let fv=document.getElementById("ff-v");if(!fv){fv=document.createElement("button");fv.id="ff-v";fv.className="fold";ds.before(fv);
  fv.onclick=()=>{FOLD.v=!FOLD.v;document.body.classList.toggle("f-v",!!FOLD.v);try{localStorage.setItem("donut.fold",JSON.stringify(FOLD))}catch(e){}}}
 document.body.classList.toggle("f-v",!!FOLD.v);fv.innerHTML=`<span>${tr("보기 설정","View options")}</span><small>${[...ds.querySelectorAll("button.on")].map(b=>b.textContent).join(" · ")}</small><i>▾</i>`;
}
function draw(){if(cur.tab==="death")undoMark();
 head();
 const multi=cur.tab!=="death"&&!MOB()&&cur.more.length>0;document.getElementById("panel").classList.toggle("multi",multi);
 const mn=document.querySelector("#panel>.main"),z=dsize(mn);drawOne(mn,cur,z);drawMore(multi,z)}
function styleMain(mn,z){mn.style.gridTemplateColumns=z.one?"minmax(0,1fr)":"";mn.style.overflow=z.one?"auto":"";mn.classList.toggle("one",z.one)}
function drawMore(on,z){const box=document.getElementById("more");if(!on){box.innerHTML="";return}
 cur.more=cur.more.filter(s=>s.h!==cur.h&&D.heroes[s.h]);
 box.innerHTML=cur.more.map((s,j)=>{const h=D.heroes[s.h];return `<div class="mpan t${h.team}" data-j="${j}"><div class="mhead">${h.icon?`<img class="ic" src="${D.icons[h.icon]}" alt="">`:""}<b>${hn(h)}</b><span class="px">${h.player||""}</span>`
  +`<button class="up" title="${tr("이 영웅을 맨 위(설명·계산식이 붙는 자리)로","Move this hero to the top (with the notes and formula)")}">${tr("맨 위로 ▲","To top ▲")}</button><button class="x">${tr("닫기 ✕","Close ✕")}</button></div>`
  +`<div class="main"><div class="pane big"><h2></h2><div class="donut"></div><div class="legend"></div></div><div class="pane side"><h2></h2><div class="donut"></div><div class="legend" hidden></div><div class="detail"></div></div></div></div>`}).join("");
 box.querySelectorAll(".mpan").forEach(p=>{const s=cur.more[+p.dataset.j],mn=p.querySelector(".main");
  p.querySelector(".x").onclick=()=>{cur.more=cur.more.filter(x=>x!==s);board();show()};
  p.querySelector(".up").onclick=()=>{const o={h:cur.h,a:cur.a,b:cur.b};cur.h=s.h;cur.a=s.a;cur.b=s.b;Object.assign(s,o);board();show()};
  if(!D.heroes[s.h].m[cur.m]){mn.innerHTML='<div class="empty">'+tr("이 영웅은 이 항목 기록 없음","Nothing recorded for this hero here")+"</div>";return}
  styleMain(mn,z);drawOne(mn,s,z)})}
// donut sizes from the first panel's room (the others get the same)
function dsize(mn){const mh=mn.clientHeight,mw=mn.clientWidth,cl=(v,a,b)=>Math.round(Math.max(a,Math.min(b,v)));
 const one=mw<860;styleMain(mn,{one});   // side by side only when each donut still has room for its labels (pw-240>=170 below); 640 lost them at 640-860 px (2026-12-09)
 const s1=one?cl(Math.min(mh*0.6,mw/2.1),160,340):cl(Math.min(mh-150,mw*0.5/2.1),160,380),sd1=cl(s1*0.55,110,170),s2=one?cl(mw/2.4,130,260):cl(Math.min(mh*0.45-30,mw*0.45/2.3),130,260),sd2=cl(s2*0.7,105,150);
 let [S1,D1,S2,D2]=[s1,sd1,s2,sd2];if(!MOB()){const pw=one?mw:mw/2-16,fit=(S,Dd,hf)=>S+2*Dd<=pw?(S=Math.max(Math.min(S,pw-300),Math.min(S,280)),[S,Math.min(220,Math.max(Dd,Math.floor((pw-S)/2)-2))]):pw-240>=170?[pw-240,120]:[cl(Math.min(pw-12,mh*hf),140,300),4];[S1,D1]=fit(S1,D1,0.42);[S2,D2]=fit(S2,D2,0.36)}   // labels beside a donut only when they fit; else the list next to it names the slices
 if(MOB()){const w=document.getElementById("panel").clientWidth-28,p=PORT();const C=p?50:56;S1=p?cl(w-2*C-6,150,250):cl(Math.min(w*0.5-2*C,innerHeight*0.55),150,250);S2=p?cl(w-2*C-40,140,220):cl(Math.min(w*0.45-2*C,innerHeight*0.5),140,220);D1=D2=C}   // portrait: the donut with icon + share labels on its own row, its list under it (2026-12-09)   // portrait: donut left, its list right: the board and the donut on one screen
 return {one,S1,D1,S2,D2}}
// one hero's two donuts and bars into a .main box; st = {h, a, b} (the first panel's is cur itself)
function drawOne(mn,st,z){const sh=cur.h;cur.h=st.h;try{
 const met=MT(),d1=cur.dim,d2=1-d1,dl=[SKD(),met[2]],q=s=>mn.querySelector(s),i1=ann(group(d1),group(d1,null,true));
 if(st.a!==null&&!i1.some(x=>x.k===st.a))st.a=null;
 q(".big h2").textContent=hn(H())+" · "+met[1]+" · "+by(dl[d1]);
 donut(q(".big .donut"),q(".big .legend"),i1,d1,st.a,k=>{st.a=st.a===k?null:k;st.b=null;draw()},met[1],z.S1,z.D1);
 const i2=ann(group(d2,st.a===null?null:[d1,st.a]),group(d2,st.a===null?null:[d1,st.a],true));
 q(".side h2").textContent=(st.a===null?tr("전체","All"):name(d1,st.a))+" → "+by(dl[d2]);
 donut(q(".side .donut"),q(".side .legend"),i2,d2,st.b,k=>{st.b=st.b===k?null:k;draw()},st.a===null?tr("전체","All"):name(d1,st.a),z.S2,z.D2);
 if(st.b===null){bars((st.a===null?tr("전체","All"):name(d1,st.a))+" · "+by(dl[d2]),i2,d2,q(".detail"))}
 else{const rows=RW(M()).filter(r=>inR(r)&&(st.a===null||r[d1]===st.a)&&r[d2]===st.b);
  const m=new Map(),J=new Map(),C=new Map();rows.forEach(r=>{m.set(r[d1],(m.get(r[d1])||0)+V(r));C.set(r[d1],(C.get(r[d1])||0)+(r[4]||0));jadd(J,r[d1],r)});
  const fm=new Map();RW(M()).filter(r=>(st.a===null||r[d1]===st.a)&&r[d2]===st.b).forEach(r=>fm.set(r[d1],(fm.get(r[d1])||0)+V(r)));
  bars(name(d2,st.b)+(st.a===null?"":" · "+name(d1,st.a))+" → "+by(dl[d1]),ann([...m].map(([k,v])=>({k,v,c:C.get(k),j:J.get(k)})).sort((a,b)=>b.v-a.v),[...fm].map(([k,v])=>({k,v}))),d1,q(".detail"))}
 }finally{cur.h=sh}}
// compare: each team's picked heroes added up, one donut per team (split by hero / skill / other side), totals bar on top
function cgroup(t,dim,all,filt){const m=new Map(),key=(r,i,d)=>d===2?i:r[d];[...cur.sel].filter(i=>SD(i)===t).forEach(i=>{const h=D.heroes[i],w=all?null:win(h);
 RW(h.m[cur.m]).forEach(r=>{if(!inW(r,w)||filt&&key(r,i,filt[0])!==filt[1])return;const k=key(r,i,dim);m.set(k,(m.get(k)||0)+V(r))})});
 return [...m].map(([k,v])=>({k,v})).filter(x=>x.v>0).sort((a,b)=>b.v-a.v)}
/* the two totals as a split of 100 ("43 : 57"); a side above 0 but under 0.5% shows "<1" so it never reads as nothing */
function RAT(a,b){const n=a+b,x=Math.round(a/n*100),f=(v,w)=>v>0&&w===0?"<1":v<n&&w===100?">99":String(w);return `<div class="ratio" title="${tr("두 합계를 100으로 놓은 비율","the two totals as a split of 100")}"><span class="t0">${f(a,x)}</span> : <span class="t1">${f(b,100-x)}</span></div>`}
function drawCmp(){
 panel();head(true);
 const met=MT(),d=cur.cdim,dl=[SKD(),met[2],tr("영웅","hero")],cm=document.getElementById("cmp"),cl=(v,a,b)=>Math.round(Math.max(a,Math.min(b,v)));
 const ids=t=>[...cur.sel].filter(i=>SD(i)===t).sort((a,b)=>a-b),S=[0,1].map(t=>({t,ids:ids(t),it:ann(cgroup(t,d),cgroup(t,d,true))}));
 S.forEach(x=>x.tot=x.it.reduce((s,y)=>s+y.v,0));
 const nm=x=>x.ids.map(i=>hn(D.heroes[i])).join(" · ")||tr("고른 영웅 없음","no heroes picked"),sum=S[0].tot+S[1].tot,R=rel();
 const tv=x=>(VM()==="pct"?ps(x.tot,sum):`${fmt(Math.round(x.tot))}${unit()}`)+(R&&x.it.full?` <small>(${OFW(pct(x.tot,x.it.full))})</small>`:"");
 cm.innerHTML=`<div class="vs"><div class="t0"><b>${tv(S[0])}</b><div class="who">${SN(0)} ${nm(S[0])}</div></div>
  <div class="tw"><div class="track">${sum?S.map(x=>`<div style="flex:${x.tot||0.0001};background:${css(x.t?"--redline":"--blueline")}" title="${SN(x.t)} ${(x.tot/sum*100).toFixed(1)}%"></div>`).join(""):""}</div>${sum?RAT(S[0].tot,S[1].tot):""}</div>
  <div class="t1"><b>${tv(S[1])}</b><div class="who">${SN(1)} ${nm(S[1])}</div></div></div><div class="cgrid">`+
  S.map(x=>`<div class="cside t${x.t}"><h2>${SN(x.t)} · ${met[1]} · ${by(dl[d])}${sum?` <span style="color:var(--text-secondary);font-weight:400">${(x.tot/sum*100).toFixed(0)}%</span>`:""}</h2><div class="donut"></div><div class="legend"></div><h3 class="c2t"></h3><div class="donut d2"></div><div class="legend l2"></div></div>`).join("")+"</div>";
 const g=cm.querySelector(".cgrid"),one=g.clientWidth<720;if(one){g.style.gridTemplateColumns="minmax(0,1fr)";g.style.overflow="auto"}const gw=one?g.clientWidth:g.clientWidth/2-14,gh=one?g.clientHeight/1.4:g.clientHeight,s=MOB()?cl(Math.min(g.clientWidth-2*50-8,innerHeight*0.5),140,230):cl(Math.min(gh-140,gw/1.9),130,320),sd=MOB()?50:cl(s*0.45,80,150),s2=MOB()?s:cl(s*0.8,130,260),sd2=MOB()?50:cl(s2*0.5,80,140);
 S.forEach((x,j)=>{const side=g.children[j];
  if(!x.ids.length){side.querySelector(".donut").innerHTML='<div class="empty">'+tr("이쪽은 고른 영웅이 없음 — 위 비교 줄의 초상화나 영웅 줄 끝의 ＋","Nothing on this side — a portrait in the compare rows or ＋ at a hero row's end")+'</div>';return}
  const t=x.t;if(cur.ca[t]!==null&&!x.it.some(y=>y.k===cur.ca[t]))cur.ca[t]=null;const a=cur.ca[t],d2=cur.cd2,f=a===null?null:[d,a];
  donut(side.querySelector(".donut"),side.querySelector(".legend"),x.it,d,a,k=>{cur.ca[t]=cur.ca[t]===k?null:k;drawCmp();const h=document.querySelector(".cside.t"+t+" .c2t");if(cur.ca[t]===null||!h)return;if(MOB())h.scrollIntoView({block:"nearest",behavior:"smooth"});else{const s=h.closest(".cside");s.scrollBy({top:h.getBoundingClientRect().top-s.getBoundingClientRect().top-4,behavior:"smooth"})}},x.ids.length===1?hn(D.heroes[x.ids[0]]):tr(x.ids.length+"명 합계",x.ids.length+" heroes total"),s,sd);
  const lab=a===null?tr("전체","All"):name(d,a);side.querySelector(".c2t").innerHTML=lab+" → "+by(dl[d2])+(a===null?` <small>${tr("(위 조각을 누르면 그것만)","(click a slice above for just that)")}</small>`:"");
  donut(side.querySelector(".d2"),side.querySelector(".l2"),ann(cgroup(t,d2,false,f),cgroup(t,d2,true,f)),d2,null,()=>{},lab,s2,sd2)});
}
// start (again) with the data in D: the page carries it, the viewer loads it from a .hsd file
document.getElementById("langb").onclick=()=>{LANG=LANG==="en"?"ko":"en";try{localStorage.setItem("donut.lang",LANG)}catch(e){}applyLang();if(D){board();if(cur.tab!=="death")show();else if(cur.h!==null&&cur.dj!==null)draw()}};
applyLang();
// self-healing's target: the game's heal record names only the healer, so a heal that comes from hitting (life steal,
// "heals for x% of damage dealt") is split over whoever that skill hit — same skill in the same 15 s slot, by damage
// (hero + siege + mercenary rows); no hit in that slot → the skill's whole-game split; skill never dealt damage → "self"
function splitSelf(){D.heroes.forEach(h=>{const m=h.m&&h.m.self;if(!m||!m.rows||!m.rows.length)return;
 const dm=[];["hero","siege","merc"].forEach(k=>{if(h.m[k])h.m[k].rows.forEach(r=>{if(r[2]>0)dm.push(r)})});
 const bySk={},bySl={};dm.forEach(r=>{(bySk[r[0]]=bySk[r[0]]||[]).push(r);const k=r[0]+"/"+r[3];(bySl[k]=bySl[k]||[]).push(r)});
 const out=[];let moved=0;
 m.rows.forEach(r=>{const g=bySl[r[0]+"/"+r[3]]||bySk[r[0]];if(!g){out.push(r);return}
  const tot=g.reduce((s,d)=>s+d[2],0),sh={};g.forEach(d=>{sh[d[1]]=(sh[d[1]]||0)+d[2]/tot});moved+=r[2];
  Object.entries(sh).forEach(([w,f])=>{const n=r.slice();n[1]=+w;n[2]=r[2]*f;if(n.length>4&&n[4]!=null)n[4]=r[4]*f;out.push(n)})});
 if(moved>0){m.split=out;m.moved=moved}})}
function start(){colorsFor();splitSelf();ccSplit();D._cnt=D.heroes.some(h=>Object.values(h.m).some(m=>m.rows.some(r=>r.length>4&&r[4]!=null)));cur=Object.assign(cur,{h:null,dj:null,a:null,b:null,ca:[null,null],tab:"stat",more:[]});restore();
 if(D.quick&&!CMP()){cur.sel=new Set(D.heroes.map((_,i)=>i));cur.view="cmp";cur.cdim=2}undoReset();board();show()}
addEventListener("resize",()=>{if(!D)return;if(!document.getElementById("stairbox").hidden)stair();timeline();if(cur.tab!=="death")show();else if(cur.h!==null&&cur.dj!==null)draw()});
if(D)start();
</script>
__LOADER__
</body></html>"""


def quick_meta(replay):
    """meta for a quick build (the replay file alone); in pack mode a patch without its own pack borrows the nearest
    one (names, icons, talents: a new hero or talent may show its raw id). -> (meta, build used, note)"""
    import stats
    players, tier_loop, total, build = stats.heroes(replay)
    use, note = int(build), ("", "")
    if GD.mode() == "pack" and not GD.has(use) and not GD.fetch(use, timeout=5):
        have = GD.builds()
        if not have:
            raise GD.MissingPack(use)
        use = max([b for b in have if b <= use] or have)
        note = (f" · 패치 {build} 자료가 없어 {use} 자료로 이름·아이콘을 붙임(새 영웅·특성은 비어 보일 수 있음)",
                f" · no data for patch {build}: names and icons from {use} (new heroes / talents may show blank)")
    return ({"players": {p: {"team": t, "hero": u} for p, (t, u) in players.items()}, "total_loops": total,
             "build": use, "replay": str(replay)}, use, note)


def cov_all_json():
    """every hero's coverage rows with names (coverage.json), for the viewer's "other hero" list: {unit: [ko, en,
    portrait, [[kind, ko, en, icon, group or level, status, why]]]}"""
    try:
        cv = json.loads((pathlib.Path(__file__).parent / "coverage.json").read_text(encoding="utf-8"))
        info, names = cv["info"], cv["names"]
    except (OSError, ValueError, KeyError):
        return "null"
    out = {u: info[u] + [[k, *names.get(b, [b, b]), ("abilitytalents/" + ic) if ic else None, w, st, why]
                         for k, b, x, ic, w, st, why in rows]
           for u, rows in cv["heroes"].items() if u in info}
    return json.dumps({u: v[:3] + [v[3:]] for u, v in out.items()}, ensure_ascii=False, separators=(",", ":"))


def check(sync, meta_path, detail=None):
    """(same, text): does the playback match the game the replay recorded? Hero damage per player, ours vs the
    replay file's own end score. A replay can play back a different game than was played (even untouched).
    detail (a dict): filled with what the viewer's reliability page shows - {"h": {player: [hero damage ours, score,
    damage taken ours, score]}, "k": {player: [keyframes within 10%, keyframes, summed gap]}, "kn": keyframes}"""
    import stats_check
    meta = meta_path if isinstance(meta_path, dict) else json.loads(pathlib.Path(meta_path).read_text(encoding="utf-8"))
    try:
        allrec = stats_check.recorded(meta["replay"])
        rec = allrec.get("HeroDamage") or []
    except Exception:
        return None, "실제 점수를 읽지 못함", "Could not read the recorded score"
    team = {int(p): v["team"] for p, v in meta["players"].items()}
    ours = collections.Counter()
    recs, _ = _with_dth(EH.records(sync), sync, int(str(meta["build"]).rsplit(".", 1)[-1]))
    _dt = allrec.get("DamageTaken") or []
    hu = EH.hero_units(recs, team, {p: _dt[p - 1] for p in team if p - 1 < len(_dt) and _dt[p - 1]}, _not_heroes())
    hd = hu | _rag_core(recs, hu, {int(p): v.get("hero") for p, v in meta["players"].items()}, team)
    for r in recs:
        s, t = r["src"][1], r["tgt"][1]
        if r["kind"] == 0 and s in team and t in team and team[s] != team[t] and r["tgt"] in hd:
            ours[s] += _dealt(r["amt"])
    ratios = [ours[p] / rec[p - 1] for p in sorted(team) if p - 1 < len(rec) and rec[p - 1]]
    if not ratios:
        return None, "실제 점수가 없음", "No recorded score"
    good = sum(abs(x - 1) <= 0.1 for x in ratios)
    same = good >= len(ratios) * 0.7
    # reliability of this result: how close hero damage and damage taken of every hero come to the replay's own
    # scores, 100% = all equal (each value scores 1 - its relative error, at least 0; the mean of them)
    taken = collections.Counter()
    for r in recs:
        if r["kind"] == 0 and r["tgt"] in hu:
            taken[r["tgt"][1]] += _dmg(r["amt"])
    vals = ratios + [taken[p] / _dt[p - 1] for p in sorted(team) if p - 1 < len(_dt) and _dt[p - 1]]
    rel = round(100 * sum(max(0.0, 1 - abs(x - 1)) for x in vals) / len(vals))
    # 10 s check: at every keyframe the game's own hero damage score vs the hero damage records up to it
    kcheck, kcheck_en, errs, ok = "", "", [], 0
    try:
        _sf = pathlib.Path(sync)
        ksc = KS.load(_sf if _sf.is_dir() else _sf.parent)
    except Exception:
        ksc = {}
    if ksc:
        hits = sorted((r["loop"], r["src"][1], _dealt(r["amt"])) for r in recs
                      if r["kind"] == 0 and r["src"][1] in team and r["tgt"][1] in team
                      and team[r["src"][1]] != team[r["tgt"][1]] and r["tgt"] in hu)
        cum, j, errs, ok, perk = collections.Counter(), 0, [], 0, {}
        for L in sorted(ksc):
            while j < len(hits) and hits[j][0] <= L:
                cum[hits[j][1]] += hits[j][2]
                j += 1
            for q in team:
                s = ksc[L].get(q, {}).get("hero", 0)
                if s >= 500:
                    e = abs(cum[q] - s) / s
                    errs.append(e)
                    ok += e <= 0.1
                    k_ = perk.setdefault(q, [0, 0, 0.0])
                    k_[0] += e <= 0.1
                    k_[1] += 1
                    k_[2] += e
        if errs:
            kcheck = (f" · 10초 검산: {len(ksc)}구간 × 영웅 {len(team)}명 중 {round(100 * ok / len(errs))}%가 게임 점수와 10% 안"
                      f"(평균 차이 {100 * sum(errs) / len(errs):.1f}%)")
            kcheck_en = (f" · 10 s check: {round(100 * ok / len(errs))}% of {len(ksc)} keyframes × {len(team)} heroes within 10% of the "
                         f"game's score (mean gap {100 * sum(errs) / len(errs):.1f}%)")
    if detail is not None:
        detail["h"] = {p: [round(ours[p]), rec[p - 1] if p - 1 < len(rec) else 0, round(taken[p]),
                           _dt[p - 1] if p - 1 < len(_dt) else 0] for p in sorted(team)}
        if ksc:
            detail["kn"] = len(ksc)
            detail["k"] = {q: [a, b, round(c, 4)] for q, (a, b, c) in (perk if errs else {}).items()}
    # why it differs (2026-12-09): the game's own score in the last keyframes tells the playback from our sums.
    #   game score far from the replay's AND our records match the game all along -> the playback itself went another
    #   way (found on 2026-11-27 Infernal Shrines: the untouched replay played the same 40% too high, so nothing of the
    #   copy did it); game score = the replay's but our sums are off -> the stats missed or misread records
    why, why_en = "통계 사본이 실제 경기와 다르게 재생됐습니다(원인 확인 전)", "The stats copy played a different game (cause not confirmed)"
    if not same and ksc and errs:
        live = [L for L in sorted(ksc) if any(ksc[L].get(q, {}).get("hero", 0) for q in team)]
        if live:
            kl = live[-1]
            gr = sorted(ksc[kl][q]["hero"] / rec[q - 1] for q in team if q in ksc[kl] and q - 1 < len(rec) and rec[q - 1] >= 2000)
            g_off = gr and sum(abs(x - 1) > 0.1 for x in gr) >= len(gr) * 0.5
            k_ok = ok / len(errs) >= 0.8
            if g_off and k_ok:
                # the copy or the game itself? only playing the untouched replay tells (리플 변환 규칙.md 4): not said here
                why = ("재생된 경기 자체가 실제 경기와 갈라졌습니다 — 게임이 센 점수부터 리플레이 기록과 다르고, 통계는 재생된 경기와 맞습니다(10초 검산). "
                       "통계 사본 탓인지 원본 리플레이도 그런지는 원본 재생으로 확인해야 합니다")
                why_en = ("The game played back went another way: the game's own score already differs from the replay's record and "
                          "the stats match the game played (10 s check). Whether the stats copy or the replay itself does it needs a "
                          "playback of the untouched replay")
            elif not g_off:
                why = "게임은 실제 경기대로 재생했지만 통계가 기록을 덜 모았거나 잘못 읽었습니다(통계 쪽 문제)"
                why_en = "The game played the real game but the stats missed or misread records (a stats-side problem)"
    bug = "" if same else "버그 또는 자료 수집용(신고 바람) · "     # rare now: the viewer shows a report box, the program's list shows this
    text = bug + f"오차율 {100 - rel}% · " + (f"실제 경기와 같음 — 영웅 {len(ratios)}명 중 {good}명의 영웅 피해가 리플레이 기록 점수와 10% 안" if same else
            f"실제 경기와 다르게 재생됨 — 영웅 피해가 기록 점수와 맞는 영웅이 {len(ratios)}명 중 {good}명뿐. "
            f"{why}. 아래 값은 재생된 경기 기준") + kcheck
    en = ("" if same else "Bug or data collection (please report) · ") + f"Error rate {100 - rel}% · " + (f"Same as the real game — hero damage of {good} of {len(ratios)} heroes within 10% of the replay's recorded score" if same else
          f"Played back differently from the real game — hero damage matches the recorded score for only {good} of {len(ratios)} heroes. "
          f"{why_en}. Values below are of the game played back") + kcheck_en
    return same, text, en


def main(sync, meta_path, out=None):
    data = build(sync, meta_path)
    same, text, _ = check(sync, meta_path)
    import icons as IC                 # this page carries its pictures (the .hsd viewer loads them instead)
    data["icons"] = {k: v for k in data["icons"] if (v := IC.data_uri(k))}
    mark = "✔" if same else "⚠" if same is False else "?"
    out = pathlib.Path(out) if out else OUT_DIR / f"{data['replay']} 도넛.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    title = html.escape(data["replay"] + " — 영웅별 피해·치유")
    out.write_text(PAGE.replace("__TITLE__", title).replace("__CHECK__", f'<div class="check {"ok" if same is True else "bad" if same is False else "unk"}"><b>{mark}</b>{html.escape(text)}</div>')
                   .replace("__DATA__", json.dumps(data, ensure_ascii=False)).replace("__LOADER__", "")
                   .replace("__COVALL__", cov_all_json()),
                   encoding="utf-8")
    print(out)
    return out


if __name__ == "__main__":
    main(*sys.argv[1:4])
