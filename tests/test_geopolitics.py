"""지정학 충격을 싣는 규칙.

2026-12-28 미국이 쿠바 아바나를 공습했다. 국내 보도는 12/28 밤 9시 반부터
나왔는데 12/29·12/30 지면 어디에도 없었다. 파이프라인 로그를 보면 **후보로
올라온 적조차 없다.** 손경제가 안 다뤘고, 웹 발굴 카테고리에 지정학이라는
칸이 아예 없었다. 12/29 1번 카드는 코스피 반등을 배당락 하나로만 설명했는데
전날 밤 공습이 있었다.

대표님: "쿠바 전쟁은 꼭 다뤄야 하는데", "이번처럼 의미있는거만 다루고 싶은데",
"매일 다루는게 아니라 이슈있을때 한번만 다루고 싶어".

그래서 조건이 둘이다. **숫자가 움직인 날만**, 그리고 **한 사건은 한 번만**.
둘 중 하나라도 빠지면 매일 전쟁이 한 칸을 먹거나(연재), 아무것도 안 걸린다
(12/29·12/30이 그랬다).
"""
import inspect

from pipeline import summarize as sm


# 규칙 본문은 SYSTEM_PROMPT 상수에, 데이터 주입은 _build_user_prompt에 있다.
RULES = sm.SYSTEM_PROMPT
SRC = inspect.getsource(sm._build_user_prompt)


# ── 자리가 생겼는가 ───────────────────────────────────────────────
def test_카테고리에_지정학_칸이_있다():
    """이게 없어서 12/29·12/30에 후보로도 안 올라왔다."""
    assert "지정학 충격" in RULES


def test_우선순위에도_올라가_있다():
    assert "지정학 충격(조건 통과 시)" in RULES


def test_STEP_2_1이_있다():
    assert "STEP 2-1" in RULES


def test_왜_생긴_규칙인지_적혀_있다():
    """규칙만 있고 사고가 없으면 다음 사람이 되돌린다."""
    assert "쿠바" in RULES and "12/29" in RULES


# ── 의미 있는 것만 (숫자 관문) ────────────────────────────────────
def test_숫자가_움직여야_싣는다():
    assert "숫자가 실제로 움직였다" in RULES
    assert "국제유가" in RULES and "공급망" in RULES


def test_숫자를_못_찾으면_버린다():
    """지어내지 않게. 기사에 적힌 수치가 없으면 싣지 않는다."""
    assert "못 찾으면 싣지 않습니다" in RULES


def test_분위기만_있는_날은_안_싣는다():
    assert "긴장 고조" in RULES and "새 뉴스가 아닙니다" in RULES


def test_전황_이야기는_안_쓴다():
    """경제 브리핑이다. 사건은 한 문장, 나머지는 지갑 이야기."""
    assert "사상자" in RULES
    assert "한 문장" in RULES


def test_유가_카드와_따로_세우지_않는다():
    assert "한 장에 합칩니다" in RULES


# ── 한 번만 ──────────────────────────────────────────────────────
def test_한_사건은_한_번만():
    assert "한 사건은 한 번만" in RULES
    assert "이슈있을때 한번만" in RULES


def test_후속과_확전은_같은_사건이다():
    assert "후속·확전·협상" in RULES
    assert "후속·확전·협상" in SRC  # 2주 목록 안내문에도 같은 말로 적는다


def test_새_국면도_사흘_안에는_못_싣는다():
    assert "사흘 안에는 싣지 않습니다" in RULES


def test_연재가_되면_안_된다는_이유가_적혀_있다():
    """자리는 다섯 칸뿐이다. 전쟁이 매일 먹으면 금리 뉴스가 밀린다."""
    assert "연재가 되면 안 됩니다" in RULES


# ── 판단 근거를 실제로 쥐여주는가 ─────────────────────────────────
def test_이미_다룬_사건_목록을_2주치로_준다():
    """전쟁은 몇 주를 끈다. 사흘치만 보면 '이미 다뤘다'를 알 수 없다."""
    assert "recent_news_titles(days=14)" in SRC
    assert "[이미 다룬 사건 - 최근 2주 지면 제목]" in SRC


def test_사흘치_재탕_목록은_그대로_둔다():
    """재탕 린트가 쓰는 입력이라 건드리면 임계값 보정이 깨진다."""
    assert "prev_news = recent_news_titles()" in SRC


def test_두_목록이_프롬프트에_모두_들어간다():
    assert "{prev_news_text}{geo_seen_text}" in SRC
