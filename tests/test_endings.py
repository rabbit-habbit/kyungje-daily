"""본문 종결어미와 맺음 린트.

2026-11-30 대표님이 뉴스카드 5개에서 24군데를 고쳤다. 그중 14군데가
"해요체가 줄줄이 이어지는 자리의 끝 문장"이었고, 5군데가 "지켜보면 돼요"
같은 맺음이었다. 고친 방향은 한쪽뿐이었다 (해요체 -> 변주). 반대는 0회.

여기 박아두는 것은 규칙이 아니라 **그날의 초안과 수정본 그 자체**다.
규칙은 바뀔 수 있어도 대표님이 실제로 무엇을 고쳤는지는 안 바뀐다.
"""
from pipeline.run import (
    _lint_bang_on_bad_news,
    _lint_body_bang,
    _lint_choppy_tails,
    _lint_fancy_words,
    _lint_endings,
    _lint_flat_closing,
    _lint_insight_closing,
    _lint_para_tails,
    _lint_why_bang,
)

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
    # 2026-12-01에 "최소 2개"(바닥)에서 "두 개까지"(천장)로 바꿨다.
    assert "문단 끝 세 개 중 합니다체는 두 개까지다" in text
    assert "하나는 해요체로" in text
    assert "증안펀드" in text, "용어 풀이 사례가 빠졌다"


def test_뉴스_순서가_체감도_기준이다():
    """2026-11-30에 고정 배치(T1→W1→T2...)를 걷어내고 체감도 순으로 바꿨다.

    그날 모델이 낸 순서는 규칙과 정반대였는데(W→T→W→T→W), 대표님은 그걸
    고치는 대신 규칙 쪽을 바꿨다. 출처는 독자가 모르는 정보라서다.
    """
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "T1 → W1 → T2" not in text, "고정 배치 규칙이 남아있다"
    # 대표님이 직접 매긴 순서가 유일한 기준점이다. 이게 빠지면 취향 싸움이 된다.
    for item in ("코스피 5000선 회복", "주담대 금리 5% 돌파", "야간근무 권고안"):
        assert item in text, f"11/30 기준 예시에서 {item}이 빠졌다"
    assert "오늘 움직였는가" in text
    assert "몇 명에게 해당하는가" in text


def test_문단_끝이_전부_해요체면_걸린다():
    """자리 기준 린트. 2026-11-30 재발행에서 "세 문장 연속 금지"가 안 지켜졌다."""
    from pipeline.run import _lint_para_tails

    card = {"news_cards": [{"body": [
        "금리가 올랐어요. 부담이 커졌어요.",
        "환율도 움직였어요. 수입 물가가 따라와요.",
    ]}]}
    assert _lint_para_tails(card)


def test_문단_하나라도_합니다체로_닫으면_통과():
    from pipeline.run import _lint_para_tails

    card = {"news_cards": [{"body": [
        "금리가 올랐어요. 부담이 커졌어요.",
        "환율도 움직였어요. 수입 물가가 따라옵니다.",
    ]}]}
    assert _lint_para_tails(card) == []


def test_느낌표도_변주로_친다():
    from pipeline.run import _lint_para_tails

    card = {"news_cards": [{"body": ["금리가 올랐어요. 부담이 확 커졌어요!"]}]}
    assert _lint_para_tails(card) == []


def test_인사이트_규칙이_프롬프트에_있다():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "두 얼굴의 경제" in text, "11/30 인사이트 기준 예시가 빠졌다"
    assert "끝에서 두 번째 문장을 합니다체로 맺는다" in text


def test_프롬프트가_엉뚱한_용어_끌어오기를_막는다():
    """2026-11-30 재발행 때 그날 핵심도 아닌 "블랙아웃 기간"이 예시를 따라 실렸다.

    표현을 닮는 것 자체는 괜찮다 (대표님 판단). 막아야 할 것은 예시에 나왔다는
    이유만으로 오늘 뉴스에 없는 용어를 본문에 끌어오는 쪽이다.
    """
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "오늘 뉴스에 없는 용어를 끌어오지 말 것" in text
    assert "오늘 카드에 실제로 쓴 말" in text
    # 본은 남아있어야 한다. 다 빼면 모델이 참고할 게 없다.
    assert "비상 소방수 자금" in text


