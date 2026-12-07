"""다섯 장이 서로 겹치는지 보는 린트.

2026-12-01 대표님: "5개가 서로 겹치는건 없어야한다". 그날 1번 "코스피 나흘째
상승"의 본문이 반등 배경으로 "역대 최대 반도체 수출 발표"를 들었고, 그게 2번
카드의 제목이었다.

여기 박아두는 것은 규칙이 아니라 **그날 실제로 나간 글과, 겹치지 않았던 전날
글**이다. 판정 방법은 또 바뀌겠지만 두 날의 글은 안 바뀐다. 전날(11/30) 지면에는
"주담대 금리 5%"와 "12/9 FOMC 인상"이 같이 실렸다 - 분야는 같고 사건은 달라서
걸려서는 안 되는 쪽의 기준이다.
"""
import inspect

from pipeline import run as run_mod
from pipeline.run import _lint_card_overlap, _title_terms


def _card(title, body, why=""):
    return {"title": title, "body": body, "why_for_workers": why}


# 2026-12-01 발행본. 1번과 2번이 같은 사건이다.
CARDS_1201 = [
    _card(
        "📈 코스피 5374p…나흘째 상승, 증안펀드 자금 납입 시작",
        [
            "12/1 장중 코스피가 5374p(+2.94%)까지 올라서며 나흘 연속 상승세를 "
            "이어가고 있어요.",
            "11월 한 달간 20% 넘게 급락했던 코스피가 반등한 배경엔 세 가지가 "
            "겹쳤어요. 증안펀드 가동 기대, 역대 최대 반도체 수출 발표, 미국 "
            "AI·반도체주 강세가 한꺼번에 맞물린 겁니다.",
        ],
        "계좌를 열면 바로 보이는 숫자예요. 12/9 FOMC 결과·점도표 발표, 그리고 "
        "증안펀드 추가 증액 규모 확정 시점을 같이 챙겨보자구요!",
    ),
    _card(
        "🚀 반도체 수출 265% 급증…11월 수출 역대 최대!",
        [
            "12/1 산업통상부가 발표한 11월 수출입 동향에 따르면 지난달 수출이 "
            "1216억 달러로 월간 기준 사상 최대치를 기록했어요.",
            "반도체 수출이 630억 달러에 육박했고, 전체 수출의 51.8%를 "
            "차지했습니다.",
        ],
        "수출 호조는 코스피 반등의 든든한 근거가 돼요!",
    ),
    _card(
        "🛢️ OPEC+ 합의 실패…유가 불확실성 커졌어요",
        [
            "11/29 OPEC+ 화상회의에서 내년도 원유 생산 목표 합의에 실패했어요.",
            "WTI 유가는 11월 한 달간 약 20% 급락했어요.",
        ],
        "유가가 내리면 기름값이 싸지는 거 아닌가 싶으실 텐데, 불확실성이 커지면 "
        "오히려 휘발유 가격이 튀는 경우도 있어요.",
    ),
    _card(
        "🏠 서울 재건축 1000가구 초과도 인가 늦출 수 있어요",
        [
            "서울시가 재건축·재개발 인가 시기 조정 대상을 1000가구 초과 구역으로 "
            "넓히기로 했어요.",
            "목동 재건축 14개 단지만 해도 2만 6000가구가 넘습니다.",
        ],
        "서울에서 전세로 사시거나 이사를 앞두고 계신 분이라면 직접적인 뉴스예요!",
    ),
    _card(
        "🏦 12/9 미국 FOMC…기준금리 추가 인상 유력",
        [
            "미국 연준의 다음 FOMC 회의가 12/8~9에 열려요. 0.25%포인트 추가 "
            "인상할 가능성에 무게를 두고 있어요.",
            "한국은행도 11/26 금통위에서 기준금리를 3.25%로 올린 상태예요.",
        ],
        "변동금리 대출을 쓰고 계신 분들은 12월 금리 결과가 나온 뒤 내년 초 갱신 "
        "금리에 주목하실 필요가 있습니다.",
    ),
]

