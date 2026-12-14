"""7대 경제지표 수집.

국내 3개: 환율(USD/KRW), 코스피, 국고채10년
글로벌 4개: S&P500, 다우, WTI, 금(1g 한화)

기준금리는 고정값(POLICY_RATES). 금통위/FOMC 결정 시 손으로 갱신해야 하며,
갱신을 잊으면 run.py의 교차검증이 web_search 값으로 자동 보정하고 경고를 남긴다.
"""
from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional

import requests
import yfinance as yf
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TROY_OZ_TO_GRAM = 31.1034768

# ★ 금통위·FOMC로 기준금리가 바뀌면 여기를 갱신할 것.
#   갱신 누락 사고가 두 번 났다.
#     · 2026-08-27 한은이 3.00%로 인상했으나 이 상수가 2.50%로 남아 8/27~9/3
#       발행본 6편이 틀린 값을 표시했다.
#     · 2026-11-26 한은이 3.25%로 인상했으나 이 상수가 3.00%로 남아 11/26~12/8
#       발행본 **9편**이 틀린 값을 표시했다. 12/8 대표님이 찾았다.
#   두 번 다 같은 모양이다. 같은 화면의 "전망" 줄은 web_search로 매일 새로
#   받아와 맞는 값이었으니, 한 화면에서 두 숫자가 부딪혔다.
#   -> run.py _adapt_base_rates()가 모델이 적어준 현재값과 교차검증해 보정한다.
#   미국은 목표범위의 **상단**을 쓴다 (3.75~4.00%면 4.00). 한 칸에 숫자 하나만
#   들어가는데, 한국 언론이 한미 금리차를 낼 때 상단을 쓰기 때문이다. 2026-12-08
#   대표님이 정했다. 그 전에는 대부분 하단(3.75%)이 나갔고 11/30 하루만 상단
#   (4.00%)이 나가서 지면끼리 어긋났다.
POLICY_RATES = {
    "korea": {"name": "🇰🇷 한국 기준금리", "value": 3.25, "outlook": "동결 전망"},
    "us": {"name": "🇺🇸 미국 기준금리", "value": 4.25, "outlook": "추가 인상 전망"},
}


@dataclass
class Indicator:
    key: str
    name: str
    value: float
    prev: float
    change: float
    change_pct: float
    unit: str
    source: str
    fetched_at: str
    # 값이 실제로 어느 날짜의 것인지. 휴장·데이터 지연 때문에 발행일과 다를 수 있다.
    # 이걸 프롬프트에 넘기지 않아 9/24(추석 연휴 휴장) 브리핑이 9/21자 코스피를
    # "9/24 오전 장중"으로 서술했다. 기본값은 하위 호환용.
    as_of: str = ""

    @property
    def direction(self) -> str:
        if self.change > 0:
            return "up"
        if self.change < 0:
            return "down"
        return "flat"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fetch_yf(ticker: str, name: str, key: str, unit: str) -> Indicator:
    """Fetch last 2 trading-day closes from Yahoo Finance."""
    # period는 넉넉히. 연휴가 끼면 7일 창에 거래일이 2개 미만일 수 있다.
    hist = yf.Ticker(ticker).history(period="1mo", auto_adjust=False)
    hist = hist[hist["Close"].notna()]
    if hist.empty or len(hist) < 2:
        raise RuntimeError(f"Yahoo Finance returned insufficient data for {ticker}")

    # ★ 위치(iloc[-2])가 아니라 날짜로 직전 거래일을 고른다.
    #   장중에 조회하면 마지막 행이 오늘의 미완성 봉인데, 그 앞 행이 항상 어제는
    #   아니었다. 실측(2026-08-11~09-11, 코스피 23거래일): iloc[-2] 방식이
    #   14일은 '이틀 전' 종가를 prev로 잡아 하루 변동이 이틀치로 표시됐다.
    last_ts = hist.index[-1]
    last = float(hist["Close"].iloc[-1])
    earlier = hist[hist.index.date < last_ts.date()]
    if earlier.empty:
        raise RuntimeError(f"{ticker}: 직전 거래일 데이터를 찾지 못했습니다")
    prev_ts = earlier.index[-1]
    prev = float(earlier["Close"].iloc[-1])
    logger.info(
        "  %s: %s %.2f ← 직전 거래일 %s %.2f",
        key, last_ts.date(), last, prev_ts.date(), prev,
    )
    return Indicator(
        key=key,
        name=name,
        value=round(last, 4),
        prev=round(prev, 4),
        change=round(last - prev, 4),
        change_pct=round((last - prev) / prev * 100, 2),
        unit=unit,
        source=f"Yahoo Finance ({ticker})",
        fetched_at=_now_iso(),
        as_of=str(last_ts.date()),
    )