def test_니다로_끝나면_모두_합니다체다():
    """"ㅂ니다"로 적어두면 영영 안 걸린다. 조합된 글자는 자모로 안 쪼개진다."""
    from pipeline.run import _ending_kind

    for sent in ("수입 물가가 따라옵니다.", "변화가 나타납니다.", "같이 갑니다!",
                 "전망입니다.", "올랐습니다."):
        assert _ending_kind(sent) == "합니다체", sent


def _cards(*whys):
    return {"news_cards": [{"why_for_workers": w} for w in whys]}


def test_같이로_닫은_카드가_셋이면_걸린다():
    """2026-11-06에 "~보세요!"를 고치려고 넣은 "같이"가 11/30에 벌써 틱이 됐다.

    다섯 카드 중 넷이 "같이"로 닫혔다. 닫는 동작을 하나로 고정하면 그게
    무엇이든 틱이 된다. 그래서 표현을 금지하는 대신 횟수를 센다.
    """
    from pipeline.run import _lint_closing_tic

    hits = _lint_closing_tic(_cards(
        "변동금리라면 같이 지켜보자구요!",
        "대출 계획이 있다면 같이 챙겨봅시다!",
        "교대 근무라면 같이 확인해봅시다!",
    ))
    assert any("같이" in h for h in hits)


def test_둘까지는_봐준다():
    from pipeline.run import _lint_closing_tic

    hits = _lint_closing_tic(_cards(
        "변동금리라면 같이 지켜보자구요!",
        "대출 계획이 있다면 같이 챙겨봅시다!",
        "교대 근무하시는 분들껜 다음 달이 고비예요!",
    ))
    assert not any("같이" in h for h in hits)


def test_끝_두_어절이_같으면_틀을_찍어낸_것이다():
    from pipeline.run import _lint_closing_tic

    hits = _lint_closing_tic(_cards(
        "변동금리라면 같이 지켜보자구요!",
        "환율도 같이 지켜보자구요!",
        "다음 달이 고비예요!",
    ))
    assert any("같은 틀" in h for h in hits)


def test_마무리를_단어가_아니라_자세로_적어뒀다():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "최대 2개" in text
    assert "닫는 동작을 하나로 고정하면 그게 무엇이든 틱이 된다" in text


def test_why는_문단이_하나라서_규칙이_따로다():
    """2026-11-30 재발행에서 교열 뒤 남은 지적 4건이 전부 why였다.

    body는 문단이 2~3개라 "문단 끝을 바꿔라"가 통하지만, why는 한 덩어리라
    끝이 한 곳뿐이다. 거기만 바꾸면 앞에 해요체 3~4문장이 그대로 남는다.
    """
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "여기는 문단이 하나다" in text
    assert "마지막 문장과 중간 한 문장" in text
    # 교열 쪽에도 같은 안내가 있어야 한다. 한쪽만 알면 교열이 못 고친다.
    assert '"뉴스N.why"로 걸린 것은 문단이 하나입니다' in text


def test_교열이_느낌표를_떼지_않도록_적어뒀다():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "summarize.py"
    text = src.read_text(encoding="utf-8")
    assert "느낌표를 떼지 마세요" in text
    assert "금지 목록 안에서" in text


# ---------------------------------------------------------------------------
# 2026-12-01: 반대쪽 쏠림. "카드 하나에 최소 2개"라고 바닥만 정했더니
# 다섯 장 15문단이 전부 합니다체로 닫혔다. 바닥만 재면 천장까지 올라간다.
# ---------------------------------------------------------------------------

# 그날 실제로 나간 문단 끝 열다섯 개
PUBLISHED_1201 = [
    ["역대 최대 실적입니다.", "넘긴 건 처음입니다.", "살펴봐야 할 지점입니다."],
    ["내년 6월로 미뤄졌습니다.", "압력을 받고 있는 상황입니다.", "다시 튀길 수 있습니다."],
    ["요동칠 수 있다는 우려 때문입니다.", "전세난이 번지는 구조입니다.", "지적도 나오고 있습니다."],
    ["모두 12월 인상을 예상했습니다.", "금세 희석됩니다.", "새벽 4시에 나옵니다."],
    ["비급여 미용 시장으로 가버리는 겁니다.", "도입한 상태입니다.", "판박이처럼 닮았습니다."],
]


def _bodies(bodies):
    return {"news_cards": [{"body": b} for b in bodies]}


def test_전부_합니다체면_카드마다_걸린다():
    msgs = _lint_para_tails(_bodies(PUBLISHED_1201))
    assert len(msgs) == 5
    for i, m in enumerate(msgs, 1):
        assert m.startswith(f"뉴스{i}.body")
        assert "전부 합니다체" in m