# 2026-11-30 발행본. 1번(주담대 금리)과 5번(FOMC)이 분야는 같고 사건은 다르다.
CARDS_1130 = [
    _card(
        "📉 주담대 금리 5% 돌파…가계 이자 부담 임계점",
        [
            "11/25 한국은행이 발표한 10월 기준 은행권 가계대출 평균금리가 연 "
            "5.02%로 올라서며 약 3년 만에 5%선을 넘었어요.",
            "11/26 금통위가 기준금리를 다시 3.25%로 올리면서 금리 상단이 연 7%에 "
            "근접할 수 있다는 관측도 나오고 있습니다.",
        ],
        "변동금리로 주담대를 쓰고 계신 분이라면 연 이자가 약 300만원 늘어나게 "
        "됩니다ㅠ",
    ),
    _card(
        "🏛️ 162조 미래대응기금, 왜 학계는 반대하나요?",
        [
            "정부가 2027년도 예산안에 162조 3천억원 규모의 '미래대응기금'을 "
            "신설하겠다고 발표했어요.",
            "경제·재정 10개 학회 소속 학자들이 11/26 공동성명을 냈습니다.",
        ],
        "나라 살림이 어디로 가는지 같이 보자구요!",
    ),
    _card(
        "📈 코스피 5000선 탈환…반도체 랠리+증안펀드 겹호재",
        [
            "11/30 오전 코스피가 전 거래일 대비 3%대 급등해 5000선을 회복했어요.",
            "11/29 증안펀드 투자관리위원회는 기존 약정액 10조 7,600억원에 대해 "
            "캐피털콜을 하기로 결정했습니다.",
        ],
        "국내 주식을 갖고 계신 분이라면 11월 급락분이 얼마나 회복됐는지 확인해 "
        "보자구요!",
    ),
    _card(
        "🌙 연속 야간근무 '3일 이하' 권고…직장인 영향은?",
        [
            "11/29 고용노동부가 연속 야간근무를 3일 이하로 관리하는 권고안을 "
            "발표했어요.",
            "다만 이번 권고안엔 법적 강제성이 없습니다.",
        ],
        "교대근무를 하고 계신 분이라면 사업장 규정이 바뀌는지 같이 지켜보자구요!",
    ),
    _card(
        "🏦 12/9 미국 FOMC…0.25%p 인상 93% 굳어져",
        [
            "미국 연준은 10/28 FOMC에서 기준금리를 3.75~4.00%로 동결했어요.",
            "CME 페드워치에 따르면 12월 회의에서 0.25%p 인상 확률이 약 93.5%로 "
            "집계됐습니다.",
        ],
        "글로벌 금융시장의 방향이 달라질 수 있어요!",
    ),
]


def _data(cards):
    return {"news_cards": cards}


def test_같은_사건을_두_칸에_쓰면_잡는다():
    out = _lint_card_overlap(_data(CARDS_1201))
    assert len(out) == 1, out
    assert "뉴스1·뉴스2" in out[0]
    # 무엇이 겹쳤는지 메시지에 들어 있어야 사람이 보고 판단할 수 있다.
    assert "반도체" in out[0] and "수출" in out[0]


def test_분야만_같은_날은_잡지_않는다():
    """11/30 지면엔 주담대 금리와 FOMC가 같이 실렸다. 둘 다 금리고 사건은 다르다."""
    assert _lint_card_overlap(_data(CARDS_1130)) == []


def test_같은_말이_두_문장에_흩어지면_세지_않는다():
    """한 문장으로 좁히는 게 이 린트의 전부다. 넓히면 그날 지면의 공통 어휘까지 센다."""
    scattered = [
        _card("📈 코스피 5374p 나흘째 상승", [
            "반도체 업황이 좋아요.",
            "수출도 늘었어요.",
            "역대 최대 기록이에요.",
        ]),
        _card("🚀 반도체 수출 역대 최대", ["11월 수출이 1216억 달러예요."]),
        _card("🛢️ OPEC+ 합의 실패", ["생산 목표 합의에 실패했어요."]),
    ]
    assert _lint_card_overlap(_data(scattered)) == []


