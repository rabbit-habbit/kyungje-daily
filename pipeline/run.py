"""손경제 Daily Brief 오케스트레이터.

흐름:
  1) MBC RSS — 오늘 손경제 에피소드
  2) 경제지표 7개 — 환율/코스피/국고채/S&P/다우/WTI/금
  3) Claude API 통합 호출 — news 5개 + insight + explainer + rabbithat_ideas + policy_outlook
  4) 데이터 모델을 new spec(indicators.global/base_rates 등)으로 정리해 보고서 데이터 조립
  5) HTML 렌더 — full(latest.html, index.html) + share(share.html) + 일자별 archive
  6) (옵션 --push) git commit + push
  7) (옵션 --notify) 카카오톡 알림
"""
from __future__ import annotations

import argparse
import copy
import itertools
import json
import urllib.request
import html as html_mod
import logging
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, is_dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import build_inline, fetch_indicators, fetch_rss, notify_kakao, products, render_report  # noqa: E402
from pipeline import followups as fu  # noqa: E402
from pipeline import picks as pk  # noqa: E402
from pipeline import summarize as sm  # noqa: E402

load_dotenv(override=True)
logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
WEEKDAYS_KR = ["월", "화", "수", "목", "금", "토", "일"]

DOMESTIC_KEYS = ["usd_krw", "kospi", "kr_10y"]
WORLD_KEYS = ["sp500", "dow", "wti", "gold_krw_g"]

# ★ 공개 Pages는 2026-08-19에 닫혔다. 이 주소로는 아무것도 서빙되지 않는다
#   (지금 열면 404). 남겨둔 이유는 하나뿐이다 - build_inline()에 상대경로
#   해석용 기준 주소가 필요한데, 실제로 변환 결과에 이 주소가 남지는 않는다
#   (발행물 docs/ 전체에 github.io 참조 0건). 구독자에게 가는 링크는
#   워커의 서명 URL이다 (signed_link.signed_brief_url).
#   2026-12-01: 이 상수를 쓰던 _archive_urls()는 호출처가 없어 지웠고,
#   매일 실패하던 Deploy Pages 워크플로도 껐다.
PAGES_BASE = "https://rabbit-habbit.github.io/kyungje-daily"


# ── 시간 / 표시 ─────────────────────────────────────────────────────


def _kst_now() -> datetime:
    return datetime.now(KST)


def _date_kr(dt: datetime) -> str:
    return f"{dt.year}년 {dt.month}월 {dt.day}일 {WEEKDAYS_KR[dt.weekday()]}요일"


# ── 숫자 포매팅 (fetch_indicators 출력 → 표시용) ──────────────────