NAVER_FX_URL = (
    "https://m.stock.naver.com/front-api/marketIndex/prices"
    "?category=exchange&reutersCode=FX_USDKRW&page=1"
)


def _fetch_usd_krw_naver() -> Indicator:
    """네이버 금융(하나은행 고시 매매기준율)에서 원·달러를 가져온다.

    야후 KRW=X는 역외 시세라 국내에서 통용되는 값과 벌어진다
    (2026-09-23 기준 야후 1,350.36 vs 네이버 1,366.70). 또 야후는 국내 지수처럼
    거래일이 빠지는 경우가 있다. 네이버는 거래일별 종가를 날짜와 함께 준다.
    """
    r = requests.get(
        NAVER_FX_URL,
        headers={"User-Agent": UA, "Referer": "https://m.stock.naver.com/"},
        timeout=10,
    )
    r.raise_for_status()
    rows = (r.json() or {}).get("result") or []
    if len(rows) < 2:
        raise RuntimeError(f"네이버 환율 응답이 부족합니다 (rows={len(rows)})")

    def _num(v) -> float:
        return float(str(v).replace(",", ""))

    last = _num(rows[0]["closePrice"])
    prev = _num(rows[1]["closePrice"])
    as_of = str(rows[0].get("localTradedAt", ""))[:10]
    if not as_of:
        raise RuntimeError("네이버 환율 응답에 localTradedAt 없음")

    diff = last - prev
    logger.info(
        "  usd_krw(naver): %s %.2f ← 직전 거래일 %s %.2f",
        as_of, last, str(rows[1].get("localTradedAt", ""))[:10], prev,
    )
    return Indicator(
        key="usd_krw",
        name="원/달러 환율",
        value=round(last, 2),
        prev=round(prev, 2),
        change=round(diff, 2),
        change_pct=round(diff / prev * 100, 2),
        unit="원",
        source="네이버 금융 (하나은행 고시 매매기준율)",
        fetched_at=_now_iso(),
        as_of=as_of,
    )


def fetch_usd_krw() -> Indicator:
    """원·달러: 네이버 우선, 실패 시 야후 백업."""
    try:
        return _fetch_usd_krw_naver()
    except Exception as exc:
        logger.warning("네이버 환율 실패(%s) - 야후로 백업합니다", exc)
        ind = _fetch_yf("KRW=X", "원/달러 환율", "usd_krw", "원")
        ind.value = round(ind.value, 2)
        ind.prev = round(ind.prev, 2)
        ind.change = round(ind.change, 2)
        return ind


NAVER_KOSPI_URL = "https://m.stock.naver.com/api/index/KOSPI/basic"


def _fetch_kospi_naver() -> Indicator:
    """네이버 금융에서 코스피 당일 값을 가져온다.

    야후(^KS11)는 국내 지수 데이터가 늦고 빠진다. 실측(2026-09-24 10:01):
    9/22 봉이 아예 없고 9/23 봉은 아직 올라오지 않아 9/21이 최신이었다.
    그 결과 사흘 지난 값이 당일 값처럼 브리핑에 실렸다.
    네이버는 localTradedAt으로 거래일을 명시해 주므로 기준일도 정확해진다.
    """
    r = requests.get(
        NAVER_KOSPI_URL,
        headers={"User-Agent": UA, "Referer": "https://m.stock.naver.com/"},
        timeout=10,
    )
    r.raise_for_status()
    d = r.json()

    last = float(str(d["closePrice"]).replace(",", ""))
    diff = abs(float(str(d["compareToPreviousClosePrice"]).replace(",", "")))
    ratio = float(str(d.get("fluctuationsRatio", "0")).replace(",", ""))
    if ratio < 0:
        diff = -diff
    elif ratio == 0:
        diff = 0.0
    prev = last - diff
    as_of = str(d.get("localTradedAt", ""))[:10]
    if not as_of:
        raise RuntimeError("네이버 응답에 localTradedAt 없음")

    logger.info(
        "  kospi(naver): %s %.2f ← 직전 거래일 %.2f (%s)",
        as_of, last, prev, d.get("marketStatus", "?"),
    )
    return Indicator(
        key="kospi",
        name="코스피",
        value=round(last, 4),
        prev=round(prev, 4),
        change=round(diff, 4),
        change_pct=round(ratio, 2),
        unit="p",
        source="네이버 금융 (KOSPI)",
        fetched_at=_now_iso(),
        as_of=as_of,
    )