def test_제목의_서술어는_사건의_이름이_아니다():
    terms = _title_terms("🏠 서울 재건축 1000가구 초과도 인가 늦출 수 있어요")
    assert "재건축" in terms
    assert "있어요" not in terms


def test_지면_공통_어휘는_빼고_센다():
    """제목 셋 이상에 나오는 말은 그날의 배경 어휘다. 그걸로 겹침을 재면 다 걸린다."""
    cards = [
        _card("📈 미국 금리 전망 흐려졌어요", [
            "미국 금리 전망을 두고 의견이 갈려요.",
        ]),
        _card("🏦 미국 금리 또 오르나", ["12월 인상 확률이 높아요."]),
        _card("💵 미국 금리와 환율", ["환율이 1400원을 넘었어요."]),
        _card("🏠 서울 재건축 속도 조절", ["인가 시기를 조정해요."]),
    ]
    # "미국"·"금리"가 제목 셋에 나오므로 세지 않는다 → 1·2는 걸리지 않는다.
    assert _lint_card_overlap(_data(cards)) == []


def test_카드가_없으면_조용히_넘어간다():
    assert _lint_card_overlap({}) == []
    assert _lint_card_overlap({"news_cards": [CARDS_1201[0]]}) == []
    assert _lint_card_overlap({"news_cards": ["문자열", None]}) == []


def test_겹침은_교열_묶음에_들어가지_않는다():
    """교열은 글만 손댄다. 겹침은 한 장을 버려야 고쳐지므로 모델에게 보내면
    없는 뉴스를 지어내게 된다 (팔로업 누락과 같은 이유)."""
    src = inspect.getsource(run_mod._writing_lints_for)
    assert "_lint_card_overlap" not in src
    # 대신 run()이 사람에게 띄워야 한다.
    assert "_lint_card_overlap" in inspect.getsource(run_mod.run)


# ── 어제·그제 지면과의 겹침 ─────────────────────────────────────────────
# 2026-12-03 대표님: "2번 카드는 어제랑 겹쳐". 12/9 FOMC가 사흘 연속 2번이었다.
PREV_1202_1201 = [
    ("2026-12-02", [
        "📈 코스피 5441p…외국인 매수에 5거래일 연속 상승",
        "🏦 12/9 FOMC…0.25%p 인상 사실상 확정",
        "⛽ 정유사 보전 1조674억 확정…업계는 반발",
        "🏛️ 825조 예산안 여야 합의…미래기금 신설 확정",
        "🛢️ WTI 86달러…호르무즈 기뢰 피격에 5% 급등",
    ]),
    ("2026-12-01", [
        "📈 코스피 5374p…나흘째 상승, 증안펀드 자금 납입 시작",
        "🚀 반도체 수출 265% 급증…11월 수출 역대 최대!",
        "🛢️ OPEC+ 합의 실패…유가 불확실성 커졌어요",
        "🏠 서울 재건축 1000가구 초과도 인가 늦출 수 있어요",
        "🏦 12/9 미국 FOMC…기준금리 추가 인상 유력",
    ]),
]
TITLES_1203 = [
    "📈 코스피 6거래일째 상승…5400선 재진입",
    "🏦 12/9 FOMC 인상 100%…전문가 93명 만장일치",
    "📉 미 10년물 국채금리 5% 돌파…주담대 추가 상승 압력",
    "📰 워런 버핏 96세 별세…출렁이는 장에서 그가 지킨 것",
    "🪙 코인 과세 2029년으로 또 미뤄졌어요…네 번째 연기",
]


def _titled(titles):
    return {"news_cards": [{"title": t} for t in titles]}


def test_사흘_연속_같은_사건을_잡는다():
    from pipeline.run import _lint_repeat_across_days
    out = _lint_repeat_across_days(_titled(TITLES_1203), PREV_1202_1201)
    assert len(out) == 2, out
    assert any(m.startswith("뉴스2") and "FOMC" in m for m in out)   # 대표님이 지적한 것
    assert any(m.startswith("뉴스1") and "코스피" in m for m in out)  # 같은 날 또 있었다
    assert all("사흘 연속" in m for m in out)


