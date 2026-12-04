# ─────────────────────────────────────────────────────────────
# BLUE JEANS NOVEL ENGINE — progress_tracker.py
# v3.18.0 (2026-12-04) 신설 — 진행 현황 · 다음 할 일 계산기
#
# [배경] 저장 JSON을 불러오면 STEP 5의 Unit 선택이 항상 'UNIT 01'로
#   돌아가고, 어느 STEP·어느 Unit까지 끝났는지 화면 어디에도 한 줄로
#   나오지 않았다. 《폭설 산장의 네 여자》 JSON(UNIT 01~03 완료)을 불러온
#   작가가 다음에 무엇을 눌러야 하는지 알 수 없었던 실제 사고.
#
# 이 모듈은 Streamlit에 의존하지 않는 순수 함수만 둔다.
#   · session_state(정수 키)와 JSON 로드(문자열 키) 양쪽을 받기 위해
#     모든 Unit 조회는 _normalize_keys()를 통과한다 (사고 패턴 A).
#   · 본문은 읽기만 하고 절대 수정하지 않는다 (작업 규칙 7).
#
# © 2026 BLUE JEANS PICTURES. All rights reserved.
# ─────────────────────────────────────────────────────────────

UNIT_KEYS = [f"{i:02d}" for i in range(1, 13)]          # 본편 01~12
EPILOGUE_KEY = "13"                                     # 선택형 에필로그
BLUEPRINT_GROUPS = ["01-02", "03-04", "05-06", "07-08", "09-10", "11-12"]
SEGMENTS = ["기", "승", "전", "결"]


def _normalize_keys(d) -> dict:
    """{1: ..} / {"1": ..} / {"01": ..} 를 모두 {"01": ..} 로 통일한다."""
    out = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        ks = str(k).strip()
        if ks.isdigit():
            ks = f"{int(ks):02d}"
        out[ks] = v
    return out