def _fmt_value(value, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "원":
        return f"{value:,.2f}"
    if unit == "p":
        return f"{value:,.2f}"
    if unit == "%":
        return f"{value:.2f}%"
    if unit == "$/배럴":
        return f"${value:,.2f}"
    if unit == "원/g":
        return f"{value:,.0f}원"
    return f"{value:,}"


def _fmt_change_display(ind: dict) -> str:
    """'▲ 9.43 (+0.63%)' / '▼ 0.050%p' 형태."""
    direction = ind.get("direction", "flat")
    arrow = "▲" if direction == "up" else "▼" if direction == "down" else "―"
    unit = ind.get("unit", "")
    chg = abs(ind.get("change", 0))
    if unit == "%":
        return f"{arrow} {chg:.3f}%p"
    if unit == "원":
        chg_str = f"{chg:,.2f}"
    elif unit == "p":
        chg_str = f"{chg:,.2f}"
    elif unit == "$/배럴":
        chg_str = f"${chg:,.2f}"
    elif unit == "원/g":
        chg_str = f"{chg:,.0f}원"
    else:
        chg_str = f"{chg:,}"
    pct = ind.get("change_pct")
    if pct is None:
        return f"{arrow} {chg_str}"
    sign = "+" if pct > 0 else ""
    return f"{arrow} {chg_str} ({sign}{pct:.2f}%)"


# ── 데이터 모델 변환: fetch_indicators 결과 → new spec ──────────────


# 짧은 라벨 (UI 좁은 column 대응)
INDICATOR_LABEL = {
    "usd_krw": "환율 (KRW/USD)",
    "kospi": "코스피",
    "kr_10y": "국고채 10년",
    "sp500": "S&P 500",
    "dow": "다우",
    "wti": "WTI",
    "gold_krw_g": "금/g",
}


def _adapt_indicator(key: str, ind: dict) -> dict:
    return {
        "label": INDICATOR_LABEL.get(key, ind.get("name", key)),
        "display": _fmt_value(ind.get("value"), ind.get("unit", "")),
        "change_display": _fmt_change_display(ind),
        "direction": ind.get("direction", "flat"),
    }


def _adapt_indicators_block(ind_data: dict) -> dict:
    """fetch_indicators 결과 → {domestic: [...], global: [...]}."""
    inds = ind_data.get("indicators", {})
    return {
        "domestic": [_adapt_indicator(k, inds[k]) for k in DOMESTIC_KEYS if k in inds],
        "global": [_adapt_indicator(k, inds[k]) for k in WORLD_KEYS if k in inds],
    }


# "현 기준금리 3.00%" / "현재 3.25%" / "현 기준금리 3.50~3.75%" 에서 현재 금리를 뽑는다.
# 범위로 적히면(미국 목표범위) 상단을 쓴다.
#
# "기준금리"를 필수로 요구했던 게 2026-11-26 사고를 못 막은 이유다. 그날
# 모델이 쓴 문장은 "현 3.25% 유지 또는 추가 인상 논의 중"이었다. 뜻은 같은데
# 글자가 달라서 지나갔다. 프롬프트는 그 표현을 요구한 적이 없었으니, 애초에
# 안 걸릴 수도 있는 가드였다. 이제 숫자 필드가 본줄이고 이건 보조다.
_CUR_RATE_RE = re.compile(
    r"(?:현재|현)\s*(?:기준금리\s*)?([0-9]+(?:\.[0-9]+)?)\s*"
    r"(?:~\s*([0-9]+(?:\.[0-9]+)?))?\s*%"
)


def _current_from_model(cur_val, outlook_text: str, label: str):
    """모델이 적어준 오늘의 기준금리. 없으면 전망 문구에서라도 건져본다.

    원래는 전망 문구만 정규식으로 긁었다. 그게 **두 번째 사고를 못 막았다.**
    가드는 "현 기준금리 N%"라는 한 가지 표현을 요구했는데, 2026-12-08 모델이
    쓴 문장은 "현 3.25% 유지 또는 추가 인상 논의 중"이었다. 뜻은 같고 글자가
    달라서 그냥 지나갔고, 상수 3.00%가 9편째 그대로 나갔다.

    프롬프트가 요청하지도 않은 표현을 기다리는 가드였다는 게 문제다. 그래서
    이제 숫자 필드(policy_outlook.korea_current)를 따로 받는다. 정규식은
    그 필드가 비었을 때만 쓰는 보조 수단으로 남긴다.
    """
    if isinstance(cur_val, (int, float)) and not isinstance(cur_val, bool):
        return float(cur_val), "모델 숫자"
    if isinstance(cur_val, str):
        m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*%?\s*", cur_val)
        if m:
            return float(m.group(1)), "모델 숫자(문자열)"
    if outlook_text:
        m = _CUR_RATE_RE.search(outlook_text)
        if m:
            return float(m.group(2) or m.group(1)), "전망 문구"
    return None, ""


def _cross_check_rate(const_val, cur_val, outlook_text: str, label: str):
    """하드코딩 기준금리를 모델이 조사한 오늘 값과 교차검증.

    POLICY_RATES는 손으로 갱신하는 상수라 금통위 후 갱신을 잊으면 조용히 낡는다.
    실제로 두 번 났다 - 8/27 인상 후 6편, 11/26 인상 후 9편. 모델 값은 매일 새로
    받아오므로 둘이 어긋나면 그쪽을 믿고 보정한 뒤 **크게** 알린다.

    로그만 남기던 게 두 번째 사고의 절반이다. logger.error는 Actions 로그
    수천 줄 안에 묻혀서 아무도 안 본다. 이제 ::error 주석으로 요약 화면에 띄운다.
    """
    if not isinstance(const_val, (int, float)):
        return const_val
    found, src = _current_from_model(cur_val, outlook_text, label)
    if found is None:
        logger.warning(
            "[rate] %s 오늘 기준금리를 모델이 안 적어줬다 - 상수 %.2f%%를 그대로 쓴다. "
            "상수가 낡았어도 알 수 없는 상태다.", label, const_val,
        )
        return const_val
    if not (0.0 <= found <= 10.0):          # 파싱 오류·환각 방어
        logger.warning("[rate] %s에서 비정상 금리 %.2f%% - 상수 유지", label, found)
        return const_val
    if abs(found - const_val) < 0.005:
        return const_val
    msg = (
        f"{label} 기준금리 불일치: 지표 바 상수 {const_val:.2f}% vs "
        f"오늘 조사값 {found:.2f}% ({src}) - 조사값으로 보정해 발행합니다. "
        f"fetch_indicators.py의 POLICY_RATES를 {found:.2f}로 갱신하세요"
    )
    logger.error("[rate] ★ %s", msg)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error title=기준금리 상수가 낡았습니다::{msg}", flush=True)
    return found


def _adapt_base_rates(ind_data: dict, outlook: dict) -> dict:
    """policy_rates + summarize의 policy_outlook → base_rates."""
    pr = ind_data.get("policy_rates", {})
    kr_val = pr.get("korea", {}).get("value")
    us_val = pr.get("us", {}).get("value")
    outlook = outlook or {}
    kr_val = _cross_check_rate(
        kr_val, outlook.get("korea_current"), outlook.get("korea", ""), "한국")
    us_val = _cross_check_rate(
        us_val, outlook.get("us_current"), outlook.get("us", ""), "미국")
    spread_text = ""
    if isinstance(kr_val, (int, float)) and isinstance(us_val, (int, float)):
        diff = kr_val - us_val
        sign = "+" if diff > 0 else ""
        spread_text = f"{sign}{diff:.2f}%p"
    kr_outlook = outlook.get("korea") or pr.get("korea", {}).get("outlook", "")
    us_outlook = outlook.get("us") or pr.get("us", {}).get("outlook", "")
    return {
        "kr": f"{kr_val:.2f}%" if isinstance(kr_val, (int, float)) else "—",
        "us": f"{us_val:.2f}%" if isinstance(us_val, (int, float)) else "—",
        "spread": spread_text,
        "kr_outlook": kr_outlook,
        "us_outlook": us_outlook,
    }


# ── git ─────────────────────────────────────────────────────────────


# 권유 투를 거르는 데 쓰는 표현들. 프롬프트에도 같은 목록이 있지만, 생성은
# 확률적이라 지시만으로는 새어나온다. 2026-11-06 5번(지분적립형 아파트)에서
# "주목할 만한 제도예요"·"공고문을 꼭 확인해 보세요"가 그대로 발행됐고,
# 사람 눈에 걸려서야 알았다.
#
# 둘로 나눠 둔 이유: 본문과 그룹톡 멘트의 사정이 다르다. 본문에서 "꼭
# 확인해"는 정책·상품을 권하는 말이라 걸러야 하지만, 그룹톡 멘트에서는
# 대표님이 직접 쓰는 한마디다. 2026-11-06 수정본 "엇갈린 반응을
# 낳았습니다ㅠ 꼭 확인해보세요!"는 대표님이 손으로 고쳐 넣은 문장이고,
# 한 목록으로 묶어두면 그게 매일 경고로 뜬다. 멘트의 안내형 과용은
# _lint_group_note가 빈도로 따로 본다.
_PUSHY_INVEST = [
    "주목할 만", "노려볼 만", "눈여겨볼", "관심 가져볼", "특히 주목",
    "게 유리", "이 유리", "게 좋아요", "이 현명", "게 현명",
    "이 기회", "놓치지 마", "서두르",
]
_PUSHY_GUIDE = [
    "꼭 확인해", "알아보세요", "신청해 보세요", "챙기세요",
]
_PUSHY = _PUSHY_INVEST + _PUSHY_GUIDE


# 그룹톡 멘트의 마무리가 "~보세요!" 한 형태로 굳는 걸 잡는다. 프롬프트에서
# 느낌표를 강제하고 마무리를 "안내형"으로 정의한 탓에, 발행 57편 중 43편이
# 거기로 수렴했다. 금지 범위가 "최근 3~4편"이라 읽어보세요·펼쳐보세요·
# 훑어보세요·살펴보세요를 돌려쓰면 규칙은 지켜지면서 독자에겐 같은 말이 됐다.
_NOTE_CLOSERS = [
    "읽어보세요", "훑어보세요", "펼쳐보세요", "살펴보세요", "확인해보세요",
    "확인해두세요", "참고하세요", "챙기세요", "정리해보세요", "봐 주세요",
    "잡아두세요", "읽어두세요", "점검해보세요", "봐주세요", "보세요",
]


# "급한 것부터 앞에 뒀습니다" 류. 어느 뉴스를 앞에 놨는지는 독자 일이 아니다.
# 2026-11-06에 대표님이 이 문장을 "왜 이런 일이 생기는지 같이 정리해봤습니다!"로
# 바꿨다. 편집 사정을 설명하던 자리에 독자의 질문이 들어간 것이다.
_NOTE_BACKSTAGE = [
    "앞에 뒀", "앞에 놨", "맨 앞에", "뒤로 미뤘", "순서를 바꿔", "순서를 바꿨",
    "먼저 담았", "먼저 뒀",
]


def _feeling_marks(note: str) -> set[str]:
    """자모·이모지로 감정이 표시됐는지, 어느 것으로 했는지 본다.

    문장으로 감정을 지어내는 것은 금지지만("저는 한참 들여다봤어요"), 자모
    한 개는 없던 일을 서술하지 않으면서 톤만 얹는다. 2026-11-06 수정본에서
    같은 "~보세요!"가 "ㅠ" 하나를 앞에 두느냐로 갈렸다. "낳았습니다ㅠ 꼭
    확인해보세요!"는 살고, "담았어요. 한번 읽어보세요!"는 지워졌다.

    종류를 구분해서 돌려주는 이유: 빈도를 종류별로 봐야 한다. "ㅠ 남발하지
    말라"는 지시를 받았고(2026-11-06), 느낌표 때와 같은 실패를 되풀이하지
    않으려면 "자모를 썼는지"가 아니라 "같은 자모를 또 썼는지"를 세야 한다.
    """
    marks = set()
    if "ㅠ" in note or "ㅜ" in note:
        marks.add("ㅠ")
    if "ㅎㅎ" in note or "ㅋㅋ" in note:
        marks.add("ㅎㅎ")
    if any(
        "\U0001F300" <= ch <= "\U0001FAFF" or "\u2600" <= ch <= "\u27BF"
        for ch in note
    ):
        marks.add("이모지")
    return marks


def _has_feeling(note: str) -> bool:
    return bool(_feeling_marks(note))


def _ends_with_guide(note: str) -> str:
    """안내형 마무리로 끝나면 그 표현을 돌려준다."""
    tail = note.strip()[-24:]
    for bad in _NOTE_CLOSERS:
        if tail.endswith(bad) or tail.endswith(bad + "!") or tail.endswith(bad + "."):
            return bad
    return ""


# 멘트의 "모양"이 굳는 것을 본다. 낱말이 아니라 모양이다.
#
# 2026-12-02 대표님: "어제랑 형식이 너무 겹쳐서.. ai 같아 ㅠ". 그날 센 결과가
# 최근 12편 중 11편이 "~봤습니다!"로 닫혔고 11편에 "같이"가 들어갔다.
#
# 원인은 바로 아래 있던 "끝 어절이 같으면 걸린다"는 검사다. 그게 걸릴 때마다
# 모델이 낱말만 바꿨다 - 짚어봤습니다 → 훑어봤습니다 → 챙겨봤습니다 →
# 담았습니다. 검사는 매일 통과했고 독자 눈에는 같은 문장이었다. 2026-11-06에
# 읽어보세요 → 펼쳐보세요 → 살펴보세요로 똑같은 일이 있었는데, 그때 배운 걸
# 한 단계 위(어절 → 모양)에 적용하지 않았다.
_CLOSING_SHAPES = [
    ("봤습니다", ("봤습니다", "봤어요", "봤습니다!", "봤어요!")),
    ("하자", ("ㅂ시다", "읍시다", "자구요", "자고요")),
    ("안내형", ("세요", "세요!")),
    ("해요체", ("어요", "에요", "예요", "아요", "어요!", "에요!", "예요!", "아요!")),
    ("습니다", ("습니다", "습니다!")),
]


def _note_closing_shape(note: str) -> str:
    """멘트가 어떤 **모양**으로 닫혔는지. 낱말이 아니라 모양이다."""
    tail = note.strip().rstrip("!?.…\"'’”")
    for mark in ("ㅠ", "ㅜ", "ㅎㅎ", "ㅋㅋ"):
        tail = tail.rstrip(mark)
    if not tail:
        return ""
    for name, endings in _CLOSING_SHAPES:
        if tail.endswith(endings):
            return name
    return "기타"


# "브리핑에 담았습니다" 류. 링크가 바로 아래 같이 나가므로 자료 안내다.
# 2026-11-06에 "담았어요. 한번 읽어보세요!"가 "담아봤습니다!"로 고쳐졌는데,
# 그때 살아남은 쪽은 **목적어가 없는** "담아봤습니다"였다. "브리핑에 담았다"로
# 되돌아오면 다시 자료 안내가 된다. 12/1·12/2 두 편이 연속으로 그랬다.
#
# ★ 동사 목록을 좁게 잡았더니 교열이 그 틈으로 나갔다. 처음엔 담·정리·풀·묶만
#   봤는데, 12/2 멘트를 교열에 넣자 "브리핑에서 하나씩 짚었습니다!"가 나왔다.
#   모양은 그대로고 동사만 바뀐 것이다 - 이게 이 린트가 잡으려던 바로 그 일이다.
#   그래서 "자료를 다루는 동사"를 넓게 센다. 좁게 세면 또 옆으로 샌다.
_NOTE_BRIEF_REPORT_RE = re.compile(
    r"(?:브리핑|오늘|여기)(?:에서|에|을|를|의)?\s*[^.!?]{0,14}?"
    r"(?:담|정리|풀|묶|추렸|실었|짚|훑|살폈|살펴봤|챙겼|챙겨봤|모았|적었|다뤘|엮)"
)


def _note_habits(note: str) -> set[str]:
    """오늘 멘트가 쓴 버릇들. 각각 최근 편수로 상한을 잰다."""
    habits = set()
    # 모양 중에서도 **버릇으로 셀 것만** 센다. 느낌표+합니다체 마무리는
    # 브랜드 기본값이고(2026-11-06 수정본 4편이 모두 그랬다) 해요체도
    # 기본값이라, 그걸 틱으로 세면 모델을 기본값 바깥으로 밀어낸다.
    #
    # ★★ "~봤습니다!"로 닫는 것과 "왜 ~인지" 틀은 2026-12-02에 잠깐 세다가
    #    도로 뺐다. 그날 대표님이 직접 써준 멘트가 이랬기 때문이다 -
    #    "…코스피는 5거래일 연속 올랐어요. 무슨일 때문인지 정리해 봤습니다!"
    #    "정리해 봤습니다"는 2026-11-06 정답지 그대로고, "무슨일 때문인지"는
    #    "왜 ~인지"와 같은 틀이다. **정답지를 거는 린트는 틀린 린트다.**
    #    그날 대표님이 실제로 걷어낸 것은 둘뿐이었다 - 멋 부린 요약어
    #    ("묘한 엇박자")와 자료 안내 투("브리핑에 담았습니다"). 그 둘만 센다.
    shape = _note_closing_shape(note)
    if shape in ("하자", "안내형"):
        habits.add(f"{shape}로 닫기")
    if "같이" in note or "함께" in note:
        habits.add('"같이·함께"')
    if _NOTE_BRIEF_REPORT_RE.search(note):
        habits.add('"브리핑에 담았습니다" 류')
    return habits


# 부고에는 자모를 붙이지 않는다. 2026-12-03 버핏 별세 멘트에 내가 "ㅠ"를
# 넣었고 대표님이 지웠다. "가라앉은 날 ㅠ"라는 규칙(2026-11-06)이 사람의
# 죽음까지 와버린 것이다. 자모는 톤을 얹는 장치고, 부고에 톤을 얹으면
# 가벼워진다. 가라앉은 날과 부고는 다른 날이다.
_OBITUARY_WORDS = ("별세", "타계", "부고", "영면", "세상을 떠", "숨졌", "숨을 거")
_JAMO_MARKS = ("ㅠ", "ㅜ", "ㅎㅎ", "ㅋㅋ")

# 질문으로 닫으면 물음표로 닫는다. 같은 날 "지켰을까요."의 마침표가 "?"로
# 고쳐졌다. 마침표를 찍으면 독자에게 묻는 말이 혼잣말로 읽힌다.
# 서술에도 쓰일 수 있는 어미("지나요")는 넣지 않는다. 걸릴 자리만 센다.
_QUESTION_TAILS = ("까요", "인가요", "는가요", "건가요", "을까", "ㄹ까")


def _lint_group_note(note: str, recent: list[str]) -> list[str]:
    """멘트의 마무리가 굳어가는지 본다. 막지는 않고 드러내기만 한다."""
    if not note:
        return []
    out = []
    # 안내형은 금지가 아니라 빈도 상한이다. 쓸 수는 있고 매일은 아니다.
    # 읽어보세요·펼쳐보세요·훑어보세요·살펴보세요를 돌려쓰면 규칙은 지켜지면서
    # 독자에게는 같은 문장이 된다. 최근 3편에 이미 있으면 걸린다.
    mine = _ends_with_guide(note)
    if mine:
        used = [r for r in recent[:3] if _ends_with_guide(r)]
        if used:
            out.append(f'"{mine}" - 안내형 마무리가 최근 3편에 이미 {len(used)}번 나왔다')
        # 맨손 안내형. 감정 신호 없이 사실 뒤에 붙으면 자동 발송 문구로 읽힌다.
        if not _has_feeling(note):
            out.append(f'"{mine}" - 자모(ㅠ·ㅎㅎ) 없이 붙은 안내형은 발송 안내문으로 읽힌다')
    # 편집 사정 설명. 독자가 궁금한 것으로 바꿔야 한다.
    for bad in _NOTE_BACKSTAGE:
        if bad in note:
            out.append(f'"{bad}" - 편집 사정 설명. 독자 질문("왜 이런 일이 생기는지")으로 바꿀 것')
            break
    # 합니다체를 마침표로 닫으면 공문처럼 읽힌다.
    body = note.strip()
    if body.endswith("습니다.") or body.endswith("합니다."):
        out.append('합니다체를 마침표로 닫았다 - 느낌표로 맺거나 해요체로 바꿀 것')
    # 질문으로 닫았으면 물음표로 닫는다.
    if body.endswith("."):
        stem = body[:-1].rstrip()
        if any(stem.endswith(t) for t in _QUESTION_TAILS):
            out.append('질문으로 닫았는데 마침표다 - 물음표로 닫을 것. '
                       '마침표를 찍으면 묻는 말이 혼잣말로 읽힌다')
    # 부고에는 자모를 붙이지 않는다.
    if any(w in note for w in _OBITUARY_WORDS):
        found = [m for m in _JAMO_MARKS if m in note]
        if found:
            out.append(f'부고에 자모("{found[0]}")를 붙였다 - 지울 것. '
                       '가라앉은 날과 부고는 다른 날이다')
    # 자료 소개 투. 링크가 이미 같이 나가므로 매일 쓸 말이 아니다.
    # "뒀"만 보던 걸 "놨"까지 넓혔다. 2026-11-05 "차근차근 풀어놨어요!"가
    # 같은 투인데 빠져나갔다.
    for bad in ("정리해뒀", "담아뒀", "풀어뒀", "묶어뒀",
                "정리해놨", "담아놨", "풀어놨", "묶어놨"):
        if bad in note:
            out.append(f'"{bad}" - 자료 소개 투')
            break
    # 최근 멘트와 끝 어절이 같으면 형태가 굳은 것으로 본다.
    last = note.strip().split()[-1] if note.strip().split() else ""
    same = [r for r in recent[:5] if r.strip().split() and r.strip().split()[-1] == last]
    if last and same:
        out.append(f'최근 5편 중 {len(same)}편과 끝 어절이 같음 ("{last}")')
    # 어절이 달라도 모양이 같으면 독자에겐 같은 문장이다. 최근 5편 중 3편이
    # 이미 쓴 버릇은 오늘 쓰지 않는다. 상한이지 금지가 아니다 - "같이"도
    # "~봤습니다!"도 가끔 쓰면 좋은 말이고, 매일 쓰니까 틱이 됐다.
    mine_habits = _note_habits(note)
    recent_habits = [_note_habits(r) for r in recent[:5]]
    for habit in sorted(mine_habits):
        used = [h for h in recent_habits if habit in h]
        # 두 편 연속이면 독자가 바로 알아본다 (2026-12-02 대표님: "어제랑
        # 형식이 너무 겹쳐서.. ai 같아"). 띄엄띄엄이라도 5편 중 3편이면 틱이다.
        # 이틀 연속까지 보는 버릇과, 5편 중 3편만 보는 버릇을 나눈다.
        # "같이"·"왜 ~인지"는 2026-11-06 정답지(대표님이 직접 고친 4편)에
        # 들어 있는 말이라, 이틀 연속이라고 거는 건 정답지를 거는 셈이다.
        # 마무리 모양과 "브리핑에 담았습니다"만 연속으로 본다 - 대표님이
        # 2026-12-02에 가리킨 게 그 둘이었다.
        strict = habit.endswith("로 닫기") or "브리핑에 담았습니다" in habit
        back_to_back = strict and bool(recent_habits) and habit in recent_habits[0]
        if back_to_back:
            out.append(f"{habit} - 직전 편도 그렇게 썼다. 이틀 연속이면 독자가 알아본다")
        elif len(used) >= 3:
            out.append(
                f"{habit} - 최근 5편 중 {len(used)}편이 이미 그렇게 썼다. "
                f"낱말만 바꾸는 건 바꾼 게 아니다"
            )
    # 마침표로 닫은 경우. 2026-11-06에 "다음 금통위가 11/26이에요."가
    # "11/26로 같이 알아둡시다!"로 고쳐졌다. 중립 사실을 마침표로 통보하면
    # 사람이 쓴 한마디가 아니라 안내 문구가 된다. 짧은 한마디("오늘은 좀 긴
    # 하루였네요.")는 마침표로 끝나도 되므로 막지 않고 한 번 보게만 한다.
    if body.endswith(".") and not body.endswith("습니다."):
        out.append('마침표로 닫았다 - 짧은 한마디가 아니면 느낌표로 맺을 것')
    # 같은 자모를 또 쓰면 걸린다. 최근 3편 중 2편에 이미 있으면 상한이다.
    # "ㅠ 매일 남발하지 말라"는 지시(2026-11-06). 처음엔 3편 전부일 때만
    # 걸게 해뒀는데 그건 4편 연속을 허용하는 것이었다. 느낌표가 56/57편이 된
    # 경로와 같다 - 상한이 느슨하면 거기까지 간다.
    # 종결부호 연속은 더 보지 않는다. 2026-11-06 수정본 4편이 모두 느낌표였고,
    # 섞는 자리는 종결부호가 아니라 자모라는 게 그때 정해졌다.
    for mark in sorted(_feeling_marks(note)):
        same = [r for r in recent[:3] if mark in _feeling_marks(r)]
        if len(same) >= 2:
            out.append(f'"{mark}" - 최근 3편 중 {len(same)}편에 이미 썼다. 매일 붙으면 이것도 틱이 된다')
    # 지적마다 "그룹톡"을 달아 둔다. _flagged_cards가 이 낱말로 대상을 가리기
    # 때문이다 - 없으면 "카드 전반을 가리키는 지적"으로 보고 뉴스 다섯 장을
    # 통째로 교열에 보낸다. 멘트 한 줄 고치자고 카드를 다 보내면 교열이 두 배
    # 느려지고, 고칠 필요 없는 카드까지 모델 손에 들어간다.
    return [m if "그룹톡" in m else f"그룹톡 멘트 - {m}" for m in out]


# 본문 어미가 한 가지로 쏠리는 것을 잡는다.
#
# 2026-11-30 초안이 한 카드 안에서 "넘었어요 / 기록했고요 / 불어났어요 /
# 있어요 / 달해요 / 돼요"로 흘러 대표님이 14군데를 고쳤다. 고친 방향은 전부
# 같았고(해요체 -> 합니다체·느낌표), 반대 방향은 한 번도 없었다.
#
# 프롬프트에도 넣었지만 프롬프트는 날마다 지켜진다는 보장이 없다. 세는 일은
# 기계가 더 잘한다. 막지 않고 보이게만 한다.
_ENDING_PATTERNS = [
    ("해요체", ("어요", "에요", "예요", "아요", "해요", "돼요", "죠")),
    # "ㅂ니다"로 적으면 영영 안 걸린다. "옵"은 조합된 한 글자라 "오"+"ㅂ"으로
    # 쪼개지지 않기 때문이다. 실제로 "따라옵니다"를 해요체로 셌다.
    # 끝이 "니다"면 합니다체다 (습니다·입니다·옵니다·납니다·갑니다...).
    ("합니다체", ("니다",)),
]


def _ending_kind(sentence: str) -> str | None:
    """문장 하나의 종결 갈래. 판단이 안 서면 None (세지 않는다)."""
    body = sentence.strip().rstrip("!?.…\"'’”")
    if not body:
        return None
    for kind, tails in _ENDING_PATTERNS:
        if body.endswith(tails):
            return kind
    return None


_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _para_tail(para: str) -> str:
    """문단의 마지막 문장."""
    parts = [x for x in _SENT_SPLIT_RE.split(para.strip()) if x.strip()]
    return parts[-1].strip() if parts else ""


def _lint_para_tails(report_data: dict) -> list[str]:
    """카드 본문에 합니다체·느낌표 맺음이 하나도 없으면 알린다.

    처음에는 "같은 어미 세 문장 연속 금지"만 봤는데, 그건 모델이 글을 뽑으면서
    앞 문장을 세고 있어야 하는 규칙이라 2026-11-30 재발행에서 지켜지지 않았다
    (한 카드에 해요체 7문장 연속). 대표님 수정본을 다시 보니 규칙이 더 단순했다 -
    **문단 끝만** 바꿨고, 카드마다 문단 끝 세 개 중 둘 정도였다.

    그래서 프롬프트도 린트도 "자리"로 본다. 세는 것보다 자리를 보는 쪽이
    모델도 지키기 쉽고 기계도 재기 쉽다.
    """
    out = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        body = card.get("body")
        if isinstance(body, str):
            body = [body]
        if not body:
            continue
        tails = [_para_tail(x) for x in body if isinstance(x, str)]
        varied = [
            t for t in tails
            if t.endswith("!") or _ending_kind(t) == "합니다체"
        ]
        if tails and not varied:
            out.append(
                f"뉴스{i}.body - 문단 {len(tails)}개가 전부 해요체로 닫힌다. "
                f"끝 문장 하나는 합니다체로: \"{tails[-1][-16:]}\""
            )
        # 반대쪽 쏠림. 2026-12-01에 다섯 장 15문단이 전부 합니다체로 닫혔다.
        # 바닥만 재면 모델이 천장까지 올라간다는 걸 그날 알았다.
        hap = [t for t in tails if _ending_kind(t) == "합니다체"]
        if len(tails) >= 2 and len(hap) == len(tails):
            out.append(
                f"뉴스{i}.body - 문단 {len(tails)}개가 전부 합니다체로 닫힌다. "
                f"하나는 해요체로 (어느 문단이든): \"{tails[-1][-16:]}\""
            )
    return out


def _lint_body_bang(report_data: dict) -> list[str]:
    """뉴스 본문 전체에 느낌표가 하나도 없으면 알린다.

    2026-12-01: 문단 끝이 전부 합니다체인 데다 느낌표가 0개라 더 딱딱해졌다.
    카드 하나를 가리키는 지적이 아니라 지면 전체를 가리키므로, 메시지에
    "뉴스"를 넣지 않는다 (_flagged_cards가 카드를 전부 보내도록).
    """
    bodies = []
    for card in report_data.get("news_cards") or []:
        body = card.get("body")
        if isinstance(body, str):
            body = [body]
        for para in body or []:
            if isinstance(para, str):
                bodies.append(para)
    if bodies and not any("!" in para for para in bodies):
        return [
            f"본문 {len(bodies)}문단 전체에 느낌표가 0개다. "
            "놀랄 만한 숫자가 있는 자리에 1~2개 넣는다"
        ]
    return []


def _lint_endings(report_data: dict) -> list[str]:
    """한 카드 안에서 같은 종결이 세 문장 연속이면 알린다."""
    out = []

    def check(where: str, paragraphs) -> None:
        if isinstance(paragraphs, str):
            paragraphs = [paragraphs]
        if not paragraphs:
            return
        kinds = []
        for para in paragraphs:
            if not isinstance(para, str):
                continue
            for sent in _SENT_SPLIT_RE.split(para):
                k = _ending_kind(sent)
                if k:
                    kinds.append((k, sent.strip()))
        run_kind, run_sents = None, []
        for kind, sent in kinds + [(None, "")]:
            if kind == run_kind:
                run_sents.append(sent)
                continue
            if run_kind and len(run_sents) >= 3:
                tail = " / ".join(x[-12:] for x in run_sents[:4])
                out.append(f"{where} - {run_kind} {len(run_sents)}문장 연속: {tail}")
            run_kind, run_sents = kind, [sent]

    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        check(f"뉴스{i}.body", card.get("body"))
        check(f"뉴스{i}.why", card.get("why_for_workers"))
    exp = report_data.get("explainer") or {}
    if isinstance(exp, dict):
        check("explainer", exp.get("body"))
    return out


# 독자를 바깥에 두고 끝내는 맺음. 2026-11-06 그룹톡에서 먼저 나왔고
# 2026-11-30 본문에서 같은 수정이 다섯 번 더 나왔다.
_FLAT_CLOSERS = [
    "지켜보면 돼요", "지켜보면 됩니다", "도움이 돼요", "도움이 됩니다",
    "포인트예요", "포인트입니다", "의미 있어요", "의미가 있어요",
]

# 2026-12-02에 대표님이 why에서 지운 말 둘. 둘 다 같은 자리에서 나왔다.
#   "함께 지켜봐요!" → "지켜봐야합니다."   ("함께 라는 말은 너무 ai 같아")
#   "같이 체크해보는 게 좋겠어요!" → "같이 체크해봐요!"
#   "흐름을 같이 봐두는 것이 좋겠어요!" → "흐름을 같이 봐둡시다!"
# "같이"는 남았다. 뜻이 같아도 "함께"는 번역투로 읽히고, "~하는 게 좋겠어요"는
# 권하는 말이 한 겹 더 붙어 길고 조심스럽다.
_AI_FLAVOR = ["함께", "게 좋겠어요", "것이 좋겠어요", "게 좋을 것 같", "면 좋겠어요"]


def _lint_closing_tic(report_data: dict) -> list[str]:
    """한 편에서 같은 맺음을 반복하는 것을 잡는다.

    2026-11-06에 "~보세요!"가 57편 중 43편까지 갔고, 그걸 고치려고 "같이"를
    처방했다. 2026-11-30 재발행에서 그 "같이"가 벌써 카드 둘과 그룹톡을
    동시에 차지했다. 닫는 동작을 하나로 고정하면 그게 무엇이든 틱이 된다.

    그래서 특정 표현을 금지하는 대신 **한 편 안에서 몇 번 쓰였는지**를 센다.
    표현은 또 바뀔 것이고, 세는 일은 바뀌지 않는다.
    """
    out = []
    closings = []
    for card in report_data.get("news_cards") or []:
        why = card.get("why_for_workers")
        if isinstance(why, (list, tuple)):
            why = " ".join(x for x in why if isinstance(x, str))
        if isinstance(why, str) and why.strip():
            closings.append(_para_tail(why))
    n = sum(1 for c in closings if "같이" in c)
    if n > 2:
        out.append(f'"같이"로 닫은 카드가 {n}개 - 2개까지. 나머지는 다른 식으로 옆에 서자')
    # 끝 두 어절이 똑같은 카드가 둘 이상이면 같은 틀을 찍어낸 것이다.
    tails = {}
    for c in closings:
        key = " ".join(c.rstrip("!?.").split()[-2:])
        if key:
            tails.setdefault(key, 0)
            tails[key] += 1
    for key, cnt in tails.items():
        if cnt >= 2:
            out.append(f'"{key}"로 끝나는 카드가 {cnt}개 - 같은 틀을 찍어냈다')
    return out


def _lint_flat_closing(report_data: dict) -> list[str]:
    """why_for_workers가 중립 사실로 조용히 닫히는 것을 잡는다.

    두 가지를 본다.

    1. **금지 문구** (`_FLAT_CLOSERS`). 2026-11-06에 실제로 걸러진 말들이다.
    2. **합니다체 + 마침표로 닫힌 why의 개수.** 2026-12-01에 1번이 문구 목록이라
       "읽어두셔야 합니다." / "생긴 셈입니다." / "빨라질 수 있습니다."가 셋 다
       통과했다. 목록에 없는 말이었기 때문이다. 표현은 또 바뀐다. 세는 일은
       안 바뀐다 - "~보세요!"를 세서 잡았던 것과 같은 자리다.

    상한으로 쓴다. 다섯 개 중 하나까지는 봐준다. 전부 느낌표로 닫게 만들면
    그게 또 틱이 되고, 그 쏠림은 `_lint_closing_tic`이 따로 본다.
    """
    out = []
    flat_cards = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        why = card.get("why_for_workers")
        if isinstance(why, (list, tuple)):
            why = " ".join(x for x in why if isinstance(x, str))
        if not isinstance(why, str):
            continue
        for bad in _FLAT_CLOSERS:
            if bad in why:
                out.append(f'뉴스{i}.why - "{bad}" → "같이 ~하자"나 "~될 거예요!"로')
        for bad in _AI_FLAVOR:
            if bad in why:
                hint = '"같이"로' if bad == "함께" else "한 겹 걷어내고 바로"
                out.append(f'뉴스{i}.why - "{bad}" → {hint} (2026-12-02 대표님이 지운 말)')
        tail = _para_tail(why)
        if tail.endswith(".") and _ending_kind(tail) == "합니다체":
            flat_cards.append((i, tail))
    # 2026-12-02에 상한을 하나에서 둘로 올렸다. 같은 날 대표님 수정본이
    # 다섯 장을 느낌표 둘 + 마침표 셋으로 닫았고(아래 _lint_why_bang), 그
    # 조용한 셋 안에 합니다체 마침표가 하나 섞여 있었다. 느낌표 상한이
    # 생긴 이상 조용한 맺음이 셋은 있어야 하므로, 그 안에서 합니다체가
    # 둘까지는 정상이다. 셋이면 그때는 전부 공문처럼 읽힌다.
    if len(flat_cards) > 2:
        where = ", ".join(f'뉴스{i}("{t[-14:]}")' for i, t in flat_cards)
        out.append(
            f"why 마무리 {len(flat_cards)}개가 합니다체 마침표로 조용히 닫힌다 "
            f"- {where}. 둘까지만 남기고 느낌표나 해요체로"
        )
    return out


# 느낌표를 붙이면 안 되는 자리. 2026-12-02 대표님: "기뢰에 잇달아 피격됐다는
# 소식이 가격을 끌어올렸습니다!"를 보고 "느낌표가 있으니까 기쁜 소식이 아닌데
# 뭔가 기쁜소식처럼 느껴져".
#
# 이건 내가 만든 규칙의 부작용이다. 2026-12-01에 "본문 느낌표가 0개인 날은
# 없다"를 넣었더니, 모델이 그날 제일 숫자가 큰 문장에 느낌표를 붙였는데
# 그게 하필 사고 소식이었다. 하한만 주고 "어디에 붙이는지"를 안 줬다.
_BAD_NEWS_WORDS = (
    "피격", "사고", "사망", "부상", "침몰", "폭발", "테러", "전쟁", "파업",
    "급락", "폭락", "추락", "붕괴", "파산", "부도", "적자", "손실", "피해",
    "연체", "압류", "해고", "감원", "구조조정", "논란", "반발", "갈등",
    "우려", "위기", "경고", "불안", "지연", "무산", "결렬", "제재", "소송",
)


# 낱말이 더 긴 말에 박혀 있으면 세지 않는다. 2026-12-03에 "분위기가 완전히
# 달라졌어요!"가 "위기"로 걸렸다. 반가운 문장인데 느낌표를 떼라고 했고,
# 자동 교정(`_drop_bad_news_bang`)은 같은 기준이라 조용히 떼어냈을 것이다.
# 한국어는 낱말 경계가 공백으로 안 끊기니 포함어를 직접 지워놓고 센다.
_BAD_NEWS_EXCEPT = ("분위기", "사고팔", "사고파", "사고 싶", "사고싶", "위기관리")


def _bad_news_hits(sent: str) -> list[str]:
    """이 문장이 나쁜 소식인가. 걸린 낱말을 돌려준다."""
    clean = str(sent or "")
    for t in _BAD_NEWS_EXCEPT:
        clean = clean.replace(t, "")
    return [w for w in _BAD_NEWS_WORDS if w in clean]


def _lint_bang_on_bad_news(report_data: dict) -> list[str]:
    """나쁜 소식 문장에 붙은 느낌표를 잡는다.

    느낌표는 놀람과 반가움 양쪽에 쓰이지만, 독자는 앞뒤 사정보다 부호를 먼저
    읽는다. 사고·피해·급락 문장에 붙으면 신나 보인다.

    숫자가 큰 문장에 붙이라는 규칙(`_lint_body_bang`)과 이 규칙이 부딪히는
    날이 있다. 그런 날은 **느낌표를 안 쓰는 쪽이 맞다.** 느낌표 하한은
    권유이고 이건 금지다.
    """
    out = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        body = card.get("body")
        if isinstance(body, str):
            body = [body]
        chunks = [x for x in (body or []) if isinstance(x, str)]
        why = card.get("why_for_workers")
        if isinstance(why, str):
            chunks.append(why)
        for chunk in chunks:
            for sent in re.split(r"(?<=[.!?])\s+", chunk):
                if "!" not in sent:
                    continue
                hit = _bad_news_hits(sent)
                if hit:
                    out.append(
                        f"뉴스{i} - 나쁜 소식 문장에 느낌표가 붙었다"
                        f'({"·".join(hit[:3])}): "{sent.strip()[-30:]}" '
                        f"→ 느낌표를 떼고 마침표로"
                    )
                    break
    return out


# ── 기계가 확실히 고칠 수 있는 것은 기계가 고친다 ───────────────────
#
# 교열은 모델에게 맡기는 일이라 한 번만 돌고, 실패하거나 더 나빠질 수 있다.
# 그런데 **고치는 방법이 하나뿐인 지적**은 모델에게 보낼 이유가 없다.
# 나쁜 소식 문장에 붙은 느낌표가 그렇다 - 문장도 숫자도 그대로 두고 부호만
# 바꾸면 끝난다. 모델의 한 번뿐인 교열 기회는 판단이 필요한 자리에 쓴다.
#
# 여기 넣을 수 있는 것은 **되돌릴 필요가 없을 만큼 확실한 것**뿐이다.
# "함께" → "같이" 같은 것은 넣지 않았다. 바꾸고 나면 "같이"가 세 장이 되어
# 다른 점검에 걸리는 날이 있고, 그건 기계가 판단할 일이 아니다.
_BANG_SENT_RE = re.compile(r"[^.!?\n]*!")


def _drop_bad_news_bang(text: str) -> tuple[str, list[str]]:
    """나쁜 소식 문장 끝의 느낌표만 마침표로 바꾼다."""
    changed = []

    def sub(m):
        sent = m.group(0)
        if _bad_news_hits(sent):
            changed.append(sent.strip()[-28:])
            return sent[:-1] + "."
        return sent

    return _BANG_SENT_RE.sub(sub, text), changed


def _autofix(report_data: dict) -> list[str]:
    """고치는 법이 하나뿐인 지적을 발행 전에 기계가 고친다. 로그를 돌려준다."""
    log = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        body = card.get("body")
        if isinstance(body, str):
            fixed, ch = _drop_bad_news_bang(body)
            if ch:
                card["body"] = fixed
                log += [f'뉴스{i}.body 느낌표 → 마침표: "{c}"' for c in ch]
        elif isinstance(body, list):
            for j, para in enumerate(body):
                if not isinstance(para, str):
                    continue
                fixed, ch = _drop_bad_news_bang(para)
                if ch:
                    body[j] = fixed
                    log += [f'뉴스{i}.body 느낌표 → 마침표: "{c}"' for c in ch]
        why = card.get("why_for_workers")
        if isinstance(why, str):
            fixed, ch = _drop_bad_news_bang(why)
            if ch:
                card["why_for_workers"] = fixed
                log += [f'뉴스{i}.why 느낌표 → 마침표: "{c}"' for c in ch]
    return log


def _lint_why_bang(report_data: dict) -> list[str]:
    """why 마무리가 전부 느낌표로 닫히는 것을 잡는다.

    2026-12-02 대표님: "직장인이 알아야하는 이유가 너무 연속으로 느낌표로
    끝나서.. 이거 적절히 섞었으면 좋겠어." 그날 다섯 장이 전부 느낌표였다.
    대표님 수정본은 느낌표 둘, 마침표 셋이었다. 그래서 상한은 둘이다.

    이것도 내 규칙이 만든 쏠림이다. 2026-11-06에 "맺음은 느낌표가 기본"을
    넣은 자리가 why까지 끌고 왔다. 기본값이 다섯 장 전부가 되면 틱이 된다.
    """
    banged = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        why = card.get("why_for_workers")
        if isinstance(why, (list, tuple)):
            why = " ".join(x for x in why if isinstance(x, str))
        if not isinstance(why, str) or not why.strip():
            continue
        if _para_tail(why).rstrip("\"'’”").endswith("!"):
            banged.append(i)
    if len(banged) > 2:
        return [
            f"why 마무리 {len(banged)}개가 느낌표로 닫힌다 "
            f"(뉴스{'·뉴스'.join(str(i) for i in banged)}) - 둘까지. "
            f"나머지는 마침표로 조용히 닫는다"
        ]
    # ★ 반대쪽도 본다. 상한만 걸면 모델은 반대 끝까지 간다 - 2026-12-01에
    #   "문단 끝 합니다체 최소 2개"로 바닥만 정했다가 15문단 전부 합니다체가
    #   된 것과 같은 일이, 이번엔 마침표 쪽으로 날 수 있다. 상한을 넣는 날
    #   하한도 같이 넣는다.
    if not banged and len(_why_texts(report_data)) >= 3:
        return ["why 마무리가 다섯 장 모두 마침표다 - 한두 장은 느낌표로 "
                "(나쁜 소식 카드 말고 반가운 쪽에서 고른다)"]
    return []


def _why_texts(report_data: dict) -> list[str]:
    out = []
    for card in report_data.get("news_cards") or []:
        why = card.get("why_for_workers")
        if isinstance(why, (list, tuple)):
            why = " ".join(x for x in why if isinstance(x, str))
        if isinstance(why, str) and why.strip():
            out.append(why)
    return out


# "~고요."로 끊는 것도 연결로 치지 않는다. 2026-12-02 대표님 수정:
#   "사들이고 있고요. 최근 반도체 수출 호조가…"
#   → "사들이고 있는데, 최근 반도체 수출 호조가…"
# 연결어미 규칙은 2026-11-30부터 프롬프트에 있었는데, "~고요."가 연결어미처럼
# 생겨서 모델이 그걸로 끊고 있었다. 이건 세기 쉬운 자리다.
def _lint_choppy_tails(report_data: dict) -> list[str]:
    """문장을 "~고요."로 끊은 자리를 잡는다. 한 문장으로 이으면 된다."""
    out = []
    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        body = card.get("body")
        if isinstance(body, str):
            body = [body]
        chunks = [x for x in (body or []) if isinstance(x, str)]
        why = card.get("why_for_workers")
        if isinstance(why, str):
            chunks.append(why)
        for chunk in chunks:
            for sent in re.split(r"(?<=[.!?])\s+", chunk):
                t = sent.strip()
                if t.endswith("고요.") and not t.endswith("라고요."):
                    out.append(
                        f'뉴스{i} - "~고요."로 끊었다: "{t[-24:]}" '
                        f'→ 뒤 문장과 한 문장으로 ("있고요. 최근" → "있는데, 최근")'
                    )
                    break
    return out


# 대표님이 실제로 지운 멋 부린 말들. 새 말은 매번 새로 나오니 이 목록이
# 다 잡지는 못한다. 그래도 **같은 말이 두 번 나가는 것**은 막는다.
#   2026-12-02 "묘한 엇박자"(그룹톡), "비상 소방수 자금"(용어 풀이)
#   같은 날 "호황의 그늘"·"온기와 압력"도 교열이 만들어냈다가 걸렀다.
_FANCY_WORDS = [
    "묘한", "소방수", "그늘", "민낯", "두 얼굴", "신호탄", "온기와",
    "역설적", "아이러니", "자화상", "그림자", "데자뷔",
]


# 신문 기사에서 그대로 옮겨오는 관용구. 기자는 알아도 독자는 모른다.
# 2026-12-03에 "96세를 일기로 별세했어요"가 나가고 대표님에게
# "~를 일기로 별세했어요. 가 무슨 말이야?"를 들었다. 일기(一期)가 한 생애라는
# 뜻인데, 뜻을 알아야 읽히는 말은 초보 눈높이가 아니다. 대표님이 직접 쓴
# 말이 정답지다 - "96세로 세상을 떠났습니다".
_NEWSPAPER_IDIOMS = {
    "일기로": "96세로 세상을 떠났어요",
    "향년": "96세로",
    "유명을 달리": "세상을 떠났어요",
    "영면": "세상을 떠났어요",
    "운명을 달리": "세상을 떠났어요",
    "불구하고": "~인데도",
    "것으로 전해졌": "~라고 합니다",
    "것으로 알려졌": "~라고 합니다",
}


def _lint_newspaper_idioms(report_data: dict) -> list[str]:
    """신문에서 그대로 옮겨온 관용구. 뜻을 알아야 읽히는 말은 쓰지 않는다."""
    out = []
    for where, text in _text_spots(report_data):
        for idiom, better in _NEWSPAPER_IDIOMS.items():
            if idiom in text:
                out.append(f'{where} - "{idiom}"은 신문 관용구다. '
                           f'풀어서 쓴다 (예: "{better}")')
                break
    return out


def _text_spots(report_data: dict) -> list[tuple[str, str]]:
    """지면의 글 조각을 (자리 이름, 글)로 모은다."""
    spots = [(f"뉴스{i}", " ".join(
        ([c["body"]] if isinstance(c.get("body"), str) else [x for x in (c.get("body") or []) if isinstance(x, str)])
        + [c.get("why_for_workers") or ""]
    )) for i, c in enumerate(report_data.get("news_cards") or [], 1)
        if isinstance(c, dict)]
    spots.append(("인사이트", report_data.get("insight") or ""))
    spots.append(("그룹톡 멘트", report_data.get("group_note") or ""))
    exp = report_data.get("explainer")
    if isinstance(exp, dict):
        spots.append(("기초다지기", exp.get("body") or ""))
    return spots


def _lint_fancy_words(report_data: dict) -> list[str]:
    """멋 부린 요약어. 신문 사설 말투라 독자가 AI처럼 읽는다."""
    out = []
    for where, text in _text_spots(report_data):
        for w in _FANCY_WORDS:
            if w in text:
                out.append(
                    f'{where} - "{w}" 멋 부린 말이다. 벌어진 일을 그대로 쓴다 '
                    f"(2026-12-02 대표님이 지운 말들)"
                )
                break
    return out


# 독자를 옆에 세우는 말. 모양은 돌려쓰되 하나는 있어야 한다.
_INSIGHT_CALL = ("같이", "지켜보", "보시죠", "보자구요", "봐요", "합시다",
                 "알아둡시다", "챙겨", "기억해", "살펴보", "!")


def _lint_insight_closing(report_data: dict) -> list[str]:
    """한줄 인사이트의 끝 두 문장이 둘 다 합니다체면 알린다.

    규칙은 "끝에서 두 번째를 합니다체로"다. 마지막까지 합니다체면 변주가 아니라
    그냥 합니다체 두 번이고, 지면의 마지막 문장이라 그 톤이 제일 오래 남는다.
    """
    insight = report_data.get("insight")
    if not isinstance(insight, str) or not insight.strip():
        return []
    sents = [x.strip() for x in _SENT_SPLIT_RE.split(insight) if x.strip()]
    if len(sents) < 2:
        return []
    out = []
    last, prev = sents[-1], sents[-2]
    if _ending_kind(last) == "합니다체" and _ending_kind(prev) == "합니다체":
        out.append(
            f'insight - 끝 두 문장이 둘 다 합니다체다: "{prev[-14:]}" / '
            f'"{last[-14:]}". 마지막은 해요체나 느낌표로'
        )
    # 중립 사실로 조용히 닫지 않는다. 2026-11-06에 그룹톡 멘트에서 이미
    # 고쳐진 것인데("다음 금통위가 11/26이에요." → "11/26로 같이 알아둡시다!")
    # 인사이트 자리에는 적용하지 않고 있었다. 채널이 아니라 자리의 문제였다.
    # 2026-12-03 나간 것: "다음 분기점은 12/9 FOMC예요."
    #            대표님 수정: "...12/9 FOMC가 되네요. 같이 지켜보시죠!"
    if not any(w in last for w in _INSIGHT_CALL):
        out.append(f'insight - 중립 사실로 닫았다: "{last[-18:]}". '
                   f"독자를 옆에 세우는 한마디를 붙인다")
    return out


_FU_STOPWORDS = {
    "확인", "결론", "발표", "여부", "지켜", "예정", "났는지", "되는지", "어떻게",
    "결과", "내용", "관련", "이번", "다시", "경과", "시한", "회의",
}


def _lint_pick_missed(pick_items: list[dict], report_data: dict) -> list[str]:
    """대표님이 지정한 소재가 지면에서 통째로 빠졌는지 본다.

    교열으로 못 고친다 (없는 꼭지를 지어내게 된다). 팔로업 누락과 같은 취급으로
    Actions 경고만 띄운다. 제대로 다뤘는지는 사람이 읽고 판단한다.
    """
    if not pick_items:
        return []
    surface = json.dumps(report_data, ensure_ascii=False)
    out = []
    for it in pick_items:
        topic = str(it.get("topic") or "")
        if topic and not pk.covered(topic, surface):
            out.append(f"지정 소재 '{topic}'이 지면에 한 번도 안 나왔다")
    return out


_CROSS_DAY_MIN_TERMS = 2

# 예외(결론 나는 날)와 조기 재탕 판정에 쓰는 임계값. 경고는 2개에서 걸리는데
# 면제는 3개를 요구한다. **일부러 비대칭이다** - 거짓 경고는 사람이 읽고
# 넘기면 되지만, 거짓 면제는 진짜 재탕을 조용히 통과시킨다.
_CROSS_DAY_EXEMPT_TERMS = 3

# 이만큼 겹치면 "같은 분야"가 아니라 **어제 제목을 고쳐 쓴 것**이다.
# 142편(2026-05-23~12-15)을 다시 돌려 정했다. 최근 3일 대비 겹친 낱말 수는
#   2개 164건 · 3개 53건 · 4개 16건 · 5개 3건 · 6개 1건
# 으로, 3개와 4개 사이에서 끊긴다. 2~3개는 유가·환율·금리처럼 분야만 같은
# 쌍이라 겹침이 아니고(그걸 겹침으로 세면 체감도 기준이 무너진다), 4개부터는
# 20건 전부가 진짜 재탕이었다. 최고치는 2026-12-15 가계부채 카드의 6개로,
# 앞의 숫자만 갈아끼우고 "반도체 덕이지 내 빚이 줄어서가 아니에요"를 그대로
# 가져다 썼다. 서술어(덕이지·줄어서가)까지 겹친 게 복붙의 증거다.
_CROSS_DAY_COPIED_TERMS = 4


class _Repeat(NamedTuple):
    """재탕 지적 하나. index는 1부터(사람이 읽는 번호)."""
    index: int
    kind: str      # copied(제목 복붙) · third(사흘째) · second(이틀째)
    msg: str


def _repeat_findings(
    report_data: dict,
    prev_news: list,
    due_items: list[dict] | None = None,
) -> list[_Repeat]:
    """어제·그제 실은 사건이 오늘 또 실렸는지 본다.

    2026-12-03 대표님: "2번 카드는 어제랑 겹쳐". 12/9 FOMC가 12/1 "인상 유력"
    → 12/2 "사실상 확정" → 12/3 "확률 100%"로 사흘 연속 2번 자리였다.
    코스피도 나흘째 → 5거래일 → 6거래일로 사흘 연속이었다.

    프롬프트에는 이미 회피 지시가 있었다. 안 지켜진 이유는 거기 달린 예외가
    너무 넓어서다 - "어제 대비 새로 달라진 것이 헤드라인에 있으면 된다". 진행
    중인 이슈는 매일 숫자가 달라지므로 이 조건은 매일 통과한다. 그래서 규칙을
    상한으로 바꾸고(이틀 연속이면 사흘째는 싣지 않는다) 여기서 센다.

    `_lint_card_overlap`(하루 안에서의 겹침)과 짝이고, 똑같이 교열에 넣지
    않는다. 한 장을 버려야 고쳐지는 지적이라 교열은 손댈 수 없다.

    kind가 "copied"인 것은 **자동으로 갈아끼운다**(2026-12-15 대표님 지시).
    예전에는 전부 경고로 뒀는데, 이유가 "모델에게 돌려주면 없는 뉴스를
    지어낸다"였다. 지어낸 까닭은 쥐여줄 실물이 없어서였다. 손경제 꼭지 전체와
    web_search를 같이 주면 지어낼 이유가 없다. 거르는 일은 코드가 한다.
    """
    cards = [c for c in (report_data.get("news_cards") or []) if isinstance(c, dict)]
    if not cards or not prev_news:
        return []
    out = []
    for i, card in enumerate(cards, 1):
        mine = _title_terms(str(card.get("title") or ""))
        if not mine:
            continue

        # ★ 예외: 오늘이 그 사건의 결론이 나는 날이면 재탕이 아니다.
        #   프롬프트에는 이 예외가 글로 적혀 있었지만(STEP: 최근 발행본)
        #   여기는 몰라서, 결론 발표일마다 가짜 경고가 떴다.
        #
        #   판정은 **그날 꺼내진 팔로업**으로 한다. 모델이 미리 "이 날 확인"
        #   이라고 적어둔 것이라, 오늘 와서 "오늘이 결론일이라서요"라고
        #   둘러댈 수 없다. 예고를 안 해둔 사건은 면제받지 못한다.
        if _exempt_by_followup(mine, due_items):
            continue

        hits = []  # [(날짜, 겹친 낱말)]
        for entry in prev_news:
            try:
                day, titles = entry
            except (TypeError, ValueError):
                continue
            best = set()
            for t in titles or []:
                shared = mine & _title_terms(str(t))
                if len(shared) > len(best):
                    best = shared
            if len(best) >= _CROSS_DAY_MIN_TERMS:
                hits.append((day, best))
        if not hits:
            continue
        days = "·".join(d for d, _ in hits)
        words = "·".join(sorted(hits[0][1]))
        worst = max(len(w) for _, w in hits)
        if worst >= _CROSS_DAY_COPIED_TERMS:
            out.append(_Repeat(
                i, "copied", f"{days} 제목을 고쳐 쓴 것이다 ({words}). "
                             f"낱말 {worst}개가 겹친다. 새 카드가 아니다"))
            continue

        if len(hits) >= 2:
            out.append(_Repeat(
                i, "third", f"{days}에도 같은 사건이었다 ({words}). "
                            f"사흘 연속이다. 오늘은 자리를 내준다"))
        else:
            out.append(_Repeat(
                i, "second", f"{days}에도 같은 사건이었다 ({words}). "
                             f"내일은 싣지 않는다"))
    return out


def _lint_repeat_across_days(
    report_data: dict,
    prev_news: list,
    due_items: list[dict] | None = None,
) -> list[str]:
    """위 결과를 사람이 읽는 줄로. 부르는 쪽 대부분은 이것만 쓴다."""
    return [f"뉴스{r.index} - {r.msg}"
            for r in _repeat_findings(report_data, prev_news, due_items)]


# 하루에 바꾸는 카드 수 상한. 두 장을 넘겨 바꿔야 할 지면이면 그건 재탕이
# 아니라 생성이 통째로 잘못된 것이라, 조용히 더 고치는 쪽이 더 위험하다.
_SWAP_MAX = 2

_URL_OK = re.compile(r"^https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/|$)")


def _looks_made_up(card: dict) -> str:
    """지어낸 카드인지 본다. 통과면 빈 문자열, 아니면 버리는 이유.

    링크를 **열어보지는 않는다.** 언론사는 봇을 403으로 막는 곳이 많아,
    열어보기로 거르면 멀쩡한 기사를 버리게 된다. 형식만 본다.
    """
    if not str(card.get("title") or "").strip():
        return "제목이 없다"
    body = card.get("body")
    if not isinstance(body, list) or not any(str(b).strip() for b in body):
        return "본문이 없다"
    if not str(card.get("why_for_workers") or "").strip():
        return "why가 없다"
    srcs = card.get("sources")
    if srcs is None:
        return ""
    if not isinstance(srcs, list):
        return "sources 형식이 틀렸다"
    for sc in srcs:
        url = str((sc or {}).get("url") or "") if isinstance(sc, dict) else ""
        if url and not _URL_OK.match(url):
            return f"출처 주소가 주소 꼴이 아니다 ({url[:40]})"
    return ""


def _episodes_for_swap(episode: dict, date_str: str) -> list:
    """교체에 쓸 손경제 꼭지: **오늘 + 어제 방송분만.**

    2026-12-15 대표님: "너무 옛날 손경제는 하면 안 되지. 당일에 버린 거
    아니면 전날 버린 것까지는 괜찮을 것 같은데 그 이상 뒤로 가면 안 될 것
    같아." 사흘 전 방송을 오늘 카드로 내면 그건 뉴스가 아니다.

    프롬프트로 막지 않고 **여기서 안 넘긴다.** 넘겨놓고 "쓰지 마세요"라고
    적으면 언젠가 쓴다. 안 보내면 못 쓴다.

    어제 방송분을 못 가져와도 발행은 멈추지 않는다. 오늘 것만으로 간다.
    """
    out = [("오늘", episode)]
    try:
        from email.utils import parsedate_to_datetime
        today = datetime.strptime(date_str, "%Y-%m-%d").date()
        for ep in fetch_rss.fetch_recent_episodes(n=4):
            # dataclass가 아니어도 읽는다. asdict는 dataclass가 아니면 예외를
            # 던지는데, 그 예외가 아래 except로 빨려들어가 "어제 것 없음"으로
            # 조용히 끝난다. fetch_rss의 반환형이 바뀌는 날 그렇게 죽는다.
            d = asdict(ep) if is_dataclass(ep) else dict(vars(ep))
            if d.get("guid") and d.get("guid") == episode.get("guid"):
                continue
            try:
                day = parsedate_to_datetime(str(d.get("pub_date") or "")).astimezone(KST).date()
            except Exception:  # noqa: BLE001
                continue
            if (today - day).days == 1:
                out.append(("어제", d))
                logger.info("교체 후보에 어제 손경제도 넣는다: %s", str(d.get("title") or "")[:50])
                break
    except Exception as exc:  # noqa: BLE001
        logger.warning("어제 손경제를 못 가져왔다 (%s) - 오늘 것만 쓴다", str(exc)[:80])
    return out


# 출처가 본문을 실제로 뒷받침하는지. 주소 꼴만 보던 검사를 뚫고
# 2026-12-15에 엉뚱한 기사가 출처로 달렸다 - 수입물가 카드에 반도체 수출
# 기사가 붙었다. 주소는 멀쩡했고 200도 떴다. 형식만으로는 못 거른다.
#
# 실측(2026-12-15): 진짜 출처 세 곳은 카드 숫자(4.1·151.04·4.3·17.0)를
# 담고 있었고, 무관한 기사 한 곳은 하나도 없었다. 숫자로 갈린다.
_SRC_MIN_TEXT = 500      # 이보다 짧으면 읽을 거리가 없다고 보고 판단하지 않는다
_SRC_MIN_DIGITS = 3      # "5%" 같은 짧은 수는 아무 데나 있어서 안 센다


def _page_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (link check)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if r.status != 200:
            return ""
        raw = r.read().decode(r.headers.get_content_charset() or "utf-8", "ignore")
    raw = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw, flags=re.S)
    return html_mod.unescape(re.sub(r"<[^>]+>", " ", raw))


