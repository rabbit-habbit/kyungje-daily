"""재탕 카드를 실물 소재로 갈아끼우기.

2026-12-15 대표님: "이 경고가 뜨면 내 허락 없이 카드를 바꿔야 되는 것
같은데? 손경제 중에 버린 아이템이나 아니면 오늘 기사 검색해서 요약해주면
되잖아. 관련성 있는 경제 기사로 지어내면 안 되고."

그 전까지 이 지적은 경고만 띄웠다. 이유가 "모델에게 돌려주면 없는 뉴스를
지어낸다"였는데, 지어낸 까닭은 쥐여줄 실물이 없어서였다. 손경제 꼭지 전체와
web_search를 같이 주면 지어낼 이유가 없다.

여기서 지키는 것은 하나다 - **못 바꾸는 것보다 지어내는 게 나쁘다.**
바꾼 카드가 검사를 통과 못 하면 원래 카드(중복인 채로)를 그대로 둔다.
"""
import pipeline.run as R

DUP = "🏦 가계부채 비율 80%대…반도체 덕이지 내 빚이 줄어서가 아니에요"
YDAY = "📉 가계부채 비율 10년 만에 최저…반도체 덕이지 내 빚이 줄어서가 아니에요"
PREV = [("2026-12-14", [YDAY])]


def _card(title, body="본문입니다.", why="이유입니다.", sources=None):
    return {"title": title, "body": [body], "why_for_workers": why,
            "key_numbers": [], "sources": sources if sources is not None else []}


def _rd(*titles):
    return {"news_cards": [_card(t) for t in titles]}


def _patch(monkeypatch, result):
    calls = []
    def fake(**kw):
        calls.append(kw)
        return result() if callable(result) else result
    monkeypatch.setattr(R.sm, "replace_card", fake)
    return calls


def _swap(rd, monkeypatch, result):
    calls = _patch(monkeypatch, result)
    R._swap_copied_cards(rd, PREV, None, {"segments": []}, "2026-12-15")
    return calls


def test_갈아끼운다(monkeypatch):
    rd = _rd("🥬 엘니뇨 장바구니 물가", DUP)
    new = _card("👷 정년 65세 연장, 노사 모두 반발",
                sources=[{"name": "연합", "url": "https://www.yna.co.kr/view/AKR123"}])
    _swap(rd, monkeypatch, new)
    assert rd["news_cards"][1]["title"].startswith("👷")


def test_못_찾으면_원래_카드를_둔다(monkeypatch):
    """중복인 채로 나가는 건 나쁘지만, 지어낸 뉴스보다는 낫다."""
    rd = _rd("🥬 엘니뇨 장바구니 물가", DUP)
    _swap(rd, monkeypatch, None)
    assert rd["news_cards"][1]["title"] == DUP


def test_가짜_출처면_버린다(monkeypatch):
    """프롬프트의 '지어내지 마세요'는 부탁이다. 검사는 코드가 한다."""
    rd = _rd("🥬 엘니뇨 장바구니 물가", DUP)
    fake = _card("👷 정년 65세 연장", sources=[{"name": "연합", "url": "기사-주소"}])
    _swap(rd, monkeypatch, fake)
    assert rd["news_cards"][1]["title"] == DUP


def test_본문이_비면_버린다(monkeypatch):
    rd = _rd("🥬 엘니뇨 장바구니 물가", DUP)
    empty = {"title": "👷 정년 65세", "body": [], "why_for_workers": "x", "sources": []}
    _swap(rd, monkeypatch, empty)
    assert rd["news_cards"][1]["title"] == DUP


def test_바꾼_카드도_재탕이면_버린다(monkeypatch):
    """어제 지면을 또 베껴오면 말짱 도루묵이다."""
    rd = _rd("🥬 엘니뇨 장바구니 물가", DUP)
    again = _card("💰 가계부채 비율 반도체 덕이지 내 빚이 줄어서가 아니죠")
    _swap(rd, monkeypatch, again)
    assert rd["news_cards"][1]["title"] == DUP


def test_이틀째_경고는_안_바꾼다(monkeypatch):
    """낱말 2~3개는 유가·환율처럼 분야만 같은 쌍이다. 바꾸면 안 된다."""
    rd = _rd("⛽ WTI 92달러, 사우디 감산 연장에 또 올랐어요")
    calls = _swap(rd, monkeypatch,
                  [("2026-09-07", ["🛢️ WTI 90달러 돌파…유가 고공행진"])])
    assert calls == []


def test_하루_두_장까지만(monkeypatch):
    assert R._SWAP_MAX == 2


def test_교열보다_먼저_부른다():
    """뒤에 부르면 새로 들어온 카드만 교열을 못 받아 혼자 거칠게 나간다."""
    import io
    src = io.open("pipeline/run.py", encoding="utf-8").read()
    assert src.index("_swap_copied_cards(") < src.index("groups = _writing_lints()")


def test_링크를_열어보지는_않는다():
    """언론사는 봇을 403으로 막는 곳이 많다. 열어보기로 거르면 멀쩡한
    기사를 버린다. 형식만 본다."""
    assert R._looks_made_up(
        _card("x", sources=[{"name": "연합", "url": "https://www.yna.co.kr/a"}])) == ""


# ── 손경제 꼭지는 오늘 + 어제까지만 ──────────────────────────────────
#
# 2026-12-15 대표님: "너무 옛날 손경제는 하면 안 되지. 당일에 버린 거
# 아니면 전날 버린 것까지는 괜찮을 것 같은데 그 이상 뒤로 가면 안 될 것
# 같아."
#
# 프롬프트로 막지 않고 코드가 안 넘긴다. 넘겨놓고 "쓰지 마세요"라고 적으면
# 언젠가 쓴다. 안 보내면 못 쓴다.

