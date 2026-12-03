"""대표님이 지정한 소재를 그날 꺼내 주는 창고.

2026-12-03 09:53, 발행 7분 전에 "오늘같은 날은 워런버핏 하나 다루면 좋겠는데"를
들었다. 꽂을 자리가 없어서 그날은 못 넣었다. 여기 박아두는 것은 그래서 만든
장치의 경계다 - 하루 한 개, 다섯 칸은 그대로, 안 실리면 사람에게 알린다.
"""
import inspect

import pytest

from pipeline import picks as pk
from pipeline import run as run_mod


def test_적고_그날_꺼낸다():
    items = pk.add([], "워런버핏 투자 원칙", "2026-12-04")
    assert pk.due(items, "2026-12-03") == []      # 전날엔 안 나온다
    assert len(pk.due(items, "2026-12-04")) == 1  # 그날 나온다


def test_하루에_한_개만_남는다():
    """두 개면 다섯 칸 중 둘이 지정석이 된다. 뒤에 적은 것이 이긴다."""
    items = pk.add([], "워런버핏", "2026-12-04")
    items = pk.add(items, "연준 점도표", "2026-12-04")
    assert len(items) == 1
    assert items[0]["topic"] == "연준 점도표"
    assert len(pk.due(items, "2026-12-04")) == 1


def test_날짜가_지나도_안_닫혔으면_꺼낸다():
    items = pk.add([], "워런버핏", "2026-12-04")
    out = pk.due(items, "2026-12-07")
    assert len(out) == 1
    assert "밀렸다" in pk.as_prompt_block(out, "2026-12-07")


def test_닫은_것은_다시_안_나온다():
    items = pk.add([], "워런버핏", "2026-12-04")
    due = pk.due(items, "2026-12-04")
    items = pk.close(items, due, "2026-12-04")
    assert pk.due(items, "2026-12-05") == []


def test_기한_넘기면_치운다():
    items = pk.add([], "워런버핏", "2026-12-04")
    assert pk.prune(items, "2026-12-08") == items          # 7일 안이면 남는다
    assert pk.prune(items, "2026-12-20") == []             # 넘으면 버린다


def test_잘못_적으면_거절한다():
    with pytest.raises(ValueError):
        pk.add([], "", "2026-12-04")
    with pytest.raises(ValueError):
        pk.add([], "워런버핏", "내일")
    with pytest.raises(ValueError):
        pk.add([], "워런버핏", "2026-12-04", slot="본문아무데나")


def test_띄어쓰기는_세지_않는다():
    """'워런버핏'으로 적어도 지면의 '워런 버핏'은 실린 것이다."""
    assert pk.covered("워런버핏 투자 원칙", "워런 버핏이 남긴 원칙 하나를 봤습니다")


def test_통째로_빠지면_잡는다():
    assert not pk.covered("워런버핏", "코스피가 나흘째 올랐어요")


def test_불용어만_적으면_시비_걸지_않는다():
    """소재를 '오늘 뉴스 하나'처럼 적으면 검사할 낱말이 없다. 그럼 통과다."""
    assert pk.keywords("오늘 뉴스 하나") == []
    assert pk.covered("오늘 뉴스 하나", "아무 내용")


def test_창고가_없거나_깨져도_발행은_간다(tmp_path):
    missing = tmp_path / "없는파일.json"
    assert pk.load(missing) == []
    broken = tmp_path / "picks.json"
    broken.write_text("{이건 json이 아니다", encoding="utf-8")
    assert pk.load(broken) == []


def test_꺼낼_게_없으면_프롬프트에_아무것도_안_붙는다():
    assert pk.as_prompt_block([], "2026-12-04") == ""