def _source_backs_card(card: dict) -> str:
    """출처 기사가 카드의 숫자를 담고 있는지. 통과면 빈 문자열.

    **못 읽은 것은 벌하지 않는다.** 언론사는 봇을 막거나 본문을 JS로 그리는
    곳이 많다. 읽을 거리가 있는 기사가 하나라도 있는데 그 어디에도 카드
    숫자가 없을 때만 버린다. 거짓 경고는 사람이 넘기면 되지만, 멀쩡한
    기사를 버리면 그날 카드가 한 장 빈다.
    """
    nums = []
    for kn in (card.get("key_numbers") or []):
        if isinstance(kn, dict):
            v = re.sub(r"[^0-9.]", "", str(kn.get("value") or ""))
            if len(v.replace(".", "")) >= _SRC_MIN_DIGITS:
                nums.append(v)
    srcs = [s for s in (card.get("sources") or []) if isinstance(s, dict) and s.get("url")]
    if not nums or not srcs:
        return ""      # 판단할 거리가 없다

    readable = 0
    for s in srcs:
        try:
            txt = _page_text(str(s["url"]))
        except Exception:  # noqa: BLE001
            continue
        if len(txt) < _SRC_MIN_TEXT:
            continue
        readable += 1
        if any(n in txt for n in nums):
            return ""
    if readable == 0:
        logger.warning("출처를 하나도 못 읽었다 - 뒷받침은 확인하지 못했지만 넘어간다")
        return ""
    return f"출처 기사에 카드 숫자({'·'.join(nums[:3])})가 하나도 없다"