def fetch_kospi() -> Indicator:
    """코스피: 네이버 우선, 실패 시 야후 백업."""
    try:
        return _fetch_kospi_naver()
    except Exception as exc:
        logger.warning("네이버 코스피 실패(%s) - 야후로 백업합니다", exc)
        return _fetch_yf("^KS11", "코스피", "kospi", "p")


def fetch_sp500() -> Indicator:
    return _fetch_yf("^GSPC", "S&P 500", "sp500", "p")


def fetch_dow() -> Indicator:
    return _fetch_yf("^DJI", "다우존스", "dow", "p")


def fetch_wti() -> Indicator:
    ind = _fetch_yf("CL=F", "WTI 원유", "wti", "$/배럴")
    ind.value = round(ind.value, 2)
    ind.prev = round(ind.prev, 2)
    ind.change = round(ind.change, 2)
    return ind


def fetch_gold_krw_per_gram(usd_krw_last: float, usd_krw_prev: float) -> Indicator:
    """KRW/g 환산 금 가격.

    중요: prev 금 USD 가격에는 prev USDKRW를 적용해야 환율 변동을 이중 계상하지 않음.
    (오늘 환율로 어제 금 가격 환산하면 환율 변동이 금 변동에 잘못 섞임)
    """
    base = _fetch_yf("GC=F", "금 (1g 한화)", "gold_krw_g", "원/g")
    last_krw_g = base.value * usd_krw_last / TROY_OZ_TO_GRAM
    prev_krw_g = base.prev * usd_krw_prev / TROY_OZ_TO_GRAM
    return Indicator(
        key="gold_krw_g",
        name="금 (1g 한화)",
        value=round(last_krw_g, 0),
        prev=round(prev_krw_g, 0),
        change=round(last_krw_g - prev_krw_g, 0),
        change_pct=round((last_krw_g - prev_krw_g) / prev_krw_g * 100, 2),
        unit="원/g",
        source="Yahoo Finance (GC=F) × USDKRW (last/prev 각각 적용)",
        fetched_at=_now_iso(),
    )


def _parse_te_yield(html: str) -> Optional[tuple[float, float]]:
    """Parse the country bond yield's Actual + Previous from tradingeconomics.

    한국 국채 10년 페이지 (`/south-korea/government-bond-yield`)는 다음 테이블들을 포함:
      table #0 'Bonds | Yield ...'     → "South Korea 10Y 4.24" (메인 yield + 변동)
      table #1 'Related | Last | ...'  → CPI, Interest Rate 등 다른 지표 (X)
      table #2 ' | Actual | Previous'  → 메인 10년물 yield Actual/Previous

    우선순위: 'actual'+'previous' 헤더 테이블 → 'South Korea 10Y' 행 fallback.
    """
    soup = BeautifulSoup(html, "html.parser")

    # 1순위: Actual + Previous 헤더 (10Y 메인 테이블)
    for table in soup.find_all("table"):
        headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]
        if "actual" in headers and "previous" in headers:
            a_idx = headers.index("actual")
            p_idx = headers.index("previous")
            for tr in table.find_all("tr"):
                cells = [td.get_text(strip=True) for td in tr.find_all("td")]
                if len(cells) <= max(a_idx, p_idx):
                    continue
                try:
                    actual = float(cells[a_idx].replace(",", ""))
                    prev = float(cells[p_idx].replace(",", ""))
                    return actual, prev
                except (ValueError, IndexError):
                    continue

    # 2순위: "South Korea 10Y" 라벨이 있는 행 (Previous 없으면 actual=prev)
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            if len(cells) >= 2 and "korea" in cells[0].lower() and "10y" in cells[0].lower():
                try:
                    val = float(cells[1].replace(",", ""))
                    return val, val
                except (ValueError, IndexError):
                    continue
    return None


