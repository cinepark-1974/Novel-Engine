"""quality_checks.py — BLUE JEANS NOVEL ENGINE 원고 진단 모듈 (v3.20.0 신설)

main.py는 불러오는 순간 Streamlit 화면을 그리기 시작해서, 그 안의 검사
함수는 따로 시험할 수 없었다. v3.20.0부터 원고 검사 로직을 이 파일로
옮겼다. Streamlit에 의존하지 않는 순수 함수만 둔다. 실제 작품 JSON으로
단독 회귀 테스트를 돌릴 수 있다.

★ 모든 함수는 진단만 한다. 본문은 한 글자도 고치지 않는다 (작업 규칙 7). ★

v3.20.0 변경
  · 정규식 오탐 3종 수정 — 비유('반듯' 제외·한 문장 한정), 현재형(대사 제외·
    '~것이다.' 추측 종결 제외), 창밖('내려다보'는 같은 문장에 창이 있을 때만).
  · 임계치 분량 비례 — 7,000자를 넘는 Unit만 비례 상향. 짧은 Unit은 그대로.
  · find_issue_locations() — 경고가 가리키는 문장 위치.
  · M22 SCENE-FIRST 진단 — 대사 비중 / 해석 문장 비중 (잠정 기준, low).
  · M23 DEVICE LEDGER — 여러 Unit에 반복된 동작·비유 추적.
  · Closing Signature 검사 — 정확한 문구가 없으면 유사 문장으로 위치 판정
    (설계 지시가 '문장 복제 금지·결을 옮겨라'라서 정확 일치만 보면 오탐).
    새 작품 설계의 'Closing Image' 표기도 지원.
  · 앞 Unit 겹침 경고에서 흔한 어구('보이지 않았다' 류) 제외.
  · 회차 제목 점검 — 부제 누락 / 설계안 중복 제목.
"""
import math
import re

from prompt import extract_unit_blueprint, extract_blueprint_chapter_title

# v3.0 M1: BJND Scene Enforcer 임계치 (사전 차단 + 자동 재생성 트리거)
BJND_THRESHOLDS = {
    "있었다": 10,        # v2.5는 15 → v3.0은 10 (강화)
    "것이었다": 2,       # v2.5는 3 → v3.0은 2 (강화)
    "대사태그": 12,      # 말했다+물었다+대답했다 합계
    "마치처럼": 1,       # "마치~처럼"/"~듯했다"/"~같았다" 합계
    "현재형": 3,         # 현재형 종결 (치명적)
    "계량수치": 2,       # v3.12 M15 — 숫자+계량단위 / 소수점 (서술문)
    # v3.15 신규 진단 지표
    "신체반응": 6,       # 손끝·심장·등골·목덜미 등 신체 반응 어휘 (M11 보강)
    "기억오류": 1,       # "~하지는 않았다" 류 감정 라벨링·기억 오류 장치 (M18)
    "회상마커": 3,       # Chapter 1 회상 진입 마커 (M12 / Stage B 회상 금지)
    # v3.17 신규 진단 지표 — M21 AI-TELL SCANNER + M1 연속종결 보강
    # 작가 코퍼스(시크릿퀸·감각구역) 실측으로 임계치를 산출했다.
    "대명사과밀": 2,     # 한 서술 문단당 '그녀/그가/그의…' 3회+ 시 경고 (M21)
    #                     실측: 두 작품 모두 문단당 2회+가 0.8%, 3회는 시크릿퀸 전체 1건.
    "파편과밀": 0,       # 한 서술 문단이 '절반 이상 6자 이하 파편'이면 1건으로 카운트 (M21)
    #                     실측: 정상 파편율 5%대. 문단 절반이 파편이면 AI 리듬 공식.
    "연속종결": 8,       # '~았/었/였다' 종결이 한 문단에서 8회 초과 연속(=9연속+) 시 경고 (M1 보강)
    #                     실측: 두 작품 모두 최대 연속이 정확히 8. 작가는 8까지 의도적으로 쓴다.
    #                     실측 상한(8)을 정상으로 보고 그 초과(9+)만 잡아 오탐 0 달성.
    #                     (초기값 5는 작가 원고 4/24 오탐 → 실측 반영해 8로 상향)
}

AUTO_REGEN_MAX_RETRIES = 2  # v3.15 — 1회로는 임계치 초과가 통과되는 사례가 있어 2회로 상향

# v3.15 신규 진단 정규식
# ① 신체 반응 어휘 — 같은 부위로만 감정을 번역하는 클리셰 반복 감지.
#    실측: 《사랑한다고 했잖아》 UNIT 01·02에서 "손끝" 10회, 심장 비유 중복.
BODY_REACTION_RE = re.compile(
    r"(손끝|손가락 끝|심장|가슴이 (?:쿵|철렁)|늑골|갈비뼈|등골|등이 (?:서늘|차가)|"
    r"목덜미|뒷목|숨이 (?:막|멎)|어깨가 (?:굳|움츠))"
)
# ② 감정 라벨링 / 기억 오류 장치 — 서술자가 독자에게 정답을 짚어주는 구문.
#    강력한 장치지만 반복되면 기법이 노출된다. Unit당 1회까지.
NARRATOR_LABEL_RE = re.compile(
    r"(?:이라고|라고|으로)?\s*(?:이름 붙이지|명명하지|따져보지|묻지|생각하지|"
    r"헤아리지|의심하지|확인하지)\s*(?:는)?\s*않았다"
)
# ③ Chapter 1 회상 진입 마커 — Stage B는 회상 절대 금지, Chapter 1 전체도 30% 제한.
FLASHBACK_MARKER_RE = re.compile(
    r"(지난(?:달|주|해|번)에도|그때도|어릴 때|어린 시절|처음 만났을 때|"
    r"몇 년 전|넉 달 전|반년 전|작년|재작년|그 무렵|예전에|한때)"
)

# ④ v3.17 M21 AI-TELL — 3인칭 대명사 (영어 he/she 직역 번역투).
#    실측 배경: 작가 서술은 대명사 대신 인명·직함을 쓴다.
#    시크릿퀸 문단당 평균 0.12회, 감각구역 0.08회. 2회+ 문단은 둘 다 0.8%.
#    AI 초안은 한 문단에 "그녀의 손목을… 그의 손아귀는… 그가 당겼다"처럼 몰린다.
#    ※ 대사 안('~'/"~")은 제외하고 서술만 센다. 대사에서는 대명사가 자연스럽다.
PRONOUN_3RD_RE = re.compile(r"(그녀|그가|그의|그를|그는|그에게)")