def _swap_copied_cards(
    report_data: dict,
    prev_news: list,
    due_items: list[dict] | None,
    episode: dict,
    date_str: str,
    use_search: bool = True,
) -> None:
    """어제 제목을 고쳐 쓴 카드를 실물 소재로 갈아끼운다.

    2026-12-15 대표님: "이 경고가 뜨면 내 허락 없이 카드를 바꿔야 되는 것
    같은데? 손경제 중에 버린 아이템이나 아니면 오늘 기사 검색해서 요약해주면
    되잖아. 관련성 있는 경제 기사로 지어내면 안 되고."

    그 전까지 이 지적은 경고만 띄웠다. 이유가 "모델에게 돌려주면 없는 뉴스를
    지어낸다"였는데, 지어낸 까닭은 쥐여줄 실물이 없어서였다. 손경제 꼭지
    전체와 web_search를 같이 주면 지어낼 이유가 없다.

    **지어냈는지는 코드가 본다.** 프롬프트의 "지어내지 마세요"는 부탁이다.
    바꾼 카드가 검사를 통과 못 하면 원래 카드를 그대로 둔다 -
    **못 바꾸는 것보다 지어내는 게 나쁘다.**
    """
    cards = report_data.get("news_cards")
    if not isinstance(cards, list) or not cards:
        return
    targets = [r for r in _repeat_findings(report_data, prev_news, due_items)
               if r.kind == "copied"][:_SWAP_MAX]
    if not targets:
        return

    before_overlap = len(_safe(lambda: _lint_card_overlap(report_data), [], "교체 전 겹침"))
    # 바꿀 게 있을 때만 어제 방송분을 가져온다. 매일 부르면 쓸데없는 호출이다.
    episodes = _episodes_for_swap(episode, date_str)

    for r in targets:
        i = r.index - 1
        if not (0 <= i < len(cards)):
            continue
        old_title = str(cards[i].get("title") or "")
        logger.warning("재탕 카드를 갈아끼운다 - 뉴스%d: %s", r.index, old_title[:60])
        logger.warning("  사유: %s", r.msg)

        new_card = _safe(lambda: sm.replace_card(
            cards=cards, index=i, reason=r.msg,
            recent_titles=prev_news, episodes=episodes, date_str=date_str,
            use_web_search=use_search,
        ), None, "카드 교체 호출")
        if not isinstance(new_card, dict):
            logger.warning("  → 바꿀 거리를 못 찾았다. 원래 카드를 그대로 둔다")
            continue

        bad = _looks_made_up(new_card) or _safe(
            lambda: _source_backs_card(new_card), "", "출처 뒷받침 확인")
        if bad:
            logger.warning("  → 지어낸 것 같아 버린다 (%s). 원래 카드를 그대로 둔다", bad)
            continue

        # 바꾼 카드가 또 재탕이면 말짱 도루묵이다.
        probe = dict(report_data)
        probe["news_cards"] = [new_card if j == i else c for j, c in enumerate(cards)]
        again = [x for x in _safe(lambda: _repeat_findings(probe, prev_news, due_items),
                                  [], "교체 후 재검사")
                 if x.index == r.index and x.kind in ("copied", "third")]
        if again:
            logger.warning("  → 바꾼 카드도 재탕이다 (%s). 원래 카드를 그대로 둔다", again[0].msg[:70])
            continue

        # 남은 네 장과 겹쳐도 안 된다.
        after_overlap = len(_safe(lambda: _lint_card_overlap(probe), [], "교체 후 겹침"))
        if after_overlap > before_overlap:
            logger.warning("  → 바꾼 카드가 다른 장과 겹친다. 원래 카드를 그대로 둔다")
            continue

        cards[i] = new_card
        logger.warning("  ✓ 바꿨다 → %s", str(new_card.get("title") or "")[:60])
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=재탕 카드 교체::뉴스{r.index} "
                  f"'{old_title[:40]}' → '{str(new_card.get('title') or '')[:40]}'", flush=True)