def _parse_te_day_change(html: str) -> Optional[float]:
    """채권 표의 'Day' 칸에서 하루 변동(%p)을 읽는다.

    Actual과 Previous가 같은 값으로 나오는 아침이 있다. 그쪽 숫자가 아직
    당일로 안 넘어간 것인데, 그대로 빼면 변동이 0.000%p가 되고 지면에는
    화살표 없는 검정 "― 0.000%p"가 나간다. 139편 중 18편이 그렇게 나갔고
    그중 12편은 값이 실제로 움직인 날이었다 (11/24 +0.010, 12/4 +0.040,
    12/14 -0.030). 금액은 맞고 변동폭만 틀리는 사고라 눈에 잘 안 띈다.

    같은 페이지 위쪽 채권 표에는 하루 변동이 따로 적혀 있다:
        South Korea 10Y | 3.62 | | -0.026% | ...
    칸 위치는 헤더(day)로 찾는다. 자리로 세면 표가 한 칸만 바뀌어도 엉뚱한
    값을 읽는데, 그건 0.000보다 나쁘다.
    """
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]
        if "day" not in headers:
            continue
        d_idx = headers.index("day")
        for tr in table.find_all("tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            if len(cells) <= d_idx:
                continue
            if "korea" not in cells[0].lower() or "10y" not in cells[0].lower():
                continue
            try:
                return float(cells[d_idx].replace("%", "").replace(",", "").strip())
            except ValueError:
                continue
    return None


def fetch_kr_10y() -> Indicator:
    """한국 10년물 국고채 금리 — tradingeconomics 스크래핑.

    실패 시 yfinance 백업 시도 (^TNX 한국 버전은 없으므로 raise).
    """
    url = "https://tradingeconomics.com/south-korea/government-bond-yield"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=10)
        r.raise_for_status()
        parsed = _parse_te_yield(r.text)
        if parsed is None:
            raise RuntimeError("Could not locate yield row in tradingeconomics HTML")
        last, prev = parsed
        if last == prev:
            # 변동을 못 받은 아침이다. 0.000%p로 내보내기 전에 하루 변동 칸을
            # 한 번 더 본다. 그것도 없으면 그때만 진짜 보합으로 둔다.
            day = _parse_te_day_change(r.text)
            if day:
                prev = round(last - day, 3)
                logger.info(
                    "국고채10년: Actual/Previous가 %s로 같아 하루 변동 칸을 썼다 (%+.3f%%p)",
                    last, day)
            else:
                logger.warning(
                    "국고채10년: 변동을 못 구해 0.000%%p로 나간다 (Actual=Previous=%s). "
                    "진짜 보합이 아닐 수 있다", last)
        return Indicator(
            key="kr_10y",
            name="국고채 10년",
            value=round(last, 3),
            prev=round(prev, 3),
            change=round(last - prev, 3),
            change_pct=round((last - prev) / prev * 100, 2),
            unit="%",
            source="tradingeconomics.com",
            fetched_at=_now_iso(),
        )
    except Exception as exc:
        logger.warning("국고채10년 수집 실패: %s — 백업 소스 시도", exc)
        # 백업: investing.com (구조 다르므로 별도 파서 필요)
        raise


def fetch_all() -> dict:
    """Fetch all indicators. Each one is attempted independently — failures are reported per-key."""
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}

    def attempt(key: str, fn):
        try:
            ind = fn()
            results[key] = asdict(ind) | {"direction": ind.direction}
            logger.info("✓ %s: %s %s (Δ%+g %s)", key, ind.value, ind.unit, ind.change, ind.unit)
        except Exception as exc:
            errors[key] = str(exc)
            logger.error("✗ %s 실패: %s", key, exc)

    attempt("usd_krw", fetch_usd_krw)
    attempt("kospi", fetch_kospi)
    attempt("kr_10y", fetch_kr_10y)
    attempt("sp500", fetch_sp500)
    attempt("dow", fetch_dow)
    attempt("wti", fetch_wti)

    # 금은 환율에 의존 — last와 prev에 각각 그날 환율 적용
    if "usd_krw" in results:
        try:
            ind = fetch_gold_krw_per_gram(
                usd_krw_last=results["usd_krw"]["value"],
                usd_krw_prev=results["usd_krw"]["prev"],
            )
            results["gold_krw_g"] = asdict(ind) | {"direction": ind.direction}
            logger.info("✓ gold_krw_g: %s 원/g (Δ%+g)", ind.value, ind.change)
        except Exception as exc:
            errors["gold_krw_g"] = str(exc)
            logger.error("✗ gold_krw_g 실패: %s", exc)
    else:
        errors["gold_krw_g"] = "환율(usd_krw) 수집 실패로 인한 의존성 차단"

    return {
        "indicators": results,
        "policy_rates": POLICY_RATES,
        "errors": errors,
        "fetched_at": _now_iso(),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    data = fetch_all()
    print(json.dumps(data, ensure_ascii=False, indent=2))
    if data["errors"]:
        sys.exit(1)