# ⑤ v3.17 M21 AI-TELL — 서술 종결 '~았/었/였다' 판별 (연속종결 측정용).
#    문장 끝(구두점·따옴표 앞)의 단순과거 종결만 잡는다.
PAST_ENDING_RE = re.compile(r"(?:았|었|였)다$")

# 대사 문단 판별 — 큰따옴표/작은따옴표/대시로 시작하면 대사 주도 문단.
_DIALOGUE_LEAD_RE = re.compile(r'^\s*[\u201c\u201d"\u2018\u2019\'\-\u2014]')
# 문장 안의 따옴표 인용 구간 — 대명사 카운트에서 제외하기 위해 제거용.
_QUOTE_SPAN_RE = re.compile(r'[\u201c"][^\u201d"]*[\u201d"]|[\u2018\'][^\u2019\']*[\u2019\']')

# v3.12 M15 / v3.13 M15-B — 계량 수치 감지 정규식
# 본문 검사(analyze_unit_quality)와 자료 스캔(scan_metric_expressions)의
# 기준이 다르다. 자료의 %는 장르 배합 비중 같은 집필 지시이고,
# 순수 소수점은 엔진 버전·단서 강도 표기라서 자료 스캔에서 제외한다.
#
# 단위를 3군으로 나눈다.
#   A군 긴 단위  — 숫자와 단위 사이 공백 허용 (충돌 위험 없음)
#   B군 기호 단위 — 공백 불허 (168cm 형태)
#   C군 1글자 단위 — 공백 불허 + 뒤 조사 화이트리스트
#     ("Unit 10은 … 도균" 에서 '10 도'를 잡는 오탐을 막는다)
_METRIC_A = r"센티미터|센티|밀리미터|밀리|센치|미터|킬로그램|킬로|그램|리터|밀리리터|인치|피트|야드"
_METRIC_B = r"㎝|㎜|cm|mm|㎏|kg|㎖|ml|평"
_METRIC_B_PCT = r"퍼센트|프로|%"
_METRIC_C = r"도|초|박"
_METRIC_C_TAIL = r"(?=$|[^가-힣]|까지|씩|간|가|를|은|는|의|로|만|나|짜리|어긋)"

# 본문용 — % 포함
METRIC_UNIT_RE = (
    rf"\d+(?:\.\d+)?\s*(?:{_METRIC_A})"
    rf"|\d+(?:\.\d+)?(?:{_METRIC_B}|{_METRIC_B_PCT})"
    rf"|\d+(?:\.\d+)?(?:{_METRIC_C}){_METRIC_C_TAIL}"
)
METRIC_DECIMAL_RE = r"\d+\.\d+"

# 자료용 — % 제외, 순수 소수점 제외 (설계 지시·버전 표기 오탐 차단)
METRIC_SCAN_RE = (
    rf"\d+(?:\.\d+)?\s*(?:{_METRIC_A})"
    rf"|\d+(?:\.\d+)?(?:{_METRIC_B})"
    rf"|\d+(?:\.\d+)?(?:{_METRIC_C}){_METRIC_C_TAIL}"
)

# 자료 스캔에서 건너뛸 Creator JSON 키 (메타데이터·식별자)
METRIC_SCAN_SKIP_KEYS = ("version", "engine", "_meta", "_id", "id", "score", "ratio")

# ─────────────────────────────────────────────────────────────
# v3.20.0 — 오탐 수정 정규식
# ─────────────────────────────────────────────────────────────
# 비유: '마치 … 처럼'은 같은 문장(40자) 안에서만. '반듯'의 '듯'은 제외.
SIMILE_MACHI_RE = r"마치[^.!?\n]{0,40}?처럼"
SIMILE_DEUT_RE = r"(?<!반)듯(?:했다|이)"
# 현재형: '것이다.'(추측·단정 종결)는 제외. 대사는 호출부에서 미리 걷어낸다.
PRESENT_ENDING_RE = (
    r"(?:한다|된다|(?<!것)이다|간다|온다|본다|듣는다|만든다|열린다|닫힌다|"
    r"울린다|채운다|넣는다|흐른다)\."
)
WINDOW_STRICT_RE = re.compile(r"창밖|창 밖|유리창")
WINDOW_GLASS_RE = re.compile(r"창|유리")

# v3.20.1 — 문성주 문장체(감각구역 실측) 진단
# 감정 요약·외모 단정 문장. 출간본에서 작가가 '완벽하지 않다'고 본 유형.
# 실측: 감각구역 전체(약 5만6천 자)에서 4건(도입부 외모 단정, '감정들이 소용돌이쳤다',
#       '복잡한 감정이 교차했다', '모두 같은 감정이었다') — 4건 모두 의도한 유형, 오탐 0.
EMOTION_SUMMARY_RE = re.compile(
    r"감정(?:들)?이\s?(?:소용돌이|북받|교차|밀려|휘몰아|요동|뒤섞|폭발)"
    r"|(?:같은|복잡한|묘한|형언할 수 없는) 감정이었다"
    r"|(?:누구라도|누구든|누구나)[^.!?\n]{0,30}반할"
)
# 본문 줄표. 작가 원고는 '[CHAPTER NN] — 제목' 줄에만 쓰고 본문에는 0회.
EM_DASH_RE = re.compile(r"\u2014")
EM_DASH_MAX = 3   # Unit당 3회 초과 시 진단(low)

# 임계치 분량 비례 — 이 분량까지는 기준값 그대로.
THRESHOLD_REF_LENGTH = 7000
SCALABLE_THRESHOLD_KEYS = ("있었다", "것이었다", "대사태그", "신체반응")

# M22 SCENE-FIRST 잠정 기준 (작가 코퍼스 실측 전)
SCENE_FIRST_LIMITS = {"대사최소": 5.0, "해석최대": 4.0}
INTERPRETIVE_END_RE = re.compile(
    r"(알았다|깨달았다|생각했다|믿었다|몰랐다|이해했다|짐작했다|배웠다|"
    r"뜻했다|의미했다|믿고 싶었다)$"
)