def _followup_shared(title_terms: set, note: str) -> set:
    """카드 제목 낱말 중 팔로업 메모가 같이 말하는 것.

    낱말을 글자 그대로 맞추면 조사 때문에 새어나간다. 2026-12-07 지면의
    "점도표도 주목"은 메모의 "점도표"와 글자가 달라서 안 맞았고, 겹침이
    2개로 나와 **면제가 아예 발동하지 않았다.** 기준을 2로 낮추는 것은
    답이 아니다 - 같은 날 금통위 메모("추가 인상 신호")가 FOMC 카드와
    2개(인상·추가)로 맞아 엉뚱한 면제를 줬다.

    그래서 한쪽이 다른 쪽에 들어가 있으면(2글자 이상) 같은 말로 센다.
    조사 목록을 들고 있지 않아도 "점도표 ⊂ 점도표도"가 잡힌다.
    """
    note_terms = _title_terms(note)
    out = set()
    for t in title_terms:
        for n in note_terms:
            if t == n or (len(n) >= 2 and n in t) or (len(t) >= 2 and t in n):
                out.add(t)
                break
    return out


def _exempt_by_followup(title_terms: set, due_items: list[dict] | None) -> bool:
    """오늘 꺼내진 팔로업 중에 이 카드와 같은 사건이 있는가."""
    for it in due_items or []:
        if not isinstance(it, dict):
            continue
        if len(_followup_shared(title_terms, str(it.get("note") or ""))) >= _CROSS_DAY_EXEMPT_TERMS:
            return True
    return False


# ── 한 카드가 같은 것을 두 방향으로 말하는지 ──────────────────────
#
# 2026-12-08 뉴스1이 1문단에서 "비농업 고용이 줄면서 **달러 약세**가 왔고"라
# 하고, 2문단에서 "글로벌 **달러 강세** 흐름 속에서 원화만 나홀로 강세"라고
# 했다. 같은 날 달러가 약세이면서 강세일 수는 없다. 느낌표·권유 투·종결어미
# 린트는 모두 통과했는데 **뜻이 어긋난 것은 아무도 안 봤다.** 대표님이
# "수강생이 물어볼 수 있어요"라고 했다. 그 말이 맞다. 초보 독자는 둘 중
# 어느 쪽을 믿어야 할지 모른다.
#
# 이건 교열로 고쳐진다. 한 장을 버려야 하는 _lint_card_overlap과 달리
# 어긋난 구절 하나를 지우거나 시점을 밝히면 되므로 _writing_lints_for에 넣는다.
#
# 좁게 시작한다. 방향이 분명하고 하루 안에 뒤집힐 수 없는 것만 본다. 넓히면
# 매일 오탐이 떠서 교열이 엉뚱한 자리를 손대고, 그게 품질을 더 떨군다.
_CONTRA_PAIRS = [
    ("달러", "강세", "약세"),
    ("원화", "강세", "약세"),
    ("엔화", "강세", "약세"),
    ("위안", "강세", "약세"),
]