def test_셋_중_둘만_합니다체면_안_걸린다():
    # 2026-11-30 대표님 수정본의 모양
    ok = _bodies([["역대 최대 실적입니다.", "넘긴 건 처음이에요.", "살펴봐야 할 지점입니다."]])
    assert _lint_para_tails(ok) == []


def test_전부_해요체도_여전히_걸린다():
    flat = _bodies([["실적이에요.", "처음이에요.", "지점이에요."]])
    msgs = _lint_para_tails(flat)
    assert len(msgs) == 1 and "전부 해요체" in msgs[0]


def test_느낌표로_닫힌_문단은_딱딱한_쪽으로_안_센다():
    # 해요체 + 느낌표는 합니다체가 아니다. 상한 린트에 걸리지 않아야 한다.
    ok = _bodies([["실적입니다.", "처음입니다.", "불을 붙였어요!"]])
    assert _lint_para_tails(ok) == []


def test_본문_느낌표_0개면_걸린다():
    msgs = _lint_body_bang(_bodies(PUBLISHED_1201))
    assert len(msgs) == 1
    assert "15문단" in msgs[0]
    # 지면 전체를 가리키는 지적이라 카드를 특정하는 말이 없어야 한다
    # (_flagged_cards가 다섯 장 전부 보내도록)
    assert "뉴스" not in msgs[0]


def test_본문에_느낌표_하나라도_있으면_안_걸린다():
    ok = _bodies([["역대 최대 실적입니다!", "처음이에요.", "지점입니다."]])
    assert _lint_body_bang(ok) == []


def test_느낌표_린트는_카드가_없으면_조용하다():
    assert _lint_body_bang({"news_cards": []}) == []
    assert _lint_body_bang({}) == []


def test_느낌표_0개_지적은_카드_전부를_가리킨다():
    from pipeline.summarize import _flagged_cards
    msgs = _lint_body_bang(_bodies(PUBLISHED_1201))
    assert _flagged_cards(msgs, 5) == [0, 1, 2, 3, 4]


# ---------------------------------------------------------------------------
# 2026-12-01: why 마무리 린트가 "금지 문구 목록"이라 목록에 없는 말은 통과했다.
# "읽어두셔야 합니다." / "생긴 셈입니다." / "빨라질 수 있습니다." 셋 다 통과.
# 표현은 또 바뀐다. 세는 일은 안 바뀐다.
# ---------------------------------------------------------------------------

# 그날 실제로 나간 why 마무리 다섯 개
WHY_CLOSINGS_1201 = [
    "수출 호조는 코스피 반등의 근거가 돼요. 증안펀드 추가 증액 규모 확정 시점을 같이 챙겨보자구요!",
    "이 수치가 주가 흐름과 직결되는 신호예요. 수출 전체가 흔들릴 수 있다는 리스크도 같이 읽어두셔야 합니다.",
    "유가가 내려가면 기름값으로 옵니다. 내년 6월까지 긴 불확실성 구간이 생긴 셈입니다.",
    "재건축 단지 주변 전세라면 영향을 받아요. 구역의 단지 규모를 확인해두시면 도움이 될 거예요.",
    "건강보험료와 실손보험에 연결돼요. 결과가 어떻게 나오느냐에 따라 국내 논의가 빨라질 수 있습니다.",
]


def test_합니다체_마침표로_닫힌_why가_셋이면_걸린다():
    rd = {"news_cards": [{"why_for_workers": w} for w in WHY_CLOSINGS_1201]}
    msgs = _lint_flat_closing(rd)
    hits = [m for m in msgs if "조용히 닫힌다" in m]
    assert len(hits) == 1
    # 걸린 카드 번호가 메시지에 들어 있어야 교열이 그 자리만 본다
    for n in ("뉴스2", "뉴스3", "뉴스5"):
        assert n in hits[0]
    assert "뉴스1" not in hits[0] and "뉴스4" not in hits[0]


def test_하나까지는_봐준다():
    # 전부 느낌표로 닫게 만들면 그게 또 틱이 된다. 상한으로 쓴다.
    rd = {"news_cards": [
        {"why_for_workers": "앞문장이에요. 같이 챙겨보자구요!"},
        {"why_for_workers": "앞문장이에요. 도움이 될 거예요!"},
        {"why_for_workers": "앞문장이에요. 생긴 셈입니다."},
    ]}
    assert [m for m in _lint_flat_closing(rd) if "조용히 닫힌다" in m] == []