# 앞 Unit 겹침 경고에서 제외할 흔한 서술어
GENERIC_PREDICATES = (
    "않았다", "있었다", "없었다", "했다", "났다", "보였다", "들렸다", "알았다",
    "되었다", "였다", "이었다", "아니었다", "같았다", "못했다", "왔다", "갔다",
    "보았다", "봤다", "들었다", "몰랐다", "말했다",
)
def analyze_unit_quality(text: str) -> dict:
    """생성된 Unit 원고의 품질 문제를 자동 감지한다.
    v3.0: BJND 임계치 강화 + 자동 재생성용 violations 구조화 반환.

    Returns:
        {
            "issues": [경고 문자열 리스트 — UI 표시용],
            "stats": {지표명: 값},
            "violations": {지표키: {count, threshold, severity}},  # v3.0 신규
            "should_regenerate": bool,  # v3.0 신규 — 자동 재생성 트리거 여부
        }
    """
    if not text or not text.strip():
        return {"issues": [], "stats": {}, "violations": {}, "should_regenerate": False}

    issues = []
    stats = {}
    violations = {}  # v3.0 신규: 재생성 트리거용

    # v3.20.0 — 임계치 분량 비례. 기준 분량(7,000자)을 넘는 Unit만 비례해서
    # 올린다. 짧은 Unit의 기준은 그대로라 기존 판정보다 느슨해지지 않는다.
    T = scaled_thresholds(len(text))
    _sc = threshold_scale(len(text))

    # ── 종결어미 반복 (v3.0: "있었다" 15→10, "것이었다" 3→2) ──
    cnt_isseotda = len(re.findall(r"있었다", text))
    cnt_geosieotda = len(re.findall(r"것이었다", text))
    stats["있었다"] = cnt_isseotda
    stats["것이었다"] = cnt_geosieotda

    if cnt_isseotda > T["있었다"]:
        issues.append(f"⚠️ '있었다' {cnt_isseotda}회 — {T['있었다']}회 이하로 줄이세요. 구체 동사로 대체.")
        violations["있었다"] = {
            "count": cnt_isseotda,
            "threshold": T["있었다"],
            "severity": "high",
        }
    if cnt_geosieotda > T["것이었다"]:
        issues.append(f"⚠️ '것이었다' 해설체 {cnt_geosieotda}회 — {T['것이었다']}회 이하로.")
        violations["것이었다"] = {
            "count": cnt_geosieotda,
            "threshold": T["것이었다"],
            "severity": "high",
        }

    # ── 대사 태그 반복 ──
    cnt_said = len(re.findall(r"말했다", text))
    cnt_asked = len(re.findall(r"물었다", text))
    cnt_answered = len(re.findall(r"대답했다", text))
    tag_total = cnt_said + cnt_asked + cnt_answered
    stats["대사태그 합계"] = tag_total
    if tag_total > T["대사태그"]:
        issues.append(f"⚠️ 대사 태그(말했다/물었다/대답했다) {tag_total}회 — 행동 태그로 대체하세요.")
        violations["대사태그"] = {
            "count": tag_total,
            "threshold": T["대사태그"],
            "severity": "medium",
        }

    # ── "마치 ~처럼" / "~듯했다" / "~같았다" 반복 (v3.0 신규) ──
    # v3.20.0 — '마치…처럼'은 한 문장 안에서만 잡는다(전에는 줄 끝까지 번졌다).
    #            '반듯했다/반듯이'의 '듯'은 비유가 아니므로 제외한다.
    cnt_macheoreom = len(re.findall(SIMILE_MACHI_RE, text))
    cnt_deuthaetda = len(re.findall(SIMILE_DEUT_RE, text))
    cnt_gatatda = len(re.findall(r"같았다", text))
    simile_total = cnt_macheoreom + cnt_deuthaetda + cnt_gatatda
    stats["비유 패턴"] = simile_total
    # 문단 단위는 정확 측정이 어려우니, Unit 전체에서 Unit당 약 1문단 1회 기준으로 임계
    # 4개 문단당 1개 정도가 리미트 → 대략 Unit 분량 기준 6~8회까지 허용
    _simile_th = _scaled_int(8, _sc)
    if simile_total > _simile_th:
        issues.append(f"⚠️ '마치 ~처럼/듯했다/같았다' 합계 {simile_total}회 — 비유 과잉.")
        violations["마치처럼"] = {
            "count": simile_total,
            "threshold": _simile_th,
            "severity": "medium",
        }

    # ── 장면 반복 ──
    cnt_phone = len(re.findall(r"전화|휴대폰이|진동했다|문자|메시지가", text))
    # v3.20.0 — '내려다보'는 같은 문장에 창이 있을 때만 창밖 묘사로 센다.
    cnt_window = count_window_gazes(text)
    cnt_elevator = len(re.findall(r"엘리베이터|로비를|현관을", text))
    stats["전화/메시지"] = cnt_phone
    stats["창밖 묘사"] = cnt_window
    if cnt_phone > 4:
        issues.append(f"⚠️ 전화/메시지 장면 {cnt_phone}회 — 대면/발견/관찰로 대체하세요.")
        violations["전화"] = {"count": cnt_phone, "threshold": 4, "severity": "medium"}
    if cnt_window > 3:
        issues.append(f"⚠️ '창밖' 묘사 {cnt_window}회 — 다른 방식으로 인물 내면을 쓰세요.")
        violations["창밖"] = {"count": cnt_window, "threshold": 3, "severity": "low"}
    if cnt_elevator > 2:
        issues.append(f"⚠️ 엘리베이터/로비 {cnt_elevator}회 — 이동 묘사를 줄이세요.")
        violations["엘리베이터"] = {"count": cnt_elevator, "threshold": 2, "severity": "low"}

    # ── 시제 체크 (v3.0: 치명적) ──
    # v3.20.0 — 대사 안의 현재형은 자연스러우므로 제외하고 서술만 센다.
    #            '~했을 것이다.' 같은 추측 종결은 과거 서술의 일부라 제외한다.
    present_patterns = re.findall(PRESENT_ENDING_RE, _QUOTE_SPAN_RE.sub("", text))
    cnt_present = len(present_patterns)
    stats["현재형 종결"] = cnt_present
    if cnt_present > T["현재형"]:
        issues.append(f"🚨 현재형 종결어미 {cnt_present}회 감지 — 소설은 과거형(~했다)으로 써야 합니다!")
        violations["현재형"] = {
            "count": cnt_present,
            "threshold": T["현재형"],
            "severity": "critical",
        }

    # ── 계량 수치 (v3.12 M15 Metric Precision Ban) ──
    # ① 숫자 + 계량 단위  ② 소수점 숫자
    # 사회적 단위(년·월·일·시·분·원·억·만·명·개·번·층·살·회·화)는 제외한다.
    metric_unit_hits = re.findall(METRIC_UNIT_RE, text)
    decimal_hits = re.findall(METRIC_DECIMAL_RE, text)
    # 중복 계산 방지 — 소수점이 계량 단위와 함께 잡힌 경우는 한 번만 센다
    metric_total = len(set(metric_unit_hits)) + max(
        0, len(decimal_hits) - sum(1 for h in metric_unit_hits if "." in h)
    )
    stats["계량 수치"] = metric_total
    if metric_total > T["계량수치"]:
        sample = ", ".join(list(dict.fromkeys(metric_unit_hits + decimal_hits))[:4])
        issues.append(
            f"🚨 계량 수치 {metric_total}회 감지 ({sample}) — "
            f"서술문의 계량 단위·소수점은 금지입니다. "
            f"몸의 단위(손끝·한 뼘·한 박자)나 비교로 치환하세요."
        )
        violations["계량수치"] = {
            "count": metric_total,
            "threshold": T["계량수치"],
            "severity": "high",
        }

    # ── 접속부사 과잉 ──
    cnt_conj = len(re.findall(r"(?:그러나|하지만|그리고|또한|그래서|따라서)", text))
    stats["접속부사"] = cnt_conj
    if cnt_conj > 15:
        issues.append(f"⚠️ 접속부사 {cnt_conj}회 — 접속부사 없이 문장을 병치하세요.")
        violations["접속부사"] = {"count": cnt_conj, "threshold": 15, "severity": "low"}

    # ── 같은 행동 반복 ──
    action_patterns = [
        (r"포크를 내려놓", "포크를 내려놓"),
        (r"잔을 내려놓", "잔을 내려놓"),
        (r"눈을 감", "눈을 감"),
        (r"한숨을 쉬", "한숨을 쉬"),
        (r"고개를 끄덕", "고개를 끄덕"),
        (r"고개를 저", "고개를 저"),
    ]
    for pattern, label in action_patterns:
        cnt = len(re.findall(pattern, text))
        if cnt >= 3:
            issues.append(f"⚠️ '{label}' {cnt}회 반복 — 같은 동작을 줄이세요.")

    # ── 분량 ──
    stats["총 글자수"] = len(text)

    # ══════════════════════════════════════════════════════
    # v3.15 신규 진단 지표 3종
    # ══════════════════════════════════════════════════════

    # ① 신체 반응 어휘 반복 (M11 보강)
    #    실측 배경: 《사랑한다고 했잖아》 UNIT 01에서 "손끝" 7회,
    #    UNIT 02에서 3회. "손끝이 차가웠다/굳었다/얼어붙었다"가 한 Unit 안에서 돌았다.
    #    "심장이 늑골을 두드렸다"(01) ↔ "심장이 갈비뼈를 쳤다"(02)처럼
    #    같은 비유를 부위 이름만 바꿔 재사용하는 사고도 여기서 잡는다.
    body_hits = BODY_REACTION_RE.findall(text)
    cnt_body = len(body_hits)
    stats["신체반응 어휘"] = cnt_body
    if cnt_body > T["신체반응"]:
        # 어떤 어휘가 몰렸는지 상위 3개를 함께 보여준다.
        top = sorted(
            {w: body_hits.count(w) for w in set(body_hits)}.items(),
            key=lambda kv: -kv[1],
        )[:3]
        detail = ", ".join(f"{w} {c}회" for w, c in top)
        issues.append(
            f"⚠️ 신체 반응 어휘 {cnt_body}회 ({detail}) — "
            f"{T['신체반응']}회 이하로. 감정을 같은 부위로만 번역하지 마세요."
        )
        violations["신체반응"] = {
            "count": cnt_body,
            "threshold": T["신체반응"],
            "severity": "medium",
        }

    # ② 감정 라벨링 / 기억 오류 장치 (M18)
    #    "위화감이라고 이름 붙이지는 않았다", "그 차이가 어디서 오는지 따져보지 않았다"
    #    — 그루밍 서사에서 강력한 장치지만 반복되면 서술자가 독자에게
    #    정답을 짚어주는 개입이 된다.
    cnt_label = len(NARRATOR_LABEL_RE.findall(text))
    stats["서술자 라벨링"] = cnt_label
    if cnt_label > T["기억오류"]:
        issues.append(
            f"⚠️ 서술자 라벨링 구문 {cnt_label}회 — "
            f"{T['기억오류']}회까지. 반복하면 기법이 노출됩니다. (M18)"
        )
        violations["기억오류"] = {
            "count": cnt_label,
            "threshold": T["기억오류"],
            "severity": "medium",
        }

    # ③ 회상 진입 마커 (M12 / Chapter 1 Stage B 회상 금지)
    #    Chapter 1은 현재 시간대만 다루는데 "지난달에도 그랬다"류 회상 블록이
    #    Stage B에 들어간 사례가 있었다. 카운터가 없어 감지되지 않았다.
    cnt_fb = len(FLASHBACK_MARKER_RE.findall(text))
    stats["회상 마커"] = cnt_fb
    if cnt_fb > T["회상마커"]:
        issues.append(
            f"⚠️ 회상 진입 마커 {cnt_fb}회 — 회상이 Unit 분량의 30%를 넘지 않는지 "
            f"확인하세요. Chapter 1이면 회상 자체를 재검토하세요. (M12)"
        )
        violations["회상마커"] = {
            "count": cnt_fb,
            "threshold": T["회상마커"],
            "severity": "low",
        }

    # ④ 잔여 마커 검출 (v3.15) — 본문 중간 '끝.' / 마크다운 잔재
    #    Stage A·B가 '끝.'을 출력해 병합본 한가운데에 박힌 사고,
    #    첫 줄이 **"대사"** 형태로 나간 사고를 표면화한다.
    stray_end = len(re.findall(r"(?<!\A)^\s*끝\.\s*$", text.strip(), re.M))
    # 마지막 줄의 '끝.'은 정상(Unit 12/13)이므로 제외
    if text.strip().endswith("끝.") and stray_end > 0:
        stray_end -= 1
    # v3.20.1 — '***' 한 줄은 작가 원고의 장면 전환 표시(감각구역)이므로 세지 않는다.
    #            굵게 표시(**…**)·헤딩(#)·'---' 줄만 마크다운 잔재로 본다.
    cnt_md = len(re.findall(r"\*\*[^*\n]+?\*\*|^#{1,6}\s|^---\s*$", text, re.M))
    stats["잔여 마커"] = stray_end + cnt_md
    if stray_end > 0 or cnt_md > 0:
        parts = []
        if stray_end:
            parts.append(f"본문 중간 '끝.' {stray_end}개")
        if cnt_md:
            parts.append(f"마크다운 기호 {cnt_md}개")
        issues.append(
            "⚠️ 잔여 마커 검출 — " + " / ".join(parts) +
            ". [본문 정리] 버튼으로 제거할 수 있습니다."
        )
        violations["잔여마커"] = {
            "count": stray_end + cnt_md,
            "threshold": 0,
            "severity": "low",
        }

    # ══════════════════════════════════════════════════════
    # v3.17 M21 AI-TELL SCANNER — "AI가 썼네" 신호 진단 (진단 전용)
    # ══════════════════════════════════════════════════════
    # 작가 코퍼스(시크릿퀸·감각구역) 실측 기반. 세 지표 모두 severity="medium"
    # 이하로 두어 자동 재생성은 트리거하지 않는다. 판단은 작가에게 맡긴다. (작업 규칙 7)
    #
    # 문단 단위로 본다. 서술 문단만 세고, 대사 주도 문단은 건너뛴다.
    _paras = [p for p in text.split("\n") if p.strip()]
    _narr_paras = [p for p in _paras if not _DIALOGUE_LEAD_RE.match(p)]

    # ① 대명사 과밀 (M21) — 서술 문단당 3회+ (임계 2 초과)
    pron_over_paras = []   # (문단 앞부분, 대명사 수)
    pron_grand_total = 0
    for p in _narr_paras:
        body = _QUOTE_SPAN_RE.sub("", p)   # 문단 안 인용 대사 제거
        c = len(PRONOUN_3RD_RE.findall(body))
        pron_grand_total += c
        if c > T["대명사과밀"]:
            pron_over_paras.append((p.strip()[:22], c))
    stats["3인칭 대명사(서술)"] = pron_grand_total
    if pron_over_paras:
        worst = max(pron_over_paras, key=lambda x: x[1])
        issues.append(
            f"⚠️ 3인칭 대명사 과밀 — {len(pron_over_paras)}개 문단에서 "
            f"'그녀/그가/그의'가 문단당 3회 이상 (최다 {worst[1]}회: \"{worst[0]}…\"). "
            f"작가 문체는 대명사 대신 인명·직함을 씁니다. 이 몰림이 가장 강한 AI 신호입니다."
        )
        violations["대명사과밀"] = {
            "count": len(pron_over_paras),
            "threshold": 0,
            "severity": "medium",
        }

    # ② 파편 문장 과밀 (M21) — 한 문단의 절반 이상이 6자 이하 파편
    frag_over_paras = []
    for p in _narr_paras:
        body = _QUOTE_SPAN_RE.sub("", p).strip()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
        if len(sents) < 4:          # 문장 3개 이하 짧은 문단은 판단 보류(오탐 방지)
            continue
        frag = sum(1 for s in sents if len(s.replace(" ", "")) <= 6)
        if frag >= len(sents) / 2:  # 절반 이상이 파편
            frag_over_paras.append((p.strip()[:22], frag, len(sents)))
    stats["파편 과밀 문단"] = len(frag_over_paras)
    if frag_over_paras:
        w = frag_over_paras[0]
        issues.append(
            f"⚠️ 파편 문장 과밀 — {len(frag_over_paras)}개 문단이 절반 이상 짧은 파편 "
            f"(예: \"{w[0]}…\" {w[2]}문장 중 {w[1]}개 파편). "
            f"파편 리듬 자체는 좋지만, 문단 전체가 파편 공식이면 기계적으로 읽힙니다."
        )
        violations["파편과밀"] = {
            "count": len(frag_over_paras),
            "threshold": T["파편과밀"],
            "severity": "low",
        }

    # ③ 연속 종결 '~았/었/였다' (M1 보강) — 한 문단에서 6연속+
    seq_over_paras = []
    for p in _narr_paras:
        body = _QUOTE_SPAN_RE.sub("", p).strip()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
        cur = maxrun = 0
        for s in sents:
            tail = s.rstrip('.!?"\u201d\'\u2019 ')
            if PAST_ENDING_RE.search(tail):
                cur += 1
                maxrun = max(maxrun, cur)
            else:
                cur = 0
        if maxrun > T["연속종결"]:
            seq_over_paras.append((p.strip()[:22], maxrun))
    stats["최대 연속 '~었다'"] = max((m for _, m in seq_over_paras), default=0)
    if seq_over_paras:
        worst = max(seq_over_paras, key=lambda x: x[1])
        issues.append(
            f"⚠️ '~았/었/였다' 종결 {worst[1]}연속 — "
            f"(\"{worst[0]}…\") 종결어미가 단조롭게 반복됩니다. "
            f"중간에 명사 종결·현재 감각·짧은 대사로 리듬을 끊으세요. (M1 보강)"
        )
        violations["연속종결"] = {
            "count": worst[1],
            "threshold": T["연속종결"],
            "severity": "medium",
        }

    # ══════════════════════════════════════════════════════
    # v3.20.0 M22 SCENE-FIRST — 대사 비중 / 해석 문장 비중 (진단 전용, low)
    # ══════════════════════════════════════════════════════
    # 분량을 채우려고 내면 해석 문단을 덧붙이면 대사가 사라지고
    # '…임을 알았다/깨달았다' 같은 해석 종결이 늘어난다.
    # ※ v3.20.1 감각구역 실측(이 함수 기준): 챕터별 대사 비중 25~51%, 해석 문장 0~2%.
    #   하한 5%는 '대사가 거의 사라진 Unit'만 잡는 바닥선이라 그대로 둔다.
    # ※ 잠정 기준 — 작가 코퍼스(시크릿퀸·감각구역) 실측 전까지는
    #   《폭설 산장의 네 여자》 UNIT 01~03(대사 11~15%, 해석 0.7~3.8%)을 참고했다.
    _dlg_ratio, _interp_ratio = dialogue_and_interpretation_ratio(text)
    stats["대사 비중(%)"] = _dlg_ratio
    stats["해석 문장(%)"] = _interp_ratio
    if len(text) >= 3000 and _dlg_ratio < SCENE_FIRST_LIMITS["대사최소"]:
        issues.append(
            f"⚠️ 대사 비중 {_dlg_ratio}% — 장면이 서술과 내면으로만 흐르고 있습니다. "
            f"인물끼리 부딪히는 장면이 빠지지 않았는지 확인하세요. (M22, 잠정 기준 "
            f"{SCENE_FIRST_LIMITS['대사최소']}%)"
        )
        violations["대사비중"] = {
            "count": _dlg_ratio, "threshold": SCENE_FIRST_LIMITS["대사최소"], "severity": "low",
        }
    if _interp_ratio > SCENE_FIRST_LIMITS["해석최대"]:
        issues.append(
            f"⚠️ 해석 문장 {_interp_ratio}% — '~임을 알았다/깨달았다'처럼 의미를 설명하는 "
            f"종결이 많습니다. 독자가 장면에서 스스로 알게 하세요. (M22·M18, 잠정 기준 "
            f"{SCENE_FIRST_LIMITS['해석최대']}%)"
        )
        violations["해석과잉"] = {
            "count": _interp_ratio, "threshold": SCENE_FIRST_LIMITS["해석최대"], "severity": "low",
        }

    # ══════════════════════════════════════════════════════
    # v3.20.1 문성주 문장체 — 감정 요약 / 본문 줄표 (진단 전용, low)
    # ══════════════════════════════════════════════════════
    cnt_emo = len(EMOTION_SUMMARY_RE.findall(text))
    stats["감정 요약 문장"] = cnt_emo
    if cnt_emo > 0:
        issues.append(
            f"⚠️ 감정 요약·외모 단정 문장 {cnt_emo}회 — '감정들이 소용돌이쳤다', "
            f"'누구라도 반할 수밖에' 같은 문장은 행동·대사로 바꾸는 편이 작가 문체에 맞습니다."
        )
        violations["감정요약"] = {"count": cnt_emo, "threshold": 0, "severity": "low"}
    _body_lines = [l for l in text.split("\n") if not l.strip().startswith("[CHAPTER")]
    cnt_dash = len(EM_DASH_RE.findall("\n".join(_body_lines)))
    stats["본문 줄표(—)"] = cnt_dash
    if cnt_dash > EM_DASH_MAX:
        issues.append(
            f"⚠️ 본문 줄표(—) {cnt_dash}회 — 작가 원고는 챕터 제목 줄에만 줄표를 씁니다. "
            f"쉼표나 문장 나누기로 바꾸세요."
        )
        violations["줄표"] = {"count": cnt_dash, "threshold": EM_DASH_MAX, "severity": "low"}

    # v3.0 신규: 자동 재생성 트리거 판정
    # severity가 "critical" 또는 "high"인 violation이 있으면 재생성 대상
    # ★ M21 지표는 medium/low라 재생성을 트리거하지 않는다 — 진단만 한다. ★
    should_regenerate = any(
        v.get("severity") in ("critical", "high")
        for v in violations.values()
    )

    return {
        "issues": issues,
        "stats": stats,
        "violations": violations,
        "should_regenerate": should_regenerate,
        # v3.20.0 — 경고가 가리키는 문장 위치. UI '📍 위치 보기'에 쓴다.
        "locations": find_issue_locations(text),
        "threshold_scale": _sc,
    }



