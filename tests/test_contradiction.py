"""한 카드가 같은 것을 두 방향으로 말하는지 보는 린트.

2026-12-08 뉴스1이 1문단에서 "비농업 고용이 줄면서 달러 약세가 왔고"라 하고,
2문단에서 "글로벌 달러 강세 흐름 속에서 원화만 나홀로 강세"라고 했다. 같은 날
달러가 약세이면서 강세일 수는 없다. 느낌표·권유 투·종결어미 린트는 모두
통과했는데 **뜻이 어긋난 것은 아무도 안 봤다.**

대표님: "형광펜은 피했지만 수강생이 물어볼 수 있어요."

아래 글은 그날 실제로 나간 본문이다. 판정 방법은 또 바뀌겠지만 이 글은
안 바뀐다. 같이 박아둔 것은 **걸려서는 안 되는 쪽**이다 - 11/9·11/16·11/30
"직장인이 알아야 하는 이유"의 "달러 강세 → 원화 약세" 설명이 그것이다.
첫 판에는 이 셋이 전부 오탐으로 떴다 (지난 27편 135장 중 4장).
"""
from pipeline.run import _lint_contradiction

# 2026-12-08 뉴스1 - 그대로
CARD_1208 = {
    "title": "💱 원화, 2년 3개월 만의 최저…환율 1313원 시대",
    "body": [
        "12/8 오전 원·달러 환율이 1313원까지 내려앉았어요. 2년 3개월 만의 최저치입니다. "
        "미국 11월 비농업 부문 고용이 예상과 반대로 6000개나 줄면서 달러 약세가 왔고, "
        "여기에 반도체 수출 호조로 기업들이 달러를 원화로 바꾸는 물량까지 쏟아졌거든요.",
        "재밌는 건 글로벌 달러 강세 흐름 속에서 원화만 유독 강한 '나홀로 강세'라는 "
        "점이에요. 반도체 수출이 11월 한 달에만 630억 달러로 역대 최대를 찍었는데, "
        "그 대금이 국내로 들어와 원화로 환전되면서 환율을 끌어내린 겁니다.",
    ],
    "why_for_workers": "환율이 떨어지면 해외 직구나 해외여행 비용이 줄어요.",
}

# 11/9·11/16·11/30 "직장인이 알아야 하는 이유" - 원인 사슬. 걸려선 안 된다.
CHAIN_CARDS = [
    {"body": ["미국 금리가 오르면 달러 강세→원화 약세 흐름이 나타나요."], "why_for_workers": ""},
    {"body": ["미 국채 금리가 오르면 달러 강세 → 원화 약세로 이어져요."], "why_for_workers": ""},
    {"body": ['미국 금리가 오르면 "달러 강세 → 원화 약세 → 수입물가 상승"이에요.'], "why_for_workers": ""},
]


def _one(card):
    return _lint_contradiction({"news_cards": [card]})


def test_12_08_카드가_걸린다():
    out = _one(CARD_1208)
    assert len(out) == 1, out
    assert out[0].startswith("뉴스1")
    assert "달러 약세" in out[0] and "달러 강세" in out[0]
    assert "같은 날 둘 다일 수는 없다" in out[0]


def test_원인_사슬은_걸리지_않는다():
    """"달러 강세 → 원화 약세"의 약세는 달러 것이 아니라 원화 것이다."""
    for card in CHAIN_CARDS:
        assert _one(card) == [], card["body"]


def test_흐름이_바뀐_이야기는_걸리지_않는다():
    """시점이 밝혀져 있으면 모순이 아니다."""
    for body in (
        "그동안 이어진 달러 강세가 꺾이면서 달러 약세로 돌아섰어요.",
        "어제까지 달러 강세였는데 오늘은 달러 약세예요.",
        "달러 강세가 이어졌지만, 이번 주 들어 달러 약세로 전환됐습니다.",
    ):
        assert _one({"body": [body], "why_for_workers": ""}) == [], body


def test_방향과_무관한_문장은_걸리지_않는다():
    card = {"body": ["기업들이 달러를 원화로 바꾸는 물량이 쏟아졌어요. 원화 강세가 이어집니다."],
            "why_for_workers": ""}
    assert _one(card) == []


def test_한_카드에_한_번만_알린다():
    """같은 모순을 세 문단에서 세 번 말해도 지적은 하나다."""
    card = {"body": ["달러 약세예요.", "달러 강세예요.", "또 달러 약세예요."],
            "why_for_workers": ""}
    assert len(_one(card)) == 1


def test_카드마다_따로_센다():
    out = _lint_contradiction({"news_cards": [CARD_1208, CHAIN_CARDS[0], CARD_1208]})
    assert len(out) == 2
    assert out[0].startswith("뉴스1") and out[1].startswith("뉴스3")


def test_why_문단도_본다():
    """본문은 멀쩡한데 "직장인이 알아야 하는 이유"에서 뒤집히는 날도 있다."""
    card = {"body": ["달러 약세로 환율이 내렸어요."],
            "why_for_workers": "달러 강세가 이어지니 해외여행 비용은 늘어요."}
    assert len(_one(card)) == 1


def test_빈_카드에_터지지_않는다():
    assert _lint_contradiction({}) == []
    assert _lint_contradiction({"news_cards": []}) == []
    assert _lint_contradiction({"news_cards": [{}, None, "문자열"]}) == []


def test_교열로_돌려준다():
    """한 장을 버려야 하는 겹침과 달리, 구절 하나를 고치면 되는 문제다."""
    import inspect
    from pipeline import run as run_mod
    src = inspect.getsource(run_mod._writing_lints_for)
    assert "_lint_contradiction" in src


def test_프롬프트도_금지한다():
    """린트는 뒤에서 잡고, 막는 건 프롬프트다."""
    from pipeline import summarize as sm
    assert "같은 것을 두 방향으로 말하지 않습니다" in sm.SYSTEM_PROMPT
    assert "나홀로 강세" in sm.SYSTEM_PROMPT   # 관용구를 그대로 가져오지 말라고