def test_금지_문구_목록도_그대로_작동한다():
    rd = {"news_cards": [{"why_for_workers": "그래서 지켜보면 돼요."}]}
    assert any("지켜보면 돼요" in m for m in _lint_flat_closing(rd))


def test_인사이트_끝_두_문장이_둘_다_합니다체면_걸린다():
    rd = {"insight": (
        "오늘은 두 얼굴이 드러난 하루라는 거예요. "
        "수출은 웃었지만 유가 불확실성은 커지고 있습니다. "
        "그 열기가 물가와 금리를 자극하는 양면을 가지고 있습니다. "
        "12/9 FOMC 이후 어떻게 바뀌는지가 연말의 핵심 변수입니다."
    )}
    msgs = _lint_insight_closing(rd)
    # 이 예시는 "연말의 핵심 변수입니다."로 끝나서 중립 사실 맺음에도 걸린다.
    # 둘은 다른 지적이라 따로 센다 (2026-12-03에 맺음 규칙이 늘었다).
    assert any("끝 두 문장" in m for m in msgs), msgs


def test_인사이트_마지막이_해요체면_안_걸린다():
    rd = {"insight": (
        "수출은 웃었지만 유가 불확실성은 커지고 있습니다. "
        "결국 12/9 FOMC가 연말의 갈림길이 되겠어요!"
    )}
    assert _lint_insight_closing(rd) == []


def test_인사이트가_한_문장이면_조용하다():
    assert _lint_insight_closing({"insight": "한 문장입니다."}) == []
    assert _lint_insight_closing({}) == []


# ── 2026-12-02 대표님이 직접 고친 why 다섯 장 ──────────────────────────
#
# "직장인이 알아야하는 이유가 너무 연속으로 느낌표로 끝나서.. 이거 적절히
# 섞었으면 좋겠어. 그리고 너무 같은 내용을 반복하지 않게."
#
# 나간 것은 다섯 장 전부 느낌표였고, 수정본은 느낌표 둘 + 마침표 셋이다.
# 마침표 셋 안에 해요체 둘과 합니다체 하나가 섞여 있다. 여기 박아두는 것은
# 그 맺음들 자체다.
WHY_TAILS_SENT_1202 = [          # 나간 것
    "12/9 미국 FOMC 결과가 나오면 다시 한번 변동성이 커질 수 있으니, 그때까지 같이 지켜봐요!",
    "12/9 FOMC 결과와 점도표(2027년 금리 경로)가 나오는 날, 같이 체크해보는 게 좋겠어요!",
    "보전 기준을 둘러싼 법적 다툼 결과가 내년 에너지 정책에도 영향을 줄 수 있으니, 흐름을 같이 봐두는 것이 좋겠어요!",
    "미래대응기금이 실제로 어떤 사업에 집행되는지는 법안 세부 내용이 공개될 때 확인해볼 대목이에요!",
    "미국과 이란의 협상 진행 상황이 앞으로의 유가 방향을 갈라놓을 가장 큰 변수이니, 함께 지켜봐요!",
]
WHY_TAILS_FIXED_1202 = [         # 대표님 수정본
    "그런데 반등 속도가 빠른 만큼, 여러 번 나눠서 거래하시는 게 한꺼번에 몰아서 움직이는 것보다 리스크가 낮아요.",
    "12/9 FOMC 결과와 점도표(2027년 금리 경로)가 나오는 날, 같이 체크해봐요!",
    "보전 기준을 둘러싼 법적 다툼 결과가 내년 에너지 정책에도 영향을 줄 수 있으니, 흐름을 같이 봐둡시다!",
    "주담대 금리는 국채 금리와 연동되기 때문에, 이 소식이 대출 금리 상단을 제한하는 효과가 될 수도 있어요.",
    "미국과 이란의 협상 진행 상황이 앞으로의 유가 방향을 갈라놓을 가장 큰 변수이니, 지켜봐야합니다.",
]


def _whys(tails):
    return {"news_cards": [{"why_for_workers": t} for t in tails]}


def test_why가_전부_느낌표면_걸린다():
    hits = _lint_why_bang(_whys(WHY_TAILS_SENT_1202))
    assert hits and "5개" in hits[0], hits


def test_대표님_수정본의_느낌표_배분은_통과한다():
    """느낌표 둘 + 마침표 셋. 이게 기준이다."""
    assert _lint_why_bang(_whys(WHY_TAILS_FIXED_1202)) == []
    # 마침표 셋 중 합니다체는 하나뿐이라 조용한 맺음 점검도 통과한다.
    assert not [h for h in _lint_flat_closing(_whys(WHY_TAILS_FIXED_1202))
                if "조용히 닫힌다" in h]


