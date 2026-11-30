"""본문 종결어미와 맺음 린트.

2026-11-30 대표님이 뉴스카드 5개에서 24군데를 고쳤다. 그중 14군데가
"해요체가 줄줄이 이어지는 자리의 끝 문장"이었고, 5군데가 "지켜보면 돼요"
같은 맺음이었다. 고친 방향은 한쪽뿐이었다 (해요체 -> 변주). 반대는 0회.

여기 박아두는 것은 규칙이 아니라 **그날의 초안과 수정본 그 자체**다.
규칙은 바뀔 수 있어도 대표님이 실제로 무엇을 고쳤는지는 안 바뀐다.
"""
from pipeline.run import _lint_endings, _lint_flat_closing

# 11/30 초안 중 1번 카드 (고치기 전)
DRAFT_BODY = [
    "11/25 한국은행이 발표한 10월 기준 은행권 가계대출 평균금리가 연 5.02%로 "
    "올라서며 약 3년 만에 5%선을 넘었어요.",
    "5대 은행 가계대출도 11월에만 2조 4천억원이 불어났어요. 금리 상단이 연 7%에 "
    "근접할 수 있다는 관측도 나오고 있어요.",
    "주담대 중 변동금리 비중이 61.9%에 달해요. 과거 저금리로 대출받은 차주들은 "
    "금리 재산정 시점에 높아진 금리를 적용받게 돼요.",
]
# 대표님 수정본
FIXED_BODY = [
    "11/25 한국은행이 발표한 평균금리가 연 5.02%로 올라서며 5%선을 넘었어요.",
    "5대 은행 가계대출도 11월에만 2조 4천억원이 불어났어요. 금리 상단이 연 7%에 "
    "근접할 수 있다는 관측도 나오고 있습니다.",
    "변동금리 비중이 61.9%에 달해서, 과거 저금리로 대출받은 차주들은 높아진 "
    "금리를 적용받게 될 수 있어요!",
]


def _card(body=None, why=None):
    return {"news_cards": [{"body": body or [], "why_for_workers": why or ""}]}


def test_해요체가_세_문장_넘게_이어지면_걸린다():
    hits = _lint_endings(_card(body=DRAFT_BODY))
    assert hits, "초안의 해요체 쏠림을 못 잡았다"
    assert "해요체" in hits[0]


def test_대표님이_고친_쪽은_통과한다():
    assert _lint_endings(_card(body=FIXED_BODY)) == []


def test_두_문장까지는_걸지_않는다():
    assert _lint_endings(_card(body=["금리가 올랐어요. 부담이 커졌어요."])) == []


def test_합니다체로만_써도_걸린다():
    # 전부 합니다체로 도망가면 그건 정부 보도자료다. 한쪽 쏠림은 양쪽 다 본다.
    body = ["금리가 올랐습니다. 부담이 커졌습니다. 전망이 어둡습니다."]
    hits = _lint_endings(_card(body=body))
    assert hits and "합니다체" in hits[0]


def test_판단이_안_서는_어미는_세지_않는다():
    # "~고요"는 갈래를 못 정한다. streak을 끊지도, 보태지도 않는다.
    body = ["올랐어요. 기록했고요. 불어났어요."]
    assert _lint_endings(_card(body=body)) == []


def test_독자를_바깥에_두는_맺음이_걸린다():
    why = "미리 가늠해 두는 게 도움이 돼요."
    hits = _lint_flat_closing(_card(why=why))
    assert hits and "도움이 돼요" in hits[0]


def test_같이_하자로_닫으면_통과한다():
    why = "국회에서 12/2까지 결론이 나는지를 같이 지켜보자구요!"
    assert _lint_flat_closing(_card(why=why)) == []


def test_수정_전후가_프롬프트에_남아있다():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    # 근거가 사라지면 규칙은 취향 싸움이 된다.
    assert "같이 지켜보자구요" in text
    assert "같은 종결어미를 세 문장 연속" in text
    assert "증안펀드" in text, "용어 풀이 사례가 빠졌다"