# =====================================================================
# v3.20.0 — 보조 함수
# =====================================================================
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def threshold_scale(length: int) -> float:
    """분량 비례 배율. 7,000자 이하는 1.0 — 기존 판정과 동일."""
    try:
        n = int(length)
    except (TypeError, ValueError):
        return 1.0
    return max(1.0, n / THRESHOLD_REF_LENGTH)


def _scaled_int(base: int, scale: float) -> int:
    return int(math.floor(base * scale)) if scale > 1.0 else int(base)


def scaled_thresholds(length: int) -> dict:
    """BJND_THRESHOLDS 사본. 분량 비례 대상만 배율을 곱한다."""
    sc = threshold_scale(length)
    t = dict(BJND_THRESHOLDS)
    for k in SCALABLE_THRESHOLD_KEYS:
        if k in t:
            t[k] = _scaled_int(t[k], sc)
    return t


def _paragraph_sentences(text: str):
    """(문단 번호, 문장) 목록. 문단 번호는 빈 줄 아닌 줄 기준 1부터."""
    out = []
    pno = 0
    for line in (text or "").split("\n"):
        if not line.strip():
            continue
        pno += 1
        for s in _SENT_SPLIT_RE.split(line.strip()):
            if s.strip():
                out.append((pno, s.strip()))
    return out