def test_새_뉴스는_걸리지_않는다():
    """버핏 별세·코인 과세는 그날 처음 실렸다. 걸리면 쓸 수 있는 카드가 없어진다."""
    from pipeline.run import _lint_repeat_across_days
    out = _lint_repeat_across_days(_titled(TITLES_1203[3:]), PREV_1202_1201)
    assert out == [], out


def test_하루만_겹치면_다르게_말한다():
    from pipeline.run import _lint_repeat_across_days
    out = _lint_repeat_across_days(_titled(["🏦 12/9 FOMC…0.25%p 인상 확정"]), PREV_1202_1201[:1])
    assert len(out) == 1 and "내일은 싣지 않는다" in out[0], out


def test_어제_지면이_없으면_조용히_넘어간다():
    from pipeline.run import _lint_repeat_across_days
    assert _lint_repeat_across_days(_titled(TITLES_1203), []) == []
    assert _lint_repeat_across_days({}, PREV_1202_1201) == []


def test_어제와의_겹침도_교열에_넣지_않는다():
    """한 장을 버려야 고쳐진다. 모델에게 돌려주면 없는 뉴스를 지어낸다."""
    src = inspect.getsource(run_mod._writing_lints_for)
    assert "_lint_repeat_across_days" not in src
    assert "_lint_repeat_across_days" in inspect.getsource(run_mod.run)


def test_프롬프트가_상한으로_말한다():
    """권유로 적어두면 안 지켜진다. 2026-12-03에 '우선 검토'가 사흘 연속을 못 막았다."""
    from pipeline import summarize as sm
    src = inspect.getsource(sm._build_user_prompt)
    assert "이틀 연속 실린 사건은 사흘째에 싣지 않습니다" in src
    assert "며칠째 연속" in src          # 새 정보가 아니라고 못 박는다
    assert "그날 결론이 나는 경우" in src  # 예외는 하나뿐
    assert "우선 검토하세요" not in src    # 권유 문구는 지웠다


# ── 결론 나는 날 예외 / 결론 전 재탕 ────────────────────────────────
#
# 2026-12-07 지면에 12/9 FOMC가 12/2에 이어 다시 실렸다. 그런데 결론은
# 12/9가 아니다 - 미국 현지 12/9 발표가 한국시각 12/10 새벽 4시라
# **12/10 지면**이 결과를 전하는 날이다. 프롬프트에는 "그날 결론이 나는
# 경우"가 예외로 적혀 있었지만 린트는 그걸 몰라서, 결과 발표일마다 가짜
# 경고가 떴다. 반대로 상한(이틀 연속)만 보니 하루 걸러 실으면 안 걸려서
# 예고가 결론일까지 반복될 수 있었다.

PREV_1207 = [
    ("2026-12-07", [
        "📉 엔비디아·오픈AI 쇼크…코스피 출렁이는 월요일",
        "🪙 AI가 비트코인 암호를 뚫는다?…일주일 새 30% 폭락",
        "🏦 주담대 변동형 비중 61.9%…금리 인상기 '부메랑' 경고",
        "🇺🇸 12/9 FOMC 25bp 추가 인상 전망…점도표도 주목",
        "🌡️ 12월인데 반바지 특수…기후위기 비용은 GDP 2.5%",
    ]),
]
FU_FOMC = {
    "date": "2026-12-10",
    "note": "12/9 FOMC 결과 및 점도표 공개(한국시각 12/10 새벽 4시). "
            "0.25%p 인상 단행 여부, 내년 금리 경로 점도표 변화 확인",
}
FU_MPC = {
    "date": "2026-12-15",
    "note": "11/26 금통위 의사록 공개. 위원별 소수의견 확인, 추가 인상 신호 있는지",
}
CARD_1210 = ["🇺🇸 FOMC 25bp 인상 확정…점도표는 2027년 두 차례"]