# 주어 뒤 이 거리 안에 방향 낱말이 와야 그 주어의 방향으로 본다.
# "달러 약세"(0) · "달러가 약세로"(2) · "달러는 강세를"(2) 를 담고,
# "달러를 원화로 바꾸는 물량" 처럼 방향과 무관한 문장은 안 집는다.
_CONTRA_SPAN = 12

# 둘 다 말해도 맞는 경우. 흐름이 바뀐 이야기거나 시점이 다른 이야기다.
# 이게 없으면 "강세가 꺾이며 약세로 돌아섰다" 같은 정상 문장이 매일 걸린다.
#
# **면제 표지는 뜻이 분명한 것만 둔다.** 거짓 경고는 사람이 읽고 넘기면 되지만
# 거짓 면제는 진짜 모순을 조용히 통과시킨다. 그래서 "~지만"처럼 아무 데나
# 붙는 연결어미는 넣지 않았다. 그걸 넣으면 12/8 같은 카드도 새어나간다.
_CONTRA_TURN = (
    "돌아서", "돌아섰", "전환", "반전", "꺾", "되돌", "바뀌", "뒤집",
    "었다가", "았다가",
    "어제", "지난", "그동안", "그간", "최근까지", "올해 초", "직전까지",
    "까지는", "이번 주 들어", "오늘은",
)

# 표지를 찾는 구간은 두 방향 낱말 사이보다 조금 넓다. 시점 표지는 앞에 붙고
# ("어제까지 달러 강세였는데"), 전환 표지는 뒤에 붙는다
# ("달러 약세로 전환됐습니다"). 사이만 보면 둘 다 놓친다.
_CONTRA_TURN_BEFORE = 20
_CONTRA_TURN_AFTER = 15


def _directions_in(text: str, subject: str, up: str, down: str) -> dict[str, int]:
    """본문에서 그 주어가 어느 방향으로 쓰였는지, 처음 나온 자리와 함께.

    주어 구간은 **다음 주어가 나오면 거기서 끊는다.** 안 끊으면 원인 사슬을
    설명하는 자리가 매일 걸린다 - "달러 강세 → 원화 약세"에서 뒤쪽 약세는
    달러 것이 아니라 원화 것인데, 거리로만 보면 달러의 방향으로 집힌다.
    지난 27편으로 재보니 오탐 3건이 전부 이 모양이었다 (11/9·11/16·11/30
    뉴스의 "직장인이 알아야 하는 이유" 설명 문단).
    """
    others = [p[0] for p in _CONTRA_PAIRS if p[0] != subject] + ["→"]
    found = {}
    start = 0
    while True:
        i = text.find(subject, start)
        if i < 0:
            return found
        start = i + len(subject)
        window = text[start:start + _CONTRA_SPAN]
        cut = len(window)
        for o in others:
            k = window.find(o)
            if k >= 0:
                cut = min(cut, k)
        window = window[:cut]
        for d in (up, down):
            j = window.find(d)
            if j >= 0 and d not in found:
                found[d] = start + j
    return found


def _lint_contradiction(report_data: dict) -> list[str]:
    """한 카드 안에서 같은 것을 두 방향으로 말하면 알린다."""
    out = []
    cards = [c for c in (report_data.get("news_cards") or []) if isinstance(c, dict)]
    for n, card in enumerate(cards, 1):
        text = " ".join(_card_sentences(card))
        if not text:
            continue
        for subject, up, down in _CONTRA_PAIRS:
            found = _directions_in(text, subject, up, down)
            if len(found) < 2:
                continue
            a, b = sorted(found.items(), key=lambda kv: kv[1])
            around = text[
                max(0, a[1] - _CONTRA_TURN_BEFORE):
                b[1] + len(b[0]) + _CONTRA_TURN_AFTER
            ]
            if any(w in around for w in _CONTRA_TURN):
                continue  # 흐름이 바뀐 이야기다 - 모순이 아니다
            out.append(
                f"뉴스{n} - {subject} {a[0]}와 {subject} {b[0]}를 함께 말한다. "
                f"같은 날 둘 다일 수는 없다. 틀린 쪽을 지우거나, 시점이 다르면 "
                f'언제인지 밝힌다: "...{text[max(0, a[1] - 18):b[1] + len(b[0]) + 4]}..."'
            )
            break  # 한 카드에 한 번만 알린다
    return out


# 역접으로 이어 놓고 앞뒤가 같은 방향을 가리키는 문장을 찾는다.
# 2026-12-14 뉴스4: "OECD는 거래세를 낮추고 보유세를 높이라고 권고하고 있지만,
# 국회를 통과한 세제개편은 보유세 강화에 무게가 쏠렸습니다." 권고도 보유세를
# 올리라는 것이고 개편도 올린 것이라 '지만'이 설 자리가 없다. 대표님이 읽다가
# 걸렸다. 사실이 틀린 게 아니라 접속어만 틀린 자리라 교열이 고칠 수 있다.
_ADVERSATIVES = ("지만", "그러나", "하지만", "반면", "불구하고", "그런데도", "그럼에도")

# 방향을 드러내는 낱말. 올림/내림 두 쪽만 본다. 세금·금리·규제처럼 "올린다
# 내린다"로 말하는 것들이 걸리라고 고른 어휘다.
_ADV_DIRS = (
    ("올림", ("높이", "높였", "올리", "올랐", "올린", "올렸", "인상", "강화",
              "확대", "상향", "늘리", "늘렸", "늘었", "증가")),
    ("내림", ("낮추", "낮췄", "내리", "내렸", "내린", "인하", "완화", "축소",
              "하향", "줄이", "줄였", "줄었", "감소")),
)
# 방향 낱말 앞 이만큼에서 대상을 찾는다. "보유세를 높이는" -> 보유세
_ADV_BACK = 14
_ADV_JOSA = ("으로", "에서", "까지", "부터", "를", "을", "은", "는", "이", "가",
             "의", "에", "도", "만", "과", "와", "로")
# 따옴표 안은 남의 말이지 글쓴이의 주장이 아니다. 이 한 줄이 오탐을 없앤다.
# 11/17 뉴스: "구찌는 가격을 내렸지만 ... '가격 인하가 브랜드 가치를
# 훼손한다'는 우려에 신중한 태도" - 뒤쪽 '가격 인하'는 인용이라 역접은 멀쩡하다.
_ADV_QUOTE = re.compile(r"['\"\u2018\u201c][^'\"\u2019\u201d]{0,120}['\"\u2019\u201d]")


def _adv_strip_josa(word: str) -> str:
    for j in _ADV_JOSA:
        if len(word) > len(j) + 1 and word.endswith(j):
            return word[:-len(j)]
    return word


def _adv_pairs(side: str) -> set[tuple[str, str]]:
    """한쪽 절에서 (대상, 방향)을 모은다. 따옴표 안은 센다 치지 않는다."""
    quoted = [(m.start(), m.end()) for m in _ADV_QUOTE.finditer(side)]
    out: set[tuple[str, str]] = set()
    for direction, words in _ADV_DIRS:
        for w in words:
            k = 0
            while True:
                i = side.find(w, k)
                if i < 0:
                    break
                k = i + len(w)
                if any(a <= i < b for a, b in quoted):
                    continue
                before = re.findall(r"[가-힣]{2,}", side[max(0, i - _ADV_BACK):i])
                if not before:
                    continue
                term = _adv_strip_josa(before[-1])
                if len(term) >= 2:
                    out.add((term, direction))
    return out


def _lint_adversative(report_data: dict) -> list[str]:
    """'~지만'으로 이었는데 앞뒤가 같은 방향이면 알린다.

    같은 **대상**이 양쪽에 나오고 그 방향까지 같을 때만 센다. 방향만 같은 것은
    세지 않는다 - "미국이 금리를 올렸는데 코스피는 올랐어요"(12/10 멘트)는
    둘 다 '올림'이지만 대상이 달라 역접이 맞는 문장이다. 좁게 잡은 이유다.

    과거 지면 145편 29,587문장으로 재봤다. 걸린 것은 12/14 그 문장 하나뿐이다.
    """
    out = []
    cards = [c for c in (report_data.get("news_cards") or []) if isinstance(c, dict)]
    for n, card in enumerate(cards, 1):
        for sent in _card_sentences(card):
            for mark in _ADVERSATIVES:
                i = sent.find(mark)
                if i < 0:
                    continue
                left, right = sent[:i], sent[i + len(mark):]
                if len(left) < 6 or len(right) < 6:
                    continue
                same = _adv_pairs(left) & _adv_pairs(right)
                if not same:
                    continue
                term, direction = sorted(same)[0]
                out.append(
                    f"뉴스{n} - 역접('{mark}')인데 앞뒤가 같은 방향이다. "
                    f"앞도 뒤도 '{term} {direction}'을 말한다. 역접을 빼고 같은 "
                    f"방향으로 잇거나, 정말 어긋나는 대목이 있으면 그것을 "
                    f'밝힌다: "{sent.strip()[:90]}..."'
                )
                break
    return out


def _lint_early_rerun(report_data: dict, pending_items: list[dict]) -> list[str]:
    """결론 날짜가 아직 오지 않은 사건을 그 전에 또 실었는지 본다.

    `_lint_repeat_across_days`는 "이틀 연속이 상한"만 본다. 그래서 하루
    걸러 실으면 안 걸리고, 결론 발표일 직전까지 예고만 반복할 수 있다.
    2026-12-07에 12/9 FOMC가 12/2에 이어 다시 실렸는데, 결론은 12/10
    새벽(한국시각)이다. 12/8·12/9에 또 실으면 독자는 같은 예고를 네 번
    읽고, 정작 결과가 나오는 12/10에는 "또 그 얘기"가 된다.

    그래서 **예고한 날짜가 오기 전에는 그 사건을 다시 싣지 않는다.**
    판정은 아직 날짜가 안 된 팔로업으로 한다. 결론일 당일에는 그 팔로업이
    꺼내지므로 여기 걸리지 않고, `_lint_repeat_across_days`의 면제를 받는다.

    짝인 두 린트와 같이 교열에 넣지 않는다. 한 장을 버려야 고쳐지는
    지적이라 모델에게 돌려주면 없는 뉴스를 지어낸다.
    """
    cards = [c for c in (report_data.get("news_cards") or []) if isinstance(c, dict)]
    if not cards or not pending_items:
        return []
    out = []
    for i, card in enumerate(cards, 1):
        mine = _title_terms(str(card.get("title") or ""))
        if not mine:
            continue
        for it in pending_items:
            if not isinstance(it, dict):
                continue
            shared = _followup_shared(mine, str(it.get("note") or ""))
            if len(shared) >= _CROSS_DAY_EXEMPT_TERMS:
                words = "·".join(sorted(shared))
                out.append(
                    f"뉴스{i} - 결론은 {it.get('date')}에 나온다 ({words}). "
                    f"그날까지는 싣지 않는다 - 결과가 나오는 날 자리를 준다"
                )
                break
    return out


def _lint_followup_missed(due_items: list[dict], report_data: dict) -> list[str]:
    """오늘 꺼낸 팔로업이 본문에 실리지 않았으면 알린다.

    꺼낸 항목은 쓰였든 아니든 그날 닫는다. 안 닫으면 매일 따라붙어 프롬프트가
    불어나기 때문이다. 대신 놓친 것은 여기서 보이게 한다.
    """
    if not due_items:
        return []
    text = json.dumps(report_data, ensure_ascii=False)
    out = []
    for it in due_items:
        words = [
            w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", it.get("note", ""))
            if w not in _FU_STOPWORDS
        ]
        if words and not any(w in text for w in words):
            out.append(f'{it.get("date")} "{it.get("note", "")[:40]}" - 오늘 본문에 안 보인다')
    return out


# ── 겹침 점검 ───────────────────────────────────────────────────────
#
# 2026-12-01 대표님: "5개가 서로 겹치는건 없어야한다". 그날 1번 "코스피 나흘째
# 상승"의 본문이 반등 배경으로 "역대 최대 반도체 수출 발표"를 들었고, 그게
# 2번 카드의 제목이었다. 2번의 why는 거꾸로 "수출 호조는 코스피 반등의 근거"로
# 닫았다. 한 사건을 두 칸에 나눠 쓴 것이고, 독자는 두 번째 칸에서 "아까 봤는데"가
# 된다. 다섯 칸짜리 지면에서 한 칸을 잃는 셈이다.
#
# 재는 방법은 하나다. **A 카드의 한 문장 안에 B 카드 제목의 낱말이 세 개 이상
# 들어가는가.** 한 문장으로 좁히는 게 핵심이다. 카드 전체로 넓혀서 세봤더니
# "미국"·"추가"처럼 그날 지면에 흩어진 말까지 세어 12/1 1번↔5번(코스피↔FOMC)도
# 걸렸다. 그 둘은 분야만 같고 다른 사건이라 걸려서는 안 된다.
#
# ★ key_numbers에 같은 숫자가 있는지는 일부러 보지 않는다. 기준금리 3.25%처럼
#   여러 카드에 맥락으로 정당하게 들어가는 숫자가 있어서 오탐이 더 많다.
#   숫자 쪽 판단은 프롬프트(STEP 2-2)에 맡긴다.
_OVERLAP_MIN_TERMS = 3
_TITLE_TERM_RE = re.compile(r"[가-힣A-Za-z]{2,}")
# 제목 끝의 서술어는 사건의 이름이 아니다 ("…인가 늦출 수 있어요"의 "있어요").
_TITLE_PRED_TAILS = ("요", "다", "까", "죠", "네")


def _title_terms(title: str) -> set[str]:
    """제목에서 사건을 가리키는 낱말만."""
    return {
        t for t in _TITLE_TERM_RE.findall(title or "")
        if not t.endswith(_TITLE_PRED_TAILS)
    }


def _card_sentences(card: dict) -> list[str]:
    """카드 본문 + why를 문장 단위로. 한 문장 안의 겹침만 세기 위한 것이다."""
    body = card.get("body")
    if isinstance(body, str):
        body = [body]
    txt = " ".join(x for x in (body or []) if isinstance(x, str))
    txt += " " + (card.get("why_for_workers") or "")
    return [s for s in re.split(r"[.!?\n]", txt) if s.strip()]