def count_window_gazes(text: str) -> int:
    """창밖 묘사 횟수. '내려다보'는 같은 문장에 창·유리가 있을 때만 센다."""
    n = 0
    for _, s in _paragraph_sentences(text):
        strict = len(WINDOW_STRICT_RE.findall(s))
        n += strict
        if not strict and "내려다보" in s and WINDOW_GLASS_RE.search(s):
            n += 1
    return n


def dialogue_and_interpretation_ratio(text: str) -> tuple:
    """(대사 비중 %, 해석 문장 비중 %) — M22 SCENE-FIRST 진단용."""
    if not text or not text.strip():
        return 0.0, 0.0
    quoted = sum(len(m) for m in _QUOTE_SPAN_RE.findall(text))
    dlg = round(quoted / max(len(text), 1) * 100, 1)
    body = _QUOTE_SPAN_RE.sub("", text)
    sents = [
        s.strip().rstrip('.!?…"”\'’ ')
        for s in _SENT_SPLIT_RE.split(body.replace("\n", " ")) if s.strip()
    ]
    if not sents:
        return dlg, 0.0
    interp = sum(1 for s in sents if INTERPRETIVE_END_RE.search(s))
    return dlg, round(interp / len(sents) * 100, 1)


# 위치 표시 대상 — (표시 이름, 판정 함수)
def _loc_rules():
    narr = lambda s: _QUOTE_SPAN_RE.sub("", s)
    return [
        ("있었다", lambda s: "있었다" in s),
        ("것이었다", lambda s: "것이었다" in s),
        ("비유", lambda s: bool(re.search(SIMILE_MACHI_RE, s) or re.search(SIMILE_DEUT_RE, s) or "같았다" in s)),
        ("현재형", lambda s: bool(re.search(PRESENT_ENDING_RE, narr(s)))),
        ("창밖", lambda s: bool(WINDOW_STRICT_RE.search(s) or ("내려다보" in s and WINDOW_GLASS_RE.search(s)))),
        ("서술자 라벨링", lambda s: bool(NARRATOR_LABEL_RE.search(s))),
        ("신체반응", lambda s: bool(BODY_REACTION_RE.search(s))),
        ("계량수치", lambda s: bool(re.search(METRIC_UNIT_RE, narr(s)) or re.search(METRIC_DECIMAL_RE, narr(s)))),
        ("해석 문장", lambda s: bool(INTERPRETIVE_END_RE.search(narr(s).rstrip('.!?…"”\'’ ')))),
        ("감정 요약", lambda s: bool(EMOTION_SUMMARY_RE.search(s))),
    ]