def test_결론_나는_날이면_면제한다():
    """12/10은 결과를 전하는 날이다. 예고 재탕이 아니다."""
    from pipeline.run import _lint_repeat_across_days
    out = _lint_repeat_across_days(_titled(CARD_1210), PREV_1207, due_items=[FU_FOMC])
    assert out == [], out


def test_예고를_안_해둔_사건은_면제받지_못한다():
    """면제는 미리 적어둔 팔로업으로만 받는다. 당일에 둘러댈 수 없다."""
    from pipeline.run import _lint_repeat_across_days
    assert _lint_repeat_across_days(_titled(CARD_1210), PREV_1207) != []
    assert _lint_repeat_across_days(_titled(CARD_1210), PREV_1207, due_items=[]) != []


def test_다른_사건_팔로업으로는_면제되지_않는다():
    """금통위 메모가 FOMC 카드와 2개(인상·추가) 맞는다. 그걸로 면제되면 안 된다."""
    from pipeline.run import _lint_repeat_across_days
    out = _lint_repeat_across_days(_titled(CARD_1210), PREV_1207, due_items=[FU_MPC])
    assert out != [], "엉뚱한 팔로업으로 면제됐다"


def test_조사_때문에_면제가_새지_않는다():
    """"점도표도"와 "점도표"는 글자가 다르다. 그대로 맞추면 겹침이 2개로 나와
    면제가 아예 발동하지 않았다 (2026-12-07 실측)."""
    from pipeline.run import _followup_shared, _title_terms, _CROSS_DAY_EXEMPT_TERMS
    terms = _title_terms("🇺🇸 12/9 FOMC 25bp 추가 인상 전망…점도표도 주목")
    assert len(terms & _title_terms(FU_FOMC["note"])) < _CROSS_DAY_EXEMPT_TERMS  # 옛 방식
    assert len(_followup_shared(terms, FU_FOMC["note"])) >= _CROSS_DAY_EXEMPT_TERMS
    # 면제 기준은 경고 기준보다 높다 - 거짓 면제가 거짓 경고보다 비싸다
    from pipeline.run import _CROSS_DAY_MIN_TERMS
    assert _CROSS_DAY_EXEMPT_TERMS > _CROSS_DAY_MIN_TERMS


def test_결론_전에_또_실으면_잡는다():
    """12/8·12/9에 또 실으면 독자는 같은 예고를 네 번 읽는다."""
    from pipeline.run import _lint_early_rerun
    out = _lint_early_rerun(_titled(PREV_1207[0][1]), [FU_FOMC])
    assert len(out) == 1, out
    assert out[0].startswith("뉴스4"), out
    assert "2026-12-10" in out[0] and "그날까지는 싣지 않는다" in out[0], out


def test_결론일_당일에는_조기_재탕이_아니다():
    """그날이 되면 그 팔로업은 꺼내지고(due) 남은 것(pending)에서 빠진다."""
    from pipeline.run import _lint_early_rerun
    assert _lint_early_rerun(_titled(CARD_1210), []) == []


def test_관계없는_카드는_조기_재탕이_아니다():
    from pipeline.run import _lint_early_rerun
    out = _lint_early_rerun(_titled(PREV_1207[0][1][:3]), [FU_FOMC])
    assert out == [], out


def test_조기_재탕도_교열에_넣지_않는다():
    """한 장을 버려야 고쳐진다. 돌려주면 없는 뉴스를 지어낸다."""
    src = inspect.getsource(run_mod._writing_lints_for)
    assert "_lint_early_rerun" not in src
    assert "_lint_early_rerun" in inspect.getsource(run_mod.run)


def test_프롬프트가_한국시각으로_말한다():
    """결론 나는 날을 미국 날짜로 읽으면 12/9에 없는 결과를 쓰게 된다."""
    from pipeline import summarize as sm
    src = inspect.getsource(sm._build_user_prompt)
    assert "한국시각" in src
    assert "12/10 지면" in src
    assert "12/9가 아닙니다" in src
    # 상한만으로는 하루 걸러 실으면 안 걸린다
    assert "결론 날짜가 아직 오지 않은 사건은 그 날짜까지 다시 싣지 않습니다" in src
