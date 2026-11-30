"""팔로업 창고.

2026-11-30 브리핑 하나에만 12/1 수출입, 12/2 예산안, 12/9 FOMC 세 개가
걸렸다. 대표님이 "이렇게 다뤘으면 12/2 즈음에 팔로업 해줘야 해"라고 했다.
매일 세 개씩 쌓이면 사람이 못 챙긴다.
"""
import json

from pipeline import followups as fu
from pipeline.run import _lint_followup_missed

TODAY = "2026-11-30"


def test_미래_날짜만_받는다():
    got = fu.accept([
        {"date": "2026-12-02", "note": "예산안 처리 시한"},
        {"date": "2026-11-30", "note": "오늘은 약속이 아니다"},
        {"date": "2026-11-01", "note": "과거"},
    ], TODAY)
    assert [x["date"] for x in got] == ["2026-12-02"]


def test_너무_먼_날짜는_버린다():
    assert fu.accept([{"date": "2027-06-01", "note": "반년 뒤"}], TODAY) == []


def test_하루_세_개까지만_받는다():
    raw = [{"date": f"2026-12-0{i}", "note": f"{i}번"} for i in range(1, 6)]
    assert len(fu.accept(raw, TODAY)) == fu.MAX_PER_DAY


def test_망가진_입력에_넘어지지_않는다():
    # 모델 출력은 믿을 수 없다. 여기서 터지면 브리핑이 안 나간다.
    for junk in (None, "문자열", [None, 3, {}], [{"date": "2026-13-45", "note": "x"}],
                 [{"date": "2026-12-02"}], [{"note": "날짜 없음"}]):
        assert fu.accept(junk, TODAY) == []


def test_기한이_지나도_안_닫혔으면_꺼낸다():
    items = fu.accept([{"date": "2026-12-02", "note": "예산안"}], TODAY)
    assert fu.due(items, "2026-12-05"), "놓친 약속이 조용히 사라지면 안 된다"
    block = fu.as_prompt_block(fu.due(items, "2026-12-05"), "2026-12-05")
    assert "예고한 날이 지났다" in block


def test_닫힌_것은_다시_안_꺼낸다():
    items = fu.accept([{"date": "2026-12-02", "note": "예산안"}], TODAY)
    d = fu.due(items, "2026-12-02")
    fu.close(items, d, "2026-12-02")
    assert fu.due(items, "2026-12-03") == []


def test_같은_약속이_또_들어오면_안_받는다():
    a = fu.accept([{"date": "2026-12-02", "note": "예산안"}], TODAY)
    b = fu.accept([{"date": "2026-12-02", "note": "예산안"}], TODAY)
    assert len(fu.merge(a, b)) == 1


def test_오래_지난_것은_치운다():
    items = fu.accept([{"date": "2026-12-02", "note": "예산안"}], TODAY)
    assert fu.prune(items, "2026-12-05")          # 아직 산다
    assert fu.prune(items, "2027-01-20") == []    # 2주 넘게 지났다


def test_꺼낼_게_없으면_프롬프트를_건드리지_않는다():
    assert fu.as_prompt_block([], TODAY) == ""


def test_창고가_깨져도_발행은_계속된다(tmp_path):
    bad = tmp_path / "followups.json"
    bad.write_text("{ 망가진 json", encoding="utf-8")
    assert fu.load(bad) == []


def test_저장하고_다시_읽으면_같다(tmp_path):
    p = tmp_path / "followups.json"
    items = fu.accept([{"date": "2026-12-02", "note": "예산안 처리"}], TODAY)
    fu.save(items, p)
    assert fu.load(p) == items
    assert json.loads(p.read_text(encoding="utf-8"))["items"][0]["note"] == "예산안 처리"


def test_안_다룬_팔로업이_걸린다():
    due = [{"date": "2026-12-02", "note": "미래대응기금 예산안 처리 시한 확인"}]
    report = {"news_cards": [{"title": "코스피 급등", "body": ["반도체가 올랐어요."]}]}
    assert _lint_followup_missed(due, report)


def test_다룬_팔로업은_안_걸린다():
    due = [{"date": "2026-12-02", "note": "미래대응기금 예산안 처리 시한 확인"}]
    report = {"news_cards": [{"title": "미래대응기금 통과", "body": ["국회를 통과했어요."]}]}
    assert _lint_followup_missed(due, report) == []


def test_뻔한_낱말만_겹치는_것은_다룬_게_아니다():
    # "확인"·"결론" 같은 말은 아무 기사에나 있다. 이걸로 통과시키면 린트가 무용지물이다.
    due = [{"date": "2026-12-02", "note": "미래대응기금 처리 결과 확인"}]
    report = {"news_cards": [{"body": ["결과를 확인해야 하는 상황이에요."]}]}
    assert _lint_followup_missed(due, report)