def find_issue_locations(text: str, max_per_key: int = 30) -> dict:
    """지표별로 해당 문장이 몇 번째 문단에 있는지 돌려준다.

    Returns: {지표: [(문단 번호, 문장 앞 60자), ...]} — 해당 없는 지표는 빠진다.
    """
    out = {}
    if not text or not text.strip():
        return out
    rules = _loc_rules()
    for pno, s in _paragraph_sentences(text):
        for key, fn in rules:
            try:
                hit = fn(s)
            except re.error:
                hit = False
            if hit:
                lst = out.setdefault(key, [])
                if len(lst) < max_per_key:
                    lst.append((pno, s[:60] + ("…" if len(s) > 60 else "")))
    return out


# =====================================================================
# Closing Signature / Closing Image 위치 검사 (v3.16.5 → v3.20.0)
# =====================================================================
_PARTICLE_TAIL_RE = re.compile(
    r"(으로|에서|에게|까지|부터|처럼|보다|이라|라고|하고|은|는|이|가|을|를|에|의|도|만|와|과|로)$"
)


def _content_stems(s: str) -> set:
    toks = re.findall(r"[가-힣A-Za-z]{2,}", s or "")
    stems = set()
    for t in toks:
        t = _PARTICLE_TAIL_RE.sub("", t)
        if len(t) >= 2:
            stems.add(t[:3])
    return stems