def test_블록이_지켜야_할_것을_말한다():
    """지정 소재가 체감도 기준과 다섯 칸 구조를 깨뜨리지 않게 적어둔다."""
    block = pk.as_prompt_block(pk.due(pk.add([], "워런버핏", "2026-12-04"), "2026-12-04"),
                               "2026-12-04")
    assert "다섯 칸은 그대로다" in block          # 여섯 칸으로 늘리지 않는다
    assert "체감도 꼴찌" in block                  # 넣는 만큼 버린다
    assert "경제 기초 다지기" in block             # 날짜 없는 소재의 자리
    assert "1번 자리에 올리지 않는다" in block     # 배열은 체감도 순 그대로
    assert "지정받은 티를 내지 않고" in block      # 독자는 지정 사실을 모른다
    # STEP 6은 "오늘 본문에 나온 용어만" 고르라고 한다. 지정 소재는 본문에 없는
    # 말로 들어오니, 예외를 명시하지 않으면 모델이 자기 규칙에 걸려 소재를 버린다.
    assert "적용하지 않는다" in block
    assert "오늘 지면과 이어 붙인다" in block


def test_지정_소재_누락은_교열_묶음에_들어가지_않는다():
    """교열은 글만 손댄다. 안 실린 꼭지를 모델에게 돌려주면 지어내게 된다
    (팔로업 누락·카드 겹침과 같은 이유)."""
    assert "_lint_pick_missed" not in inspect.getsource(run_mod._writing_lints_for)
    assert "_lint_pick_missed" in inspect.getsource(run_mod.run)


def test_누락_린트가_지면_전체를_훑는다():
    data = {"news_cards": [{"title": "코스피 상승", "body": ["올랐어요"]}],
            "explainer": {"term": "증안펀드", "body": "비상 자금이에요"}}
    items = [{"topic": "워런버핏", "slot": "auto"}]
    assert run_mod._lint_pick_missed(items, data)        # 어디에도 없으면 걸린다
    data["explainer"]["body"] = "워런 버핏은 이렇게 말했어요"
    assert not run_mod._lint_pick_missed(items, data)    # 기초 다지기에 있으면 통과
    assert run_mod._lint_pick_missed([], data) == []     # 지정이 없으면 볼 것도 없다


# ── 기한과 우선순위 (2026-12-04 발행 전 연습에서 찾은 고장) ──────────────
# prune은 발행이 끝난 뒤에 돌기 때문에, due가 기한을 안 보면 기한 넘긴
# 소재가 그날 한 번 꺼내진 다음에 치워진다. 그리고 "오래된 것 먼저" 때문에
# 그 묵은 소재가 오늘 지정한 소재를 밀어낸다.

def test_기한_넘긴_소재는_꺼내지_않는다():
    items = [{"date": "2026-11-20", "topic": "지나간 것", "slot": "auto", "done": None}]
    assert pk.due(items, "2026-12-04") == []


def test_기한_안쪽이면_못_실은_것도_꺼낸다():
    # 휴장일에 걸려 못 나간 소재는 기한 안이면 다음 영업일에 나간다.
    items = [{"date": "2026-12-02", "topic": "못 나간 것", "slot": "auto", "done": None}]
    got = pk.due(items, "2026-12-04")
    assert [x["topic"] for x in got] == ["못 나간 것"]


def test_묵은_소재가_오늘_지정한_것을_밀어내지_않는다():
    items = [
        {"date": "2026-11-20", "topic": "지나간 것", "slot": "auto", "done": None},
        {"date": "2026-12-04", "topic": "연말정산 환급", "slot": "explainer", "done": None},
    ]
    got = pk.due(items, "2026-12-04")
    assert [x["topic"] for x in got] == ["연말정산 환급"]


def test_오늘_적힌_것이_기다린_것보다_먼저다():
    # 둘 다 기한 안이어도 사람이 "오늘"이라고 못 박은 것이 이긴다.
    items = [
        {"date": "2026-12-02", "topic": "기다린 것", "slot": "auto", "done": None},
        {"date": "2026-12-04", "topic": "오늘 것", "slot": "auto", "done": None},
    ]
    got = pk.due(items, "2026-12-04")
    assert [x["topic"] for x in got] == ["오늘 것"]


def test_내일_것은_오늘_꺼내지_않는다():
    items = [{"date": "2026-12-05", "topic": "내일 것", "slot": "auto", "done": None}]
    assert pk.due(items, "2026-12-04") == []