class _Ep:
    def __init__(self, title, pub, guid):
        self.title, self.pub_date, self.guid = title, pub, guid
        self.description = f"{title} 꼭지 내용"
        self.description_html = ""
        self.audio_url = None
        self.source_feed = ""
        self.fetched_at = ""


def _feed(monkeypatch, eps):
    monkeypatch.setattr(R.fetch_rss, "fetch_recent_episodes", lambda n=5: eps)


def test_어제_방송분까지_넘긴다(monkeypatch):
    _feed(monkeypatch, [
        _Ep("12/15 방송", "Tue, 15 Dec 2026 01:00:00 +0900", "g15"),
        _Ep("12/14 방송", "Mon, 14 Dec 2026 01:00:00 +0900", "g14"),
    ])
    out = R._episodes_for_swap({"guid": "g15", "description": "오늘 꼭지"}, "2026-12-15")
    assert [lb for lb, _ in out] == ["오늘", "어제"]
    assert out[1][1]["title"] == "12/14 방송"


def test_그저께_이전은_안_넘긴다(monkeypatch):
    """사흘 전 방송을 오늘 카드로 내면 그건 뉴스가 아니다."""
    _feed(monkeypatch, [
        _Ep("12/15 방송", "Tue, 15 Dec 2026 01:00:00 +0900", "g15"),
        _Ep("12/11 방송", "Fri, 11 Dec 2026 01:00:00 +0900", "g11"),
    ])
    out = R._episodes_for_swap({"guid": "g15", "description": "오늘 꼭지"}, "2026-12-15")
    assert [lb for lb, _ in out] == ["오늘"]


def test_어제_것을_못_가져와도_발행은_간다(monkeypatch):
    def boom(n=5): raise RuntimeError("RSS 죽음")
    monkeypatch.setattr(R.fetch_rss, "fetch_recent_episodes", boom)
    out = R._episodes_for_swap({"guid": "g15", "description": "오늘 꼭지"}, "2026-12-15")
    assert [lb for lb, _ in out] == ["오늘"]


def test_프롬프트도_오래된_건_막는다():
    """코드가 1차 방어, 프롬프트가 2차다. 모델이 기억으로 끌어올 수 있다."""
    import io
    src = io.open("pipeline/summarize.py", encoding="utf-8").read()
    assert "그저께 이전 방송은 애초에" in src
    assert "기억나는 것을 끌어오지 마세요" in src


def test_꼭지는_description에서_읽는다():
    """Episode에 segments 같은 구조는 없다. 처음엔 그걸 찾다가 늘 빈손이었다."""
    import io
    src = io.open("pipeline/summarize.py", encoding="utf-8").read()
    i = src.index("def replace_card")
    assert '"segments"' not in src[i:]


# ── 출처가 본문을 뒷받침하는가 ────────────────────────────────────
#
# 2026-12-15, 교체 패스가 처음 뽑은 카드(수입물가 -4.1%)에 **반도체 수출
# 기사**가 출처로 달렸다. 주소는 멀쩡했고 200도 떴다. 주소 꼴만 보던 검사는
# 그대로 통과시켰다. 발행 직전에 사람이 기사를 열어보고서야 알았다.
#
# 실측: 진짜 출처 세 곳(한국경제·디지털타임스·서울파이낸스)은 카드 숫자
# 4.1·151.04·4.3·17.0을 담고 있었고, 무관한 기사는 하나도 없었다.

CARD_N = {"title": "🛢️ 수입물가 두 달째 내렸다", "body": ["x"], "why_for_workers": "x",
          "key_numbers": [{"label": "수입물가", "value": "-4.1%"},
                          {"label": "지수", "value": "151.04"}],
          "sources": [{"name": "한국경제", "url": "https://www.hankyung.com/a"}]}


def _page(monkeypatch, text):
    monkeypatch.setattr(R, "_page_text", lambda u: text() if callable(text) else text)


def test_출처가_숫자를_담고_있으면_통과(monkeypatch):
    _page(monkeypatch, "한국은행 11월 수입물가지수는 151.04로 " + "본문 " * 200)
    assert R._source_backs_card(CARD_N) == ""


def test_엉뚱한_기사면_버린다(monkeypatch):
    """그날 실제로 달렸던 반도체 수출 기사 자리."""
    _page(monkeypatch, "반도체 수출이 절반을 넘었다 " + "본문 " * 200)
    assert "하나도 없다" in R._source_backs_card(CARD_N)


def test_못_읽으면_벌하지_않는다(monkeypatch):
    """언론사는 봇을 막는 곳이 많다. 못 읽었다고 멀쩡한 카드를 버리면
    그날 지면이 한 장 빈다. 거짓 경고보다 거짓 폐기가 비싸다."""
    def boom(u): raise RuntimeError("403")
    monkeypatch.setattr(R, "_page_text", boom)
    assert R._source_backs_card(CARD_N) == ""


def test_본문이_짧으면_판단하지_않는다(monkeypatch):
    """JS로 본문을 그리는 사이트는 껍데기만 온다."""
    _page(monkeypatch, "로딩 중")
    assert R._source_backs_card(CARD_N) == ""


def test_숫자가_없으면_판단하지_않는다(monkeypatch):
    _page(monkeypatch, "아무 말 " * 300)
    assert R._source_backs_card({"key_numbers": [], "sources": CARD_N["sources"]}) == ""


def test_짧은_수는_안_센다():
    """'5%'는 아무 기사에나 있다. 세 자리 이상만 근거로 쓴다."""
    assert R._SRC_MIN_DIGITS == 3


def test_교체_때_출처까지_본다():
    import inspect
    assert "_source_backs_card" in inspect.getsource(R._swap_copied_cards)
