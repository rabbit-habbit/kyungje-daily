"""지표 바의 기준금리가 낡지 않게 막는 교차검증.

같은 사고가 두 번 났다. 둘 다 손으로 갱신하는 상수(POLICY_RATES)를 금통위
뒤에 안 고쳐서 생겼다.

  · 2026-08-27 한은 3.00% 인상 → 상수가 2.50%로 남아 6편이 틀린 값으로 나갔다.
  · 2026-11-26 한은 3.25% 인상 → 상수가 3.00%로 남아 **9편**이 틀린 값으로
    나갔다. 12/8 대표님이 "지표 바만 갱신이 안 된 것 같다"고 찾았다.

두 번째가 더 아픈 이유는 첫 번째 뒤에 가드를 달아뒀는데 안 걸렸다는 것이다.
가드는 전망 문구에서 "현 기준금리 N%"를 찾았고, 그날 모델이 쓴 문장은
"현 3.25% 유지 또는 추가 인상 논의 중"이었다. 뜻은 같고 글자가 달랐다.
**프롬프트가 요청한 적도 없는 표현을 기다리는 가드였다.**

그래서 이제 숫자 필드로 받는다. 아래 문장들은 실제로 나간 전망 줄이다.
판정 방법은 또 바뀌겠지만 이 문장들은 안 바뀐다.
"""
import inspect

from pipeline import fetch_indicators as fi
from pipeline import run as run_mod
from pipeline.run import _adapt_base_rates, _cross_check_rate, _current_from_model

# 실제로 나간 전망 줄 (docs/archive에서 그대로 가져왔다)
OUTLOOK_1208 = {
    "korea": "12/23 금통위 추가 인상 여부 결정, 현 3.25% 유지 또는 추가 인상 논의 중",
    "us": "12/9 FOMC 25bp 인상 유력 (CME FedWatch 95%), 결과 한국시간 12/10 새벽 4시 발표",
}
OUTLOOK_1130 = {
    "korea": "다음 금통위 2027년 1월 예정, 현 기준금리 3.25%, 점도표 중간값 3.50% 상향",
    "us": "12/8~9 FOMC 25bp 인상 (CME 93.5%), 현 기준금리 3.75~4.00%, 2027년 추가 긴축 여부 주목",
}


def test_상수가_낡으면_조사값으로_보정한다():
    assert _cross_check_rate(3.00, 3.25, "", "한국") == 3.25


def test_상수와_같으면_그대로_둔다():
    assert _cross_check_rate(3.25, 3.25, "", "한국") == 3.25


def test_숫자_필드가_본줄이다():
    """문구를 못 읽어도 숫자만 있으면 걸러진다."""
    val, src = _current_from_model(3.25, "읽을 게 없는 문장", "한국")
    assert val == 3.25 and "숫자" in src


def test_문자열로_와도_받는다():
    """모델이 "3.25%"처럼 적어 보내는 날이 있다."""
    assert _current_from_model("3.25%", "", "한국")[0] == 3.25
    assert _current_from_model(" 3.25 ", "", "한국")[0] == 3.25


def test_12_08_표현을_보조_정규식이_잡는다():
    """숫자 필드가 없던 날의 문장. 이걸 못 잡아서 9편이 나갔다."""
    val, src = _current_from_model(None, OUTLOOK_1208["korea"], "한국")
    assert val == 3.25, "현 3.25%를 못 읽으면 같은 사고가 또 난다"
    assert src == "전망 문구"


def test_확률은_금리로_오해하지_않는다():
    """"CME FedWatch 95%"가 금리로 집히면 지면에 95%가 찍힌다."""
    assert _current_from_model(None, OUTLOOK_1208["us"], "미국")[0] is None


def test_전망_숫자를_현재값으로_오해하지_않는다():
    """"2027년 1분기 3.50% 추가 인상"은 전망이다. 오늘 값이 아니다."""
    txt = "11/26 금통위 3.25%로 인상 완료. 다음 회의 미정, 2027년 1분기 3.50% 추가 인상 전망 우세"
    assert _current_from_model(None, txt, "한국")[0] is None


def test_범위로_적히면_상단을_쓴다():
    """미국 목표범위. 한미 금리차를 낼 때 언론이 쓰는 기준이다."""
    assert _current_from_model(None, OUTLOOK_1130["us"], "미국")[0] == 4.00