def _lint_card_overlap(report_data: dict) -> list[str]:
    """다섯 장 중 두 장이 같은 사건을 다루면 알린다. 교열로는 못 고친다.

    고치는 길은 한 장을 버리고 다른 뉴스로 채우는 것인데, 교열 단계는 글만
    손대므로 여기서 지적하면 없는 뉴스를 지어내게 된다. _lint_followup_missed와
    같은 이유로 _writing_lints_for에 넣지 않고 사람에게만 띄운다.
    """
    cards = [c for c in (report_data.get("news_cards") or []) if isinstance(c, dict)]
    if len(cards) < 2:
        return []
    terms = [_title_terms(c.get("title", "")) for c in cards]
    # 그날 지면의 공통 어휘는 사건의 이름이 아니다. 제목 셋 이상에 나오면 뺀다.
    seen = Counter(t for s in terms for t in s)
    terms = [{t for t in s if seen[t] < 3} for s in terms]
    sentences = [_card_sentences(c) for c in cards]

    out = []
    for i, j in itertools.combinations(range(len(cards)), 2):
        best = (0, "", "", i)  # (낱말 수, 겹친 낱말, 그 문장, 쓴 카드)
        for a, b in ((i, j), (j, i)):
            for s in sentences[a]:
                hit = sorted(t for t in terms[b] if t in s)
                if len(hit) > best[0]:
                    best = (len(hit), "·".join(hit), s.strip(), a)
        if best[0] >= _OVERLAP_MIN_TERMS:
            out.append(
                f"뉴스{i + 1}·뉴스{j + 1}이 같은 사건으로 보인다 - "
                f"뉴스{best[3] + 1}이 상대 제목의 말 {best[0]}개({best[1]})를 "
                f'한 문장에 쓴다: "{best[2][:44]}"'
            )
    return out


def _lint_pushy(report_data: dict) -> list[tuple[str, str]]:
    """발행물 본문에서 권유 투를 찾아낸다.

    막지는 않는다. 톤 판단에는 오탐이 있고, 오탐 하나로 발행을 멈추면
    브리핑이 안 나가는 쪽이 더 큰 손해다. 대신 보이게 만든다.
    상품 블록(ladder·trigger)은 대상이 아니다. 거기는 권유가 제 일이다.
    """
    hits = []

    def scan(where: str, text) -> None:
        if not text:
            return
        if isinstance(text, (list, tuple)):
            for t in text:
                scan(where, t)
            return
        if not isinstance(text, str):
            return
        words = _PUSHY_INVEST if where == "group_note" else _PUSHY
        for bad in words:
            if bad in text:
                hits.append((where, bad))

    for i, card in enumerate(report_data.get("news_cards") or [], 1):
        scan(f"뉴스{i}.body", card.get("body"))
        scan(f"뉴스{i}.why", card.get("why_for_workers"))
    scan("insight", (report_data.get("insight") or {}).get("body")
         if isinstance(report_data.get("insight"), dict) else report_data.get("insight"))
    exp = report_data.get("explainer") or {}
    scan("explainer", exp.get("body") if isinstance(exp, dict) else exp)
    scan("group_note", report_data.get("group_note"))
    return hits