def _filled(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def compute_progress(state: dict) -> dict:
    """작업 상태 dict를 받아 STEP별 완료 여부와 '다음 할 일'을 돌려준다.

    Returns dict:
        steps        : [(번호, 이름, 상태)]  상태 = "done" | "partial" | "todo" | "skip"
        units        : {"01": 글자수, ...}  (01~13)
        units_done   : 본편 완료 Unit 수 (01~12)
        next_unit    : 다음에 쓸 본편 Unit 키 ("04") 또는 "" (본편 완료)
        next_step    : 다음 STEP 번호 (int)
        next_title   : 한 줄 안내 (짧게)
        next_detail  : 무엇을 눌러야 하는지 풀어쓴 안내
        notes        : 참고 경고 목록
    """
    state = state or {}
    drafts = _normalize_keys(state.get("unit_drafts", {}))
    blueprints = state.get("unit_blueprints", {}) or {}
    reinf = state.get("story_reinforcement", {}) or {}

    units = {}
    for k in UNIT_KEYS + [EPILOGUE_KEY]:
        v = drafts.get(k, "")
        units[k] = len(v.strip()) if _filled(v) else 0
    units_done = sum(1 for k in UNIT_KEYS if units[k] > 0)

    # STEP 1 — 작품 자료
    s1 = _filled(state.get("f_working_title")) and (
        _filled(state.get("f_overview")) or _filled(state.get("f_synopsis"))
    )
    # STEP 2 — 분석 (문체 샘플은 선택이므로 분석·진단 리포트로 판단)
    s2_a = _filled(state.get("merged_analysis"))
    s2_b = _filled(state.get("gap_diagnosis"))
    s2 = "done" if (s2_a and s2_b) else ("partial" if (s2_a or s2_b) else "todo")
    # STEP 3 — 기승전결 보강
    seg_done = [s for s in SEGMENTS if _filled(reinf.get(s))]
    s3 = "done" if len(seg_done) == 4 else ("partial" if seg_done else "todo")
    # STEP 4 — Unit 설계
    bp_done = [g for g in BLUEPRINT_GROUPS if _filled(blueprints.get(g))]
    s4 = "done" if len(bp_done) == 6 else ("partial" if bp_done else "todo")
    # STEP 5 — 원고
    s5 = "done" if units_done == 12 else ("partial" if units_done else "todo")
    # STEP 7 — 제목 검수 (선택)
    s7 = "done" if (_filled(state.get("title_review")) or _filled(state.get("chapter_title_review"))) else "todo"

    steps = [
        (1, "작품 자료", "done" if s1 else "todo"),
        (2, "문체·분석", s2),
        (3, "기승전결 보강", s3),
        (4, "Unit 설계", s4),
        (5, "Unit 원고", s5),
        (6, "저장·내보내기", "todo"),
        (7, "제목 검수", s7),
    ]

    # 다음 본편 Unit — 가장 앞의 빈 Unit (중간이 비어 있으면 그곳이 우선)
    next_unit = next((k for k in UNIT_KEYS if units[k] == 0), "")

    notes = []
    # 중간 공백 경고: 뒤 Unit은 있는데 앞 Unit이 비어 있음
    last_written = max((i for i, k in enumerate(UNIT_KEYS) if units[k] > 0), default=-1)
    gaps = [k for i, k in enumerate(UNIT_KEYS) if i < last_written and units[k] == 0]
    if gaps:
        notes.append("중간에 비어 있는 Unit이 있습니다: " + ", ".join(f"UNIT {g}" for g in gaps))

    # Chapter 1 Stage 진행 (UNIT 01 확정 전)
    ch1_stages = [
        ("Stage A", _filled(state.get("ch1_stage_a"))),
        ("Stage B", _filled(state.get("ch1_stage_b"))),
        ("Stage C", _filled(state.get("ch1_stage_c"))),
    ]

    # 다음 할 일 결정 — 앞 STEP부터 차례로
    if not s1:
        nstep, title = 1, "STEP 1 · 작품 자료 입력"
        detail = "작품 제목과 개요(또는 시놉시스)를 입력하세요. 원작이 있으면 STEP 0에서 불러오면 자동으로 채워집니다."
    elif s2 != "done":
        nstep, title = 2, "STEP 2 · 분석 실행"
        detail = "STEP 2의 2-2(분석) → 2-3(진단) 버튼을 순서대로 누르세요. 2-1 문체 샘플 분석은 샘플이 있을 때만 씁니다."
    elif s3 != "done":
        miss = [s for s in SEGMENTS if s not in seg_done]
        nstep, title = 3, f"STEP 3 · '{miss[0]}' 구간 보강"
        detail = f"아직 비어 있는 구간: {', '.join(miss)}. 3-1 기 → 3-4 결 순서로 실행하세요."
    elif s4 != "done":
        miss = [g for g in BLUEPRINT_GROUPS if g not in bp_done]
        idx = BLUEPRINT_GROUPS.index(miss[0]) + 1
        nstep, title = 4, f"STEP 4 · 4-{idx} UNIT {miss[0]} 설계"
        detail = f"아직 비어 있는 설계: {', '.join('UNIT ' + g for g in miss)}. 4-1부터 순서대로 실행하세요."
    elif next_unit:
        nstep = 5
        if next_unit == "01":
            nxt_stage = next((n for n, d in ch1_stages if not d), "")
            if nxt_stage:
                btn = {"Stage A": "5-1", "Stage B": "5-2", "Stage C": "5-3"}[nxt_stage]
                title = f"STEP 5 · UNIT 01 {nxt_stage}"
                detail = f"STEP 5에서 UNIT 01을 고르고 {btn} · {nxt_stage} 생성 버튼을 누르세요."
            else:
                title = "STEP 5 · UNIT 01 확정"
                detail = "Stage A·B·C가 모두 있습니다. 5-4 · Chapter 1 확정 버튼을 누르세요."
        else:
            title = f"STEP 5 · UNIT {next_unit} 원고 생성"
            detail = (
                f"STEP 5에서 UNIT {next_unit}이 선택된 상태입니다. "
                "'5-1 · Unit 원고 생성' 버튼을 누르세요. "
                "생성이 끝나면 위쪽 '프로젝트 저장'으로 JSON을 한 번 받아두는 것을 권장합니다."
            )
    elif units[EPILOGUE_KEY] == 0:
        nstep, title = 6, "본편 완료 · STEP 6 저장 / 내보내기"
        detail = (
            "UNIT 01~12 본편이 모두 완성되었습니다. STEP 6에서 통합본 DOCX를 내려받으세요. "
            "UNIT 13 에필로그는 선택 사항이며, 원하면 STEP 5에서 UNIT 13을 골라 생성합니다."
        )
    else:
        nstep, title = 6, "완고 · STEP 6 저장 / 내보내기"
        detail = "본편과 에필로그가 모두 있습니다. STEP 6에서 통합본을 내려받고, STEP 7에서 제목을 검수하세요."

    return {
        "steps": steps,
        "units": units,
        "units_done": units_done,
        "next_unit": next_unit,
        "next_step": nstep,
        "next_title": title,
        "next_detail": detail,
        "notes": notes,
    }


def default_unit_selection(state: dict) -> str:
    """STEP 5 Unit 선택 상자의 기본값 — 다음에 쓸 Unit. 본편 완료 시 '12'."""
    p = compute_progress(state)
    return p["next_unit"] or "12"