def _extract_closing_spec(bp: str) -> tuple:
    """설계안에서 Closing Signature 또는 Closing Image를 뽑는다.

    Returns: (종류 'signature'|'image'|'', 내용)
    """
    m = re.search(
        r"Closing\s*(Signature|Image)[^:：]*[:：]\s*(.+?)\s*$",
        bp or "", re.M | re.I,
    )
    if not m:
        return "", ""
    kind = "image" if m.group(1).lower() == "image" else "signature"
    spec = m.group(2).strip().strip("*").strip()
    spec = spec.strip("\"'“”‘’ ").strip()
    return kind, spec


def check_closing_signature_position(unit_no: int, text: str, blueprints_text: str) -> list:
    """Closing Signature(또는 Closing Image)가 원고 끝에 있는지 검사한다.

    v3.16.5 — 시그니처 앞 12자를 원고에서 그대로 찾았다.
    v3.20.0 — 집필 프롬프트는 '문장을 그대로 복제하지 말고 결을 옮겨라'라고
      지시한다. 지시를 잘 따른 원고일수록 정확 일치가 없어 '발견되지 않음'
      오탐이 났다(《폭설 산장의 네 여자》 UNIT 01·02). 정확 일치가 없으면
      핵심어가 가장 많이 겹치는 문장을 찾아 그 위치로 판정한다.

    ★ 진단만 한다. 본문은 자르지 않는다 (작업 규칙 7). ★
    """
    bp = extract_unit_blueprint(blueprints_text, unit_no)
    if not bp or not (text or "").strip():
        return []
    kind, sig = _extract_closing_spec(bp)
    if len(sig) < 8:
        return []
    label = "Closing Image" if kind == "image" else "Closing Signature"

    # ① 정확 일치 (앞 12자)
    probe = re.sub(r"\s+", "", sig)[:12]
    flat = re.sub(r"\s+", "", text)
    idx = flat.find(probe) if kind == "signature" else -1
    if idx >= 0:
        ratio = idx / max(len(flat), 1)
    else:
        # ② 유사 문장 — 핵심어 겹침
        target = _content_stems(sig)
        if not target:
            return []
        sents = _paragraph_sentences(text)
        best, best_pos = 0.0, -1
        pos = 0
        total = max(len(text), 1)
        for _, s in sents:
            p = text.find(s, pos)
            if p >= 0:
                pos = p
            ov = len(target & _content_stems(s)) / len(target)
            if ov >= best:          # 같은 점수면 뒤쪽 문장을 택한다
                best, best_pos = ov, pos
        if best < 0.4:
            return [
                f"ℹ️ 설계안의 {label}와 닮은 문장을 원고에서 찾지 못했습니다 — "
                f"\"{sig[:40]}…\". 결을 옮겨 다르게 썼다면 정상입니다. "
                "마지막 장면이 설계 의도와 맞는지만 확인하세요. (M19)"
            ]
        ratio = best_pos / total
    if ratio < 0.85:
        tail = int((1 - ratio) * 100)
        return [
            f"🚨 {label}가 원고 {int(ratio*100)}% 지점에 있습니다 — "
            f"그 뒤로 {tail}%가 더 이어집니다. 설계상 이 Unit은 그 문장에서 "
            "끝나야 합니다. 뒷부분은 다음 Unit의 재료일 수 있으니 검토하세요. (M19)"
        ]
    return []


# =====================================================================
# 앞 Unit 겹침 (v3.15.1 → v3.20.0 순수 함수화 + 흔한 어구 제외)
# =====================================================================
def _get_draft(drafts: dict, n: int) -> str:
    t = drafts.get(f"{n:02d}") or drafts.get(str(n)) or drafts.get(n) or ""
    return t if isinstance(t, str) else ""


def is_generic_phrase(ph: str) -> bool:
    """'보이지 않았다', '소리가 났다'처럼 어느 소설에나 나오는 어구인가."""
    toks = ph.split()
    if not toks:
        return True
    last = toks[-1]
    if toks[0] in ("아무", "그", "이", "저", "한", "두", "그런", "이런"):
        return True
    if last in GENERIC_PREDICATES:
        # '움직이지 않았다' / '소리가 났다' / '꿈쩍도 하지 않았다'
        if len(toks) == 2 or toks[-2].endswith("지"):
            return True
    return False