def test_환각은_상수를_이기지_못한다():
    """0~10% 밖이면 안 믿는다. 안전한 방향은 안 바꾸는 쪽이다."""
    assert _cross_check_rate(3.25, 95.0, "", "한국") == 3.25
    assert _cross_check_rate(3.25, -1.0, "", "한국") == 3.25


def test_아무것도_못_받으면_상수를_지킨다():
    """모르는 값으로 지면을 바꾸지 않는다. 대신 경고로 남는다."""
    assert _cross_check_rate(3.25, None, "", "한국") == 3.25
    assert _cross_check_rate(3.25, None, "12/23 금통위 주목", "한국") == 3.25


def test_불일치는_로그만으로_끝내지_않는다():
    """logger.error는 Actions 로그 수천 줄에 묻힌다. 그게 사고의 절반이었다."""
    src = inspect.getsource(_cross_check_rate)
    assert "::error" in src


def test_상수가_11_26_인상을_반영한다():
    """대표님이 12/8에 찾은 그 값."""
    assert fi.POLICY_RATES["korea"]["value"] == 3.25


def test_금리차는_두_값에서_계산된다():
    out = _adapt_base_rates(
        {"policy_rates": {"korea": {"value": 3.25}, "us": {"value": 4.00}}},
        {"korea_current": 3.25, "us_current": 4.00},
    )
    assert out["kr"] == "3.25%" and out["us"] == "4.00%"
    assert out["spread"] == "-0.75%p"


def test_프롬프트가_숫자로_달라고_말한다():
    """산문에서 긁지 말고 숫자로 받는다. 표현을 기다리는 가드는 또 새어나간다."""
    from pipeline import summarize as sm
    assert "korea_current" in sm.SYSTEM_PROMPT and "us_current" in sm.SYSTEM_PROMPT
    assert "오늘 시행 중인 기준금리를 숫자로" in sm.SYSTEM_PROMPT
    assert "korea_current" in sm.OUTPUT_SCHEMA
    # 모르면 비우라고 해야 지어내지 않는다
    assert "null로 둡니다" in sm.SYSTEM_PROMPT
    assert "null" in sm.NO_SEARCH_GUARD


def test_미국은_목표범위_상단을_쓴다():
    """2026-12-08 대표님이 정했다. 한미 금리차를 언론과 같은 기준으로 내려고.
    12/9 FOMC 25bp 인상으로 목표범위가 4.00~4.25%가 됐고, 상단은 4.25%다."""
    assert fi.POLICY_RATES["us"]["value"] == 4.25
    from pipeline import summarize as sm
    assert "상단" in sm.SYSTEM_PROMPT


def test_오늘_지면의_금리차가_맞는다():
    """한국 3.25% · 미국 4.25% → -1.00%p. 살아 있는 지면에 찍힌 값이다."""
    out = _adapt_base_rates({"policy_rates": fi.POLICY_RATES}, {})
    assert (out["kr"], out["us"], out["spread"]) == ("3.25%", "4.25%", "-1.00%p")


def test_보정하면_금리차도_따라간다():
    """상수가 낡아 보정한 날, 금리차가 옛 상수로 계산되면 지면이 또 어긋난다.

    2026-12-10 새벽에 연준이 올리면 POLICY_RATES["us"]=4.00이 낡는다.
    가드가 지표 바를 4.25%로 고쳐도 금리차가 -0.75%p 그대로면, 12/8에
    대표님이 찾은 것과 **똑같은 모양의 사고**다 - 같은 줄의 두 숫자가
    서로 안 맞는다.
    """
    out = _adapt_base_rates(
        {"policy_rates": {"korea": {"value": 3.25}, "us": {"value": 4.00}}},
        {"korea_current": 3.25, "us_current": 4.25,
         "us": "12/10 FOMC 25bp 인상, 현 4.25%"},
    )
    assert out["us"] == "4.25%", "보정된 값이 지표 바에 안 들어갔다"
    assert out["spread"] == "-1.00%p", f"금리차가 옛 상수로 계산됐다: {out['spread']}"


def test_한국이_보정돼도_금리차가_따라간다():
    # 12/23 금통위에서 또 올리면 이번엔 한국 쪽이 낡는다.
    out = _adapt_base_rates(
        {"policy_rates": {"korea": {"value": 3.25}, "us": {"value": 4.00}}},
        {"korea_current": 3.50, "us_current": 4.00},
    )
    assert out["kr"] == "3.50%"
    assert out["spread"] == "-0.50%p", f"금리차가 옛 상수로 계산됐다: {out['spread']}"