def test_대표님이_지운_말이_걸린다():
    """"함께"와 "~하는 게 좋겠어요!". 뜻이 아니라 말투 문제다."""
    hits = _lint_flat_closing(_whys(WHY_TAILS_SENT_1202))
    assert any("함께" in h for h in hits), hits
    assert any("좋겠어요" in h for h in hits), hits
    # 수정본에 남은 "같이"는 걸리지 않는다.
    assert _lint_flat_closing(_whys(WHY_TAILS_FIXED_1202)) == []


def test_나쁜_소식에_붙은_느낌표가_걸린다():
    """2026-12-02: "느낌표가 있으니까 기쁜 소식이 아닌데 뭔가 기쁜소식처럼 느껴져"."""
    bad = {"news_cards": [{"body": [
        "호르무즈 해협에서 유조선 여러 척이 기뢰에 잇달아 피격됐다는 소식이 "
        "가격을 끌어올렸습니다!"
    ]}]}
    hits = _lint_bang_on_bad_news(bad)
    assert hits and "피격" in hits[0], hits
    # 반가운 놀람에는 붙어도 된다.
    good = {"news_cards": [{"body": ["반도체 비중이 50%를 넘은 건 사상 처음이에요!"]}]}
    assert _lint_bang_on_bad_news(good) == []


def test_why가_전부_마침표여도_걸린다():
    """상한만 걸면 모델은 반대 끝까지 간다. 양쪽을 다 본다."""
    quiet = [t.rstrip("!") + "." for t in WHY_TAILS_FIXED_1202]
    hits = _lint_why_bang(_whys(quiet))
    assert hits and "모두 마침표" in hits[0], hits


def test_고요로_끊은_자리를_잡는다():
    bad = {"news_cards": [{"body": [
        "외국인 투자자가 4거래일 연속 순매수하며 오늘만 4천억 원 넘게 사들이고 있고요. "
        "최근 반도체 수출 호조가 투자 심리를 떠받치는 모습이에요."
    ]}]}
    assert _lint_choppy_tails(bad)
    fixed = {"news_cards": [{"body": [
        "외국인 투자자가 4거래일 연속 순매수하며 오늘만 4천억 원 넘게 사들이고 있는데, "
        "최근 반도체 수출 호조가 투자 심리를 떠받치는 모습이에요."
    ]}]}
    assert _lint_choppy_tails(fixed) == []


def test_멋_부린_말을_잡는다():
    """대표님이 실제로 지운 말들. 새 말까지 다 잡지는 못해도 재발은 막는다."""
    data = {
        "news_cards": [{"body": ["증안펀드(금융권이 돈을 모아 주식을 사주는 비상 소방수 자금)가…"],
                        "why_for_workers": ""}],
        "insight": "온기와 압력이 공존하는 장세예요.",
        "group_note": "오늘 이 묘한 엇박자를 정리해 봤습니다!",
    }
    hits = _lint_fancy_words(data)
    assert any("소방수" in h for h in hits), hits
    assert any("온기와" in h for h in hits), hits
    assert any("묘한" in h for h in hits), hits
    # 고친 쪽은 조용하다.
    ok = {"news_cards": [{"body": ["증안펀드(금융권이 돈을 모아 주식을 사주는 비상 자금)가…"],
                          "why_for_workers": ""}],
          "insight": "계좌는 웃는데 돈의 출구는 좁아지고 있어요.",
          "group_note": "무슨일 때문인지 정리해 봤습니다!"}
    assert _lint_fancy_words(ok) == []


def test_나쁜_소식_느낌표는_기계가_고친다():
    """고치는 법이 하나뿐인 지적은 모델에게 보내지 않는다."""
    import json
    import re

    from pipeline.run import _autofix

    data = {"news_cards": [{"body": [
        "WTI 원유 가격이 4.87% 급등해 86.41달러에 마감했어요.",
        "유조선 여러 척이 기뢰에 잇달아 피격됐다는 소식이 가격을 끌어올렸습니다!",
    ], "why_for_workers": "반도체 비중이 50%를 넘은 건 사상 처음이에요!"}]}
    nums = lambda o: sorted(re.findall(r"\d+(?:[.,]\d+)*", json.dumps(o, ensure_ascii=False)))
    before = nums(data)
    log = _autofix(data)
    assert len(log) == 1, log
    assert data["news_cards"][0]["body"][1].endswith("끌어올렸습니다.")
    # 숫자도 다른 문장도 건드리지 않는다.
    assert nums(data) == before
    assert data["news_cards"][0]["why_for_workers"].endswith("처음이에요!")
    assert _lint_bang_on_bad_news(data) == []


