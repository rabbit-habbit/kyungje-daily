"""국고채 10년 변동폭이 0.000%p로 나가는 사고.

대표님: "가끔 이렇게 검정색으로 뜨는 국고채 10년 같은건 뭐야?"

지면에서 검정색은 "변동 없음"이라는 뜻이다. 그런데 2026-12-14 지면은
3.65% ― 0.000%p로 나갔고, 직전 발행일(12/11)은 3.68%였다. 보합이 아니었다.

국고채만 tradingeconomics를 긁는다. 그 페이지의 Actual/Previous 두 칸이
아침에는 같은 값일 때가 있고, 그대로 빼면 0이 된다. 과거 139편 중 18편이
0.000%p로 나갔고 그중 12편은 값이 실제로 움직인 날이었다. 금액은 맞고
변동폭만 틀려서 눈에 잘 안 띈다.

같은 페이지 위쪽 채권 표에 하루 변동이 따로 적혀 있다. 두 칸이 같을 때는
그걸 쓴다. 그것도 없을 때만 진짜 보합으로 둔다.
"""
import pipeline.fetch_indicators as fi

# tradingeconomics 페이지에서 쓰는 두 표만 추린 것. 2026-12-14 아침 모양이다.
# 위 표(Day 칸 있음)와 아래 표(Actual/Previous)의 순서까지 실제와 같게 둔다.
HTML = """
<table>
  <tr><th>Bonds</th><th>Yield</th><th></th><th>Day</th><th>Month</th>
      <th>Year</th><th>Date</th></tr>
  <tr><td>South Korea 3Y</td><td>3.55</td><td></td><td>-0.011%</td>
      <td>-0.193%</td><td>0.466%</td><td>Dec/14</td></tr>
  <tr><td>South Korea 10Y</td><td>3.65</td><td></td><td>-0.026%</td>
      <td>-0.363%</td><td>0.244%</td><td>Dec/14</td></tr>
</table>
<table>
  <tr><th></th><th>Actual</th><th>Previous</th><th>Highest</th><th>Lowest</th>
      <th>Dates</th><th>Unit</th><th>Frequency</th></tr>
  <tr><td></td><td>3.65</td><td>3.65</td><td>7.91</td><td>1.17</td>
      <td>2000 - 2026</td><td>percent</td><td>Daily</td></tr>
</table>
"""

# 같은 페이지인데 Day 칸이 없는 경우. 그때는 손들고 0으로 둔다.
HTML_NO_DAY = HTML.split("<table>\n  <tr><th></th><th>Actual</th>")[0].replace(
    "<th>Day</th>", "<th>Week</th>"
) + "<table>\n  <tr><th></th><th>Actual</th>" + HTML.split(
    "<table>\n  <tr><th></th><th>Actual</th>")[1]


def test_두_칸이_같으면_하루_변동_칸을_쓴다():
    """12/14 아침 그대로. 0.000이 아니라 -0.026%p가 나와야 한다."""
    assert fi._parse_te_yield(HTML) == (3.65, 3.65)
    assert fi._parse_te_day_change(HTML) == -0.026


def test_하루_변동은_자리가_아니라_헤더로_찾는다():
    """자리로 세면 표가 한 칸만 바뀌어도 엉뚱한 값을 읽는다. 0.000보다 나쁘다."""
    옮긴표 = HTML.replace(
        "<th>Bonds</th><th>Yield</th><th></th><th>Day</th>",
        "<th>Bonds</th><th>Yield</th><th>Day</th><th></th>",
    ).replace(
        "<td>South Korea 10Y</td><td>3.65</td><td></td><td>-0.026%</td>",
        "<td>South Korea 10Y</td><td>3.65</td><td>-0.026%</td><td></td>",
    )
    assert fi._parse_te_day_change(옮긴표) == -0.026


def test_10년물만_읽는다():
    """같은 표에 3Y·20Y·30Y가 같이 있다. 그중 하나를 집으면 매일 틀린다."""
    assert fi._parse_te_day_change(HTML) != -0.011   # 3Y 값


def test_하루_변동_칸이_없으면_진짜_보합으로_둔다():
    """없는 값을 지어내지 않는다. 0.000으로 두고 로그에 남긴다."""
    assert fi._parse_te_day_change(HTML_NO_DAY) is None


def test_두_칸이_다르면_그대로_쓴다():
    """정상인 날까지 하루 변동 칸으로 덮어쓰면 안 된다."""
    정상 = HTML.replace("<td>3.65</td><td>3.65</td>", "<td>3.62</td><td>3.65</td>")
    assert fi._parse_te_yield(정상) == (3.62, 3.65)


def test_보정하면_지면이_파란색이_된다(monkeypatch):
    """끝까지 본다. 0.000 ― 검정이 아니라 -0.026 ▼ 파랑으로 나가야 한다."""
    class FakeResp:
        text = HTML
        def raise_for_status(self): pass

    monkeypatch.setattr(fi.requests, "get", lambda *a, **k: FakeResp())
    ind = fi.fetch_kr_10y()
    assert ind.value == 3.65
    assert ind.change == -0.026
    assert ind.direction == "down"


def test_하루_변동이_없는_날은_검정으로_남는다(monkeypatch):
    class FakeResp:
        text = HTML_NO_DAY
        def raise_for_status(self): pass

    monkeypatch.setattr(fi.requests, "get", lambda *a, **k: FakeResp())
    ind = fi.fetch_kr_10y()
    assert ind.change == 0.0
    assert ind.direction == "flat"