def cross_unit_repetition(unit_no: int, text: str, drafts: dict, window: int = 3,
                          stop_prefixes: tuple = ()) -> list:
    """직전 Unit들과 겹치는 표현을 찾아낸다. (main.analyze_cross_unit_repetition 본체)"""
    if not text or not text.strip():
        return []
    drafts = drafts or {}
    prev_texts = []
    for n in range(int(unit_no) - 1, max(0, int(unit_no) - 1 - window), -1):
        t = _get_draft(drafts, n)
        if t.strip():
            prev_texts.append((n, t))
    if not prev_texts:
        return []

    warnings = []
    synonym_groups = {
        "갈비뼈/늑골": r"(?:늑골|갈비뼈)",
        "목덜미/뒷목": r"(?:목덜미|뒷목)",
        "손끝": r"(?:손끝|손가락 끝)",
        "등골": r"(?:등골|등이 서늘|등이 차가)",
        "심장": r"심장",
        "명치": r"명치",
    }
    for label, pat in synonym_groups.items():
        cur = len(re.findall(pat, text))
        if cur == 0:
            continue
        for n, pt in prev_texts:
            prev_cnt = len(re.findall(pat, pt))
            if prev_cnt >= 2 and cur >= 2:
                warnings.append(
                    f"🔁 '{label}' — UNIT {n:02d}에서 {prev_cnt}회, "
                    f"이번 Unit에서 {cur}회. 같은 부위로 감정을 반복 번역하고 있습니다."
                )
                break

    stop = ("그리고", "그러나", "그런데", "하지만", "그래서") + tuple(stop_prefixes)
    phrases = set()
    for m in re.finditer(r"[가-힣]{2,}(?:\s[가-힣]{2,}){1,2}", text):
        ph = m.group(0)
        if 6 <= len(ph) <= 14 and not ph.startswith(stop) and not is_generic_phrase(ph):
            phrases.add(ph)

    dup = []
    for n, pt in prev_texts:
        for ph in sorted(phrases, key=len, reverse=True):
            if ph in pt and len(dup) < 6 and not any(ph in d for d, _ in dup):
                dup.append((ph, n))
    if dup:
        shown = ", ".join(f"'{p}'(UNIT {n:02d})" for p, n in dup[:4])
        warnings.append(
            f"🔁 앞 Unit과 겹치는 어구 {len(dup)}건 — {shown}"
            + (" 외" if len(dup) > 4 else "")
            + ". 의도한 모티프가 아니면 표현을 바꿔주세요."
        )
    return warnings


# =====================================================================
# v3.20.0 M23 DEVICE LEDGER — 12 Unit 전체의 반복 장치 추적
# =====================================================================
# 집필 프롬프트는 앞 2개 Unit 원문만 본다. 그래서 세 Unit 이상 떨어져
# 반복되는 동작('고개를 들었다', '숨을 멈췄다')과 비유 출처는 잡히지 않았다.
_GESTURE_RE = re.compile(
    r"[가-힣]{1,6}(?:을|를) [가-힣]{1,6}(?:었|았|였|웠|췄|렸|켰|쳤|혔|졌)다"
)
_SIMILE_SRC_RE = re.compile(r"([가-힣]{2,8})(?:처럼|같은|같이|듯한|듯이)")


def build_device_ledger(drafts: dict, before_unit: int = 14,
                        min_units_gesture: int = 3, min_units_simile: int = 2,
                        max_items: int = 12) -> list:
    """before_unit 이전 Unit들에서 반복된 동작·비유 출처를 모은다.

    Returns: [(장치, 종류 '동작'|'비유', [Unit 번호…]), ...] 많이 쓰인 순.
    """
    drafts = drafts or {}
    occ = {}
    for n in range(1, min(int(before_unit), 14)):
        t = _get_draft(drafts, n)
        if not t.strip():
            continue
        body = _QUOTE_SPAN_RE.sub("", t)
        for m in _GESTURE_RE.finditer(body):
            occ.setdefault(("동작", m.group(0)), set()).add(n)
        for m in _SIMILE_SRC_RE.finditer(body):
            src = m.group(1)
            if src.endswith(("것", "그것", "이것")) or src in ("그런", "이런", "저런"):
                continue
            occ.setdefault(("비유", m.group(0)), set()).add(n)
    rows = []
    for (kind, dev), units in occ.items():
        need = min_units_gesture if kind == "동작" else min_units_simile
        if len(units) >= need:
            rows.append((dev, kind, sorted(units)))
    rows.sort(key=lambda r: (-len(r[2]), r[0]))
    return rows[:max_items]


# =====================================================================
# v3.20.0 — 회차 제목 점검 (부제 누락 / 설계안 중복)
# =====================================================================
_GROUP_KEYS = ["01-02", "03-04", "05-06", "07-08", "09-10", "11-12"]


def blueprints_text_from_state(state: dict) -> str:
    bp = (state or {}).get("unit_blueprints", {}) or {}
    return "\n\n".join(f"[UNIT {k} 설계]\n{bp[k]}" for k in _GROUP_KEYS if bp.get(k))


def check_chapter_title_issues(state: dict) -> dict:
    """Returns {
        "missing": [(unit_key, 설계안 제목)],   # 원고는 있는데 회차 제목에 부제가 없음
        "duplicates": [(제목, [unit 번호…])],   # 설계안에서 같은 제목이 여러 Unit
    }"""
    state = state or {}
    bpt = blueprints_text_from_state(state)
    drafts = state.get("unit_drafts", {}) or {}
    titles = state.get("chapter_titles", {}) or {}
    missing, seen = [], {}
    for n in range(1, 13):
        key = f"{n:02d}"
        bp_title = extract_blueprint_chapter_title(bpt, n) if bpt else ""
        if bp_title:
            seen.setdefault(bp_title, []).append(n)
        if not _get_draft(drafts, n).strip():
            continue
        cur = (titles.get(key) or titles.get(str(n)) or titles.get(n) or "").strip()
        has_sub = bool(re.match(r"^\[CHAPTER[^\]]*\]\s*[—\-–]\s*\S", cur))
        if not has_sub and bp_title:
            missing.append((key, bp_title))
    dups = [(t, us) for t, us in seen.items() if len(us) > 1]
    return {"missing": missing, "duplicates": dups}