# ── 나쁜 소식 판정이 더 긴 말을 쪼개 읽지 않는다 ─────────────────────────
# 2026-12-03: "분위기가 완전히 달라졌어요!"가 "위기"로 걸렸다. 반가운 문장이고,
# 자동 교정은 같은 기준이라 느낌표를 조용히 떼어냈을 것이다.
def test_분위기는_위기가_아니다():
    from pipeline.run import _bad_news_hits, _drop_bad_news_bang
    assert _bad_news_hits("불과 2주 만에 분위기가 완전히 달라졌어요!") == []
    out, changed = _drop_bad_news_bang("분위기가 완전히 달라졌어요!")
    assert out.endswith("!"), out
    assert changed == []


def test_사고팔다는_사고가_아니다():
    from pipeline.run import _bad_news_hits
    assert _bad_news_hits("군중 심리를 따라 사고팔지 마세요") == []
    assert _bad_news_hits("사고 싶은 종목이 생겼어요") == []


def test_진짜_나쁜_소식은_그대로_걸린다():
    from pipeline.run import _bad_news_hits, _drop_bad_news_bang
    assert "위기" in _bad_news_hits("외환위기 수준의 충격이에요")
    assert "급락" in _bad_news_hits("증시가 급락했어요")
    out, changed = _drop_bad_news_bang("유조선이 기뢰에 피격됐습니다!")
    assert out.endswith("."), out
    assert changed


# ── 신문 관용구 (2026-12-03) ────────────────────────────────────────────
# 대표님: "~를 일기로 별세했어요. 가 무슨 말이야?"
def test_신문_관용구를_잡는다():
    from pipeline.run import _lint_newspaper_idioms
    data = {"news_cards": [{"title": "t", "body": ["워런 버핏이 96세를 일기로 별세했어요."],
                            "why_for_workers": ""}]}
    out = _lint_newspaper_idioms(data)
    assert len(out) == 1 and "일기로" in out[0], out


def test_대표님이_쓴_말은_걸리지_않는다():
    """정답지는 그룹톡 멘트에 있다 - "96세로 세상을 떠났습니다"."""
    from pipeline.run import _lint_newspaper_idioms
    data = {"news_cards": [{"title": "t", "body": ["워런 버핏이 96세로 세상을 떠났어요."],
                            "why_for_workers": ""}],
            "group_note": "워런 버핏이 96세로 세상을 떠났습니다. 그는 무엇을 지켰을까요?"}
    assert _lint_newspaper_idioms(data) == []


def test_관용구는_교열로_돌려준다():
    """한 낱말을 바꾸면 고쳐진다. 카드를 버릴 필요가 없으니 모델에게 보낸다."""
    import inspect
    from pipeline import run as run_mod
    assert "_lint_newspaper_idioms" in inspect.getsource(run_mod._writing_lints_for)


# ── 인사이트를 중립 사실로 닫지 않는다 (2026-12-03) ─────────────────────
INSIGHT_1203_MINE = "미 10년물 금리가 5%를 넘었습니다. 다음 분기점은 12/9 FOMC예요."
INSIGHT_1203_ANSWER = ("미 10년물 금리가 5%를 넘었습니다. 다음 분기점은 12/9 FOMC가 "
                       "되네요. 같이 지켜보시죠!")


def test_인사이트가_중립_사실로_닫히면_걸린다():
    from pipeline.run import _lint_insight_closing
    out = _lint_insight_closing({"insight": INSIGHT_1203_MINE})
    assert any("중립 사실" in m for m in out), out


def test_인사이트_정답지는_걸리지_않는다():
    from pipeline.run import _lint_insight_closing
    assert _lint_insight_closing({"insight": INSIGHT_1203_ANSWER}) == []


def test_인사이트_프롬프트가_자리별_상한을_말한다():
    import inspect
    from pipeline import summarize as sm
    src = inspect.getsource(sm)
    assert "중립 사실로 조용히 닫지 않습니다" in src
    assert "상한은 자리마다 따로 셉니다" in src
    assert "소리 내어 읽었을 때 친구에게 할 법한 말인가" in src  # 관용구 기준