def _flag_kakao_failure(exc: Exception) -> None:
    """카톡 실패를 Actions 밖에서도 보이게 만든다.

    카톡은 best-effort라 실패해도 브리핑·그룹톡은 정상 발송된다. 그래서 예전엔
    성공한 실행 로그 속 warning 한 줄로 끝났고, 아무도 안 봤다. 2026-10-20
    토큰 교체로 10/21·10/22 이틀이 조용히 묵음이 됐는데 로그에는 매일
    "⚠️ 카카오톡 알림 실패"가 찍혀 있었다.

    annotation은 눈에 띄게 해주고, kakao_failed 출력은 워크플로가 **publ
    발송을 모두 마친 뒤에** job을 실패시켜 알림 메일을 띄우는 데 쓴다.
    구독자 발송을 막지 않으면서 사람에게 닿는 유일한 경로다.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    print(f"::error title=카카오톡 알림 실패::{exc}", flush=True)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("kakao_failed=true\n")


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


# state/는 팔로업 창고다. docs/만 커밋하면 다음 날 컨테이너에서 사라져서
# "그 날 확인하자"던 약속이 매일 리셋된다.
_COMMIT_PATHS = ["docs/", "state/"]


def _by_target(groups: dict[str, list[str]]) -> dict[str, int]:
    """지적을 가리키는 대상별로 센다. 교열 전후를 항목 단위로 비교하려는 것.

    2026-11-30: 교열이 전체 건수는 7 -> 6으로 줄이면서 그룹톡 멘트는
    "짚어봤습니다!"에서 "짚어봤습니다."로 **더 나쁘게** 바꿨다. 총합만
    보면 통과한다. 그래서 항목별로 본다.
    """
    counts: dict[str, int] = {}
    for title, msgs in groups.items():
        for msg in msgs:
            if title == "그룹톡 멘트 마무리":
                key = "group_note"
            elif msg.startswith("explainer"):
                key = "explainer"
            elif msg.startswith("insight"):
                key = "insight"
            else:
                m = re.match(r"뉴스(\d+)", msg)
                key = f"card{int(m.group(1)) - 1}" if m else "_global"
            counts[key] = counts.get(key, 0) + 1
    return counts


def _write_meta(report_data: dict, date_str: str) -> None:
    """그룹톡 멘트와 트리거 기록. publ-post.yml이 읽는 파일이다.

    ★ summary가 아니라 report_data에서 가져온다. summary는 교열 전 원고라
      여기서 읽으면 교열 결과가 그룹톡에는 영영 반영되지 않는다
      (2026-11-30에 잡은 버그).
    """
    group_note = (report_data.get("group_note") or "").strip()
    meta_path = ROOT / "docs" / "archive" / f"{date_str}-meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    _trig = report_data.get("trigger")
    meta_path.write_text(
        json.dumps({
            "date": date_str,
            "group_note": group_note,
            # 다음 발행이 주간 상한을 세려면 이 기록이 있어야 한다.
            "trigger": ({"p": _trig["code"], "news_index": _trig["news_index"]}
                        if _trig else None),
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if group_note:
        logger.info("  ✓ [meta] 그룹톡 멘트 %d자: %s", len(group_note), meta_path.name)
    else:
        logger.warning("  ! group_note 비어있음 - 그룹톡은 기본 문구만 발송됨")


def _render_all(report_data: dict, date_str: str) -> None:
    """full + share + share-inline 렌더와 저장."""
    share_html: str | None = None
    for mode in ("full", "share"):
        html = render_report.render(report_data, mode=mode)
        if mode == "share":
            share_html = html
        paths = render_report.save(
            html, date_str, mode=mode, also_index=(mode == "full")
        )
        for label, p in paths.items():
            try:
                rel = p.relative_to(ROOT)
            except ValueError:
                rel = p
            logger.info("  ✓ [%s] %s: %s", mode, label, rel)

    # 4b) share.html → 인라인 강화 버전 저장 (블로그·티스토리 붙여넣기용, 카톡 링크 대상)
    if share_html:
        try:
            inline_html = build_inline.build_inline(
                share_html, base_url=f"{PAGES_BASE}/"
            )
            inline_path = ROOT / "docs" / "archive" / f"{date_str}-share-inline.html"
            inline_path.write_text(inline_html, encoding="utf-8")
            logger.info(
                "  ✓ [share-inline] %s (%d KB)",
                inline_path.relative_to(ROOT),
                len(inline_html) // 1024,
            )
        except Exception as exc:
            logger.warning("  ⚠️  인라인 변환 실패 (원본 share는 정상): %s", exc)


def _writing_lints_for(report_data: dict, date_str: str) -> dict[str, list[str]]:
    """글 점검 한 묶음. run()과 revise_only()가 같은 자를 써야 한다."""
    return {
        "그룹톡 멘트 마무리": _lint_group_note(
            report_data.get("group_note") or "",
            [n for _, n in sm.recent_group_notes(limit=5, exclude_date=date_str)],
        ),
        "권유 투 표현": [f'{w} - "{b}"' for w, b in _lint_pushy(report_data)],
        "종결어미 쏠림": (
            _lint_para_tails(report_data)
            + _lint_endings(report_data)
            + _lint_body_bang(report_data)
            + _lint_choppy_tails(report_data)
        ),
        "멋 부린 말": _lint_fancy_words(report_data) + _lint_newspaper_idioms(report_data),
        # 앞뒤가 안 맞는 것은 교열로 고쳐진다 - 구절 하나를 지우거나 시점을
        # 밝히면 되고, 새 뉴스를 찾아올 필요가 없다.
        "앞뒤가 안 맞음": (
            _lint_contradiction(report_data)
            + _lint_adversative(report_data)
        ),
        "맺음 점검": (
            _lint_flat_closing(report_data)
            + _lint_closing_tic(report_data)
            + _lint_insight_closing(report_data)
            + _lint_why_bang(report_data)
            + _lint_bang_on_bad_news(report_data)
        ),
    }


def _revise_step(report_data: dict, groups: dict, issues: list[str], lints_fn) -> dict:
    """걸린 자리를 모델에게 돌려줘 고쳐 받는다. 무슨 일이 있어도 발행은 막지 않는다.

    처음에는 API 호출만 try로 감쌌는데, apply_revision·revert_targets·deepcopy가
    바깥에 남아 있었다. 이 단계는 렌더보다 앞이라 거기서 터지면 브리핑이 통째로
    안 나간다. 품질 장치가 발행을 막는 것은 어떤 품질 문제보다 비싸다.
    """
    try:
        logger.info("글 점검 %d건 - 모델에게 그 자리만 고쳐달라고 한다", len(issues))
        for msg in issues:
            logger.info("       %s", msg)

        snapshot = copy.deepcopy(sm._writing_surface(report_data))
        before_counts = _by_target(groups)
        fixed, why = sm.revise(report_data, issues)
        logger.info("교열 결과: %s", why)
        if why != "교열 반영":
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(f"::warning title=교열 미반영::{why}", flush=True)
            return groups

        sm.apply_revision(report_data, fixed)
        after = lints_fn()
        # 항목별로 더 나빠진 곳은 원래 글로 되돌린다.
        worse = [k for k, n in _by_target(after).items() if n > before_counts.get(k, 0)]
        if worse:
            logger.warning("교열이 더 나쁘게 만든 곳 - 되돌린다: %s", ", ".join(worse))
            sm.revert_targets(report_data, snapshot, worse)
            after = lints_fn()
        logger.info("교열 뒤 남은 지적: %d건 (고치기 전 %d건)",
                    sum(len(v) for v in after.values()), len(issues))
        return after
    except Exception:  # noqa: BLE001
        logger.exception("교열 단계에서 터졌다 - 원고 그대로 발행한다")
        try:
            return lints_fn()
        except Exception:  # noqa: BLE001
            return groups


def _safe(fn, fallback, what: str):
    """있으면 좋은 기능이 발행을 막지 못하게 한다.

    브리핑이 안 나가는 쪽이 어떤 품질 문제보다 비싸다. 품질 장치(팔로업·교열)는
    전부 이 원칙 아래 둔다.
    """
    try:
        return fn()
    except Exception:  # noqa: BLE001
        logger.exception("%s에서 터졌다 - 건너뛴다", what)
        return fallback


def _git_commit_push(repo: Path, date_str: str, *, dry_run: bool) -> bool:
    status = _git(["status", "--porcelain", *_COMMIT_PATHS], cwd=repo).stdout.strip()
    if not status:
        logger.info("git: docs/·state/에 변경사항 없음 — skip")
        return False
    if dry_run:
        logger.info("git (dry-run) 변경 파일:\n%s", status)
        return False
    _git(["add", *_COMMIT_PATHS], cwd=repo)
    msg = f"chore: Daily Brief {date_str}"
    r = _git(["commit", "-m", msg], cwd=repo)
    if r.returncode != 0:
        logger.error("git commit 실패: %s", r.stderr)
        return False
    push = _git(["push"], cwd=repo)
    if push.returncode != 0:
        logger.error("git push 실패: %s", push.stderr)
        return False
    logger.info("✅ git push 완료: %s", msg)
    return True


# ── 메인 ────────────────────────────────────────────────────────────


def run(
    *,
    use_search: bool = True,
    save_intermediate: bool = True,
    push: bool = False,
    dry_run_push: bool = False,
    notify: bool = True,
    force: bool = False,
    revise: bool = True,
) -> dict | None:
    now = _kst_now()
    date_str = now.strftime("%Y-%m-%d")

    # Idempotent: 같은 날 archive 있으면 skip (workflow_dispatch는 --force로 우회)
    archive_path = ROOT / "docs" / "archive" / f"{date_str}.html"
    if archive_path.exists() and not force:
        logger.info(
            "=== %s 보고서 이미 존재 — skip (재생성하려면 --force) ===", date_str
        )
        return None

    logger.info("=== 손경제 Daily Brief 파이프라인 시작 (%s) ===", date_str)
    out_dir = ROOT / "out"
    out_dir.mkdir(exist_ok=True)

    # 1) RSS
    logger.info("[1/4] MBC 손경제 RSS 가져오는 중...")
    try:
        episode = fetch_rss.fetch_latest_episode()
    except fetch_rss.NoRegularEpisode as exc:
        # 연휴 등으로 정규 방송이 없는 날은 주말과 똑같이 발행하지 않는다.
        # 오류가 아니므로 정상 종료한다 (대표님 방침 2026-09-24).
        logger.info("=== %s 정규 방송분 없음 - 발행하지 않습니다 ===", date_str)
        logger.info("    사유: %s", exc)
        return None
    logger.info("  ✓ %s", episode.title)
    episode_dict = asdict(episode)
    if save_intermediate:
        (out_dir / "episode.json").write_text(
            json.dumps(episode_dict, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # 2) 경제지표
    logger.info("[2/4] 경제지표 7개 수집 중...")
    ind_data = fetch_indicators.fetch_all()
    if ind_data["errors"]:
        logger.warning("  일부 지표 실패: %s", list(ind_data["errors"].keys()))
    if save_intermediate:
        (out_dir / "indicators.json").write_text(
            json.dumps(ind_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # 3) Claude API 통합 호출
    #    지난 브리핑에서 "이 날 보자"고 예고한 게 있으면 프롬프트 맨 뒤에 붙인다.
    # 팔로업은 "있으면 좋은 것"이다. 여기서 터져서 브리핑이 안 나가면 안 된다.
    fu_items, fu_due = [], []
    try:
        # 파일에 이미 쌓인 중복을 먼저 치운다. merge가 막아주지만, 막기 전에
        # 들어온 것이 남아 있다. 2026-12-09 아침에 12/10 FOMC 예약이 세 개였다.
        fu_items = fu.dedupe(fu.load())
        fu_due = fu.due(fu_items, date_str)
        if fu_due:
            logger.info("팔로업 %d건을 오늘 프롬프트에 넣는다:", len(fu_due))
            for it in fu_due:
                logger.info("       %s - %s", it.get("date"), it.get("note", "")[:50])
    except Exception:  # noqa: BLE001
        logger.exception("팔로업을 꺼내지 못했다 - 없는 셈 치고 간다")
        fu_items, fu_due = [], []

    # 대표님이 "이건 다뤄줘"라고 적어둔 소재도 같이 꺼낸다. 하루 한 개다.
    pk_items, pk_due = [], []
    try:
        pk_items = pk.load()
        pk_due = pk.due(pk_items, date_str)
        for it in pk_due:
            logger.info("지정 소재를 오늘 프롬프트에 넣는다: %s (자리: %s)",
                        it.get("topic", "")[:50], it.get("slot"))
    except Exception:  # noqa: BLE001
        logger.exception("지정 소재를 꺼내지 못했다 - 없는 셈 치고 간다")
        pk_items, pk_due = [], []

    logger.info("[3/4] Claude API 통합 요약 (news 5 + insight + explainer + ideas + outlook)...")
    summary = sm.summarize(
        episode_dict,
        ind_data,
        use_web_search=use_search,
        # ★ 오늘 꺼낼 것(due) 뒤에 아직 날짜가 안 온 예약(pending)도 붙인다.
        #   안 붙이면 모델은 자기가 "12/10에 결론"이라고 적어둔 걸 오늘 못 본다.
        #   날짜를 모르면 "그 날짜까지 참아라"를 지킬 방법이 없다.
        followup_block=_safe(
            lambda: fu.as_prompt_block(fu_due, date_str)
            + fu.as_pending_block(fu.pending(fu_items, date_str), date_str),
            "", "팔로업 블록",
        ),
        pick_block=_safe(lambda: pk.as_prompt_block(pk_due, date_str), "", "지정 소재 블록"),
    )
    if save_intermediate:
        (out_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    meta = summary.get("_meta", {})
    logger.info(
        "  ✓ model=%s, in=%s, out=%s, news=%d, ideas=%d",
        meta.get("model"),
        meta.get("input_tokens"),
        meta.get("output_tokens"),
        len(summary.get("news_cards", [])),
        len(summary.get("rabbithat_ideas", [])),
    )

    # 4) 데이터 모델 정리 (new spec) + 렌더
    logger.info("[4/4] 보고서 데이터 조립 + HTML 렌더 (full + share)...")
    report_data = {
        "date": date_str,
        "date_kr": _date_kr(now),
        "headline": "",  # 현재는 헤더 fallback에 의존, 추후 LLM에서 채울 수 있음
        "episode": {
            "title": episode.title,
            "description": episode.description,
            "audio_url": episode.audio_url,
            "pub_date": episode.pub_date,
        },
        "indicators": _adapt_indicators_block(ind_data),
        "base_rates": _adapt_base_rates(ind_data, summary.get("policy_outlook") or {}),
        "news_cards": summary.get("news_cards", []),
        "insight": summary.get("insight", ""),
        "explainer": summary.get("explainer"),
        "rabbithat_ideas": summary.get("rabbithat_ideas", []),
        "group_note": summary.get("group_note", ""),
        "generated_at": now.strftime("%Y-%m-%d %H:%M KST"),
    }

    # 4-0) 상품 블록. 사다리는 매일, 기사 트리거는 조건이 맞는 날만.
    report_data["ladder"] = products.ladder_items(date_str)
    report_data["trigger"] = products.pick_trigger(
        report_data.get("news_cards") or [], date_str
    )

    # 4-1) 글 점검. 발행을 막지는 않는다.
    #
    # 린트는 다 쓰고 난 뒤에 돈다. 그래서 경고를 사람에게 띄워봐야 이미 늦다
    # (2026-11-30 대표님 지적: "이미 발행되고 경고문구가 나한테 떠봤자").
    # 경고를 모델에게 돌려주고 그 자리만 고쳐 받는다. 한 번까지만.
    def _writing_lints() -> dict[str, list[str]]:
        return _writing_lints_for(report_data, date_str)


    def _report(groups: dict[str, list[str]]) -> None:
        for title, msgs in groups.items():
            if not msgs:
                continue
            logger.warning("  ⚠️  %s %d건:", title, len(msgs))
            for msg in msgs:
                logger.warning("       %s", msg)
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(f"::warning title={title} {len(msgs)}건::{' / '.join(msgs)}", flush=True)

    # ★ 어제 제목을 고쳐 쓴 카드는 여기서 갈아끼운다. **교열보다 먼저** 한다.
    #   뒤에 하면 새로 들어온 카드만 교열을 못 받아 혼자 거칠게 나간다.
    _safe(lambda: _swap_copied_cards(
        report_data,
        sm.recent_news_titles(exclude_date=date_str),
        fu_due, episode_dict, date_str, use_search,
    ), None, "재탕 카드 교체")

    # 기계가 확실히 고칠 수 있는 것부터 고친다. 모델의 한 번뿐인 교열 기회를
    # 부호 하나에 쓰지 않기 위해서다.
    for line in _safe(lambda: _autofix(report_data), [], "자동 교정"):
        logger.info("자동 교정 - %s", line)

    groups = _writing_lints()
    flat_issues = [m for msgs in groups.values() for m in msgs]

    groups = _revise_step(report_data, groups, flat_issues, _writing_lints) \
        if (flat_issues and revise) else groups

    _report(groups)

    # 다섯 장이 서로 겹치는지. 이것도 교열으로 못 고친다 - 한 장을 버리고
    # 다른 뉴스로 채워야 하는 일이라 사람이 본다.
    overlap = _lint_card_overlap(report_data)
    if overlap:
        logger.warning("  ⚠️  카드끼리 겹침 %d건:", len(overlap))
        for msg in overlap:
            logger.warning("       %s", msg)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=카드 겹침 {len(overlap)}건::{' / '.join(overlap)}", flush=True)

    # 어제·그제 지면과의 겹침. 하루 안에서의 겹침과 같은 취급이다.
    # fu_due를 넘기는 이유: 오늘이 결론 나는 날이면 재탕이 아니다.
    repeats = _safe(lambda: _lint_repeat_across_days(
                        report_data,
                        sm.recent_news_titles(exclude_date=date_str),
                        due_items=fu_due,
                    ), [], "어제와 겹침")
    if repeats:
        logger.warning("  ⚠️  최근 발행본과 같은 사건 %d건:", len(repeats))
        for msg in repeats:
            logger.warning("       %s", msg)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=어제와 겹침 {len(repeats)}건::{' / '.join(repeats)}", flush=True)

    # 결론 날짜가 아직 안 온 사건을 미리 또 실었는지. 상한(이틀 연속)만으로는
    # 하루 걸러 실으면 안 걸려서 예고가 결론일까지 반복된다.
    early = _safe(
        lambda: _lint_early_rerun(report_data, fu.pending(fu_items, date_str)),
        [], "결론 전 재탕",
    )
    if early:
        logger.warning("  ⚠️  결론 전에 또 실은 사건 %d건:", len(early))
        for msg in early:
            logger.warning("       %s", msg)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=결론 전 재탕 {len(early)}건::{' / '.join(early)}", flush=True)

    # 팔로업 누락은 교열으로 못 고친다. 없는 뉴스를 지어내게 되기 때문이다.
    missed = _lint_followup_missed(fu_due, report_data)
    if missed:
        logger.warning("  ⚠️  예고해놓고 안 다룬 팔로업 %d건:", len(missed))
        for msg in missed:
            logger.warning("       %s", msg)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=팔로업 누락 {len(missed)}건::{' / '.join(missed)}", flush=True)

    pick_missed = _safe(lambda: _lint_pick_missed(pk_due, report_data), [], "지정 소재 누락")
    if pick_missed:
        logger.warning("  ⚠️  지정했는데 안 실린 소재 %d건:", len(pick_missed))
        for msg in pick_missed:
            logger.warning("       %s", msg)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=지정 소재 누락::{' / '.join(pick_missed)}", flush=True)

    # 오늘 꺼낸 것은 닫고, 오늘 새로 약속한 것은 받아 적는다.
    try:
        fu_items = fu.close(fu_items, fu_due, date_str)
        fu_new = fu.accept(summary.get("followups"), date_str)
        if fu_new:
            logger.info("팔로업 %d건 예약:", len(fu_new))
            for it in fu_new:
                logger.info("       %s - %s", it["date"], it["note"][:50])
        fu_items = fu.prune(fu.merge(fu_items, fu_new), date_str)
        # dry_run_push는 "커밋/푸시만 안 한다"는 뜻이라 파일은 그대로 쓴다.
        # 창고를 안 쓰면 다음 실행이 같은 항목을 또 꺼낸다.
        fu.save(fu_items)
    except Exception:  # noqa: BLE001
        logger.exception("팔로업을 갱신하지 못했다 - 발행은 그대로 간다")

    # 꺼낸 지정 소재는 그날 닫는다. 안 닫으면 매일 같은 소재가 따라붙는다.
    try:
        if pk_due:
            pk_items = pk.close(pk_items, pk_due, date_str)
        pk_items = pk.prune(pk_items, date_str)
        pk.save(pk_items)
    except Exception:  # noqa: BLE001
        logger.exception("지정 소재 창고를 갱신하지 못했다 - 발행은 그대로 간다")

    if save_intermediate:
        (out_dir / "report_data.json").write_text(
            json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # 4a) 그룹톡 멘트를 docs/로 저장.
    # publ-post.yml은 daily.yml과 별개 실행 = 별도 checkout이라, out_dir의 중간 JSON은
    # 보이지 않는다. docs/는 git commit 대상이므로 여기 두면 다음 워크플로우가 읽는다.
    # ★ summary가 아니라 report_data에서 가져온다. summary는 교열 전 원고라
    #   여기서 읽으면 교열 결과가 그룹톡에는 영영 반영되지 않는다.
    #   그룹톡으로 실제 나가는 건 이 meta.json이다 (2026-11-30에 잡은 버그).
    _write_meta(report_data, date_str)

    _render_all(report_data, date_str)

    # 5) git
    if push or dry_run_push:
        logger.info("[git] 커밋·푸시...")
        _git_commit_push(ROOT, date_str, dry_run=dry_run_push)

    # 6) 카카오톡 알림 (best-effort) — 영구 archive URL 사용
    if notify:
        # 공개 Pages 폐쇄(2026-08-19) - 카톡도 서명 만료 링크로 통일
        try:
            from pipeline.signed_link import signed_brief_url
        except ImportError:
            from signed_link import signed_brief_url
        # 링크는 공유본(share-inline) 하나만. 예전엔 "내 보고서"·"공유용" 두 줄을
        # 보냈지만 둘 다 같은 app 코드 k(=share-inline)라 내용이 동일했고,
        # 112자 URL이 두 번 들어가 카톡 200자 제한을 넘겨 뒤쪽이 잘렸다 (8/20 사고).
        share_url = signed_brief_url("k", date_str)
        logger.info("[kakao] 알림 전송 중 (서명 링크): %s", share_url)
        try:
            notify_kakao.notify_from_report(
                report_data, share_url, share_url=None
            )
            logger.info("  ✓ 카카오톡 알림 전송 완료")
        except Exception as exc:
            logger.warning("  ⚠️  카카오톡 알림 실패 (보고서 자체는 정상): %s", exc)
            _flag_kakao_failure(exc)

    logger.info("=== 완료 ===")
    return report_data


def revise_only(push: bool = False, dry_run_push: bool = False) -> dict | None:
    """원고를 다시 뽑지 않고 교열만 한 번 더 돌린다.

    쓸 자리가 하나 있다. 발행이 끝난 뒤 점검에 남은 지적을 보고 "저 한 자리만
    고치고 싶다"는 경우다. 전체 재생성은 뉴스 선택부터 달라져서 비교가 안 되고
    (12/1에 실제로 다섯 장이 전부 바뀌었다) 비용도 여덟 배다.

    out/report_data.json을 읽는다. 그래서 같은 머신에서 방금 돌린 날에만 쓸 수
    있다. 팔로업 창고는 건드리지 않는다 - 이미 그날 처리가 끝났기 때문이다.
    카카오톡도 보내지 않는다. 이미 나간 메시지의 링크가 가리키는 파일만 바뀐다.
    """
    src = ROOT / "out" / "report_data.json"
    if not src.exists():
        logger.error("out/report_data.json이 없다. 먼저 한 번 발행해야 한다")
        return None
    report_data = json.loads(src.read_text(encoding="utf-8"))
    date_str = report_data.get("date")
    if not date_str:
        logger.error("report_data에 date가 없다")
        return None
    logger.info("=== 교열만 다시 (%s) ===", date_str)

    def _lints() -> dict[str, list[str]]:
        return _writing_lints_for(report_data, date_str)

    for line in _safe(lambda: _autofix(report_data), [], "자동 교정"):
        logger.info("자동 교정 - %s", line)

    groups = _lints()
    flat = [m for msgs in groups.values() for m in msgs]
    if not flat:
        logger.info("점검에 걸린 자리가 없다. 고칠 게 없으니 그대로 둔다")
        return report_data

    groups = _revise_step(report_data, groups, flat, _lints)
    for title, msgs in groups.items():
        if not msgs:
            continue
        logger.warning("  ⚠️  %s %d건:", title, len(msgs))
        for msg in msgs:
            logger.warning("       %s", msg)

    (ROOT / "out" / "report_data.json").write_text(
        json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_meta(report_data, date_str)
    _render_all(report_data, date_str)
    if push or dry_run_push:
        logger.info("[git] 커밋·푸시...")
        _git_commit_push(ROOT, date_str, dry_run=dry_run_push)
    logger.info("=== 완료 ===")
    return report_data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-search", action="store_true", help="web_search 비활성화 (API 비용 절감)")
    parser.add_argument("--no-save", action="store_true", help="중간 JSON 저장 안 함")
    parser.add_argument("--push", action="store_true", help="git commit + push 실행")
    parser.add_argument("--dry-run-push", action="store_true", help="git 변경사항 확인만")
    parser.add_argument("--no-notify", action="store_true", help="카카오톡 알림 비활성화")
    parser.add_argument("--force", action="store_true", help="오늘 보고서가 이미 있어도 재생성")
    parser.add_argument("--no-revise", action="store_true",
                        help="글 점검에 걸려도 교열 재호출을 하지 않음 (API 1회 절약)")
    parser.add_argument("--revise-only", action="store_true",
                        help="원고를 다시 뽑지 않고 out/report_data.json에 교열만 "
                             "한 번 더 돌려 덮어쓴다 (카카오톡 미발송)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    try:
        if args.revise_only:
            revise_only(push=args.push, dry_run_push=args.dry_run_push)
            sys.exit(0)
        run(
            use_search=not args.no_search,
            save_intermediate=not args.no_save,
            push=args.push,
            dry_run_push=args.dry_run_push,
            notify=not args.no_notify,
            revise=not args.no_revise,
            force=args.force,
        )
    except Exception as exc:
        logger.exception("파이프라인 실패: %s", exc)
        sys.exit(1)
