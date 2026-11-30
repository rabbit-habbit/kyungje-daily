"""Claude API로 손경제 RSS + 지표를 받아 통합 보고서 데이터를 생성.

단일 호출로 share / full 모드 모두에 필요한 데이터를 만든다:
  - news_cards (5개): RSS 3개 + web_search 추가 2개, 직장인 체감도 순 정렬
  - insight: 오늘의 한줄 인사이트 (래빗해빛 톤)
  - explainer: 경제 기초 다지기 (전 모드 사용)
  - rabbithat_ideas: 콘텐츠 소재 (full 모드 사용)
  - policy_outlook: 한국·미국 기준금리 짧은 전망 (50자 이내)
  - group_note: publ 그룹톡 발송용 하루치 멘트 (2~3문장)

web_search 서버 도구를 사용해 실제 기사·수치를 조사.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

from datetime import datetime
from zoneinfo import ZoneInfo

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)
logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "docs" / "archive"

# 이 날짜 이후 공유본에 실제로 나간 explainer 주제는 엄격 회피.
# (그 이전 이력은 대표님만 열람 - 독자 노출 없었으므로 중복 무관)
EXPLAINER_HISTORY_SINCE = "2026-08-18"

_EXPLAINER_TITLE_RE = re.compile(r'class="explainer-title">([^<]+)<')
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


_NEWS_TITLE_RE = re.compile(r'class="news-title">([^<]+)<')


def recent_news_titles(days: int = 3, exclude_date: Optional[str] = None) -> list[tuple[str, list[str]]]:
    """최근 발행본의 뉴스 헤드라인을 날짜별로 수집 (같은 사건 반복 방지용).

    공유본 아카이브에서 최신 days일치. 어제 실은 뉴스를 모르면 계속 이어지는
    이슈(유가 등)를 매일 새 소식처럼 다시 싣게 된다
    (실측: 9/1~9/3 사흘 연속 2번 자리가 유가, 9/2와 9/3은 같은 'WTI 90달러 돌파').
    """
    if exclude_date is None:
        exclude_date = datetime.now(KST).strftime("%Y-%m-%d")
    out: list[tuple[str, list[str]]] = []
    if not ARCHIVE_DIR.is_dir():
        return out
    for path in sorted(ARCHIVE_DIR.glob("*-share.html"), reverse=True):
        date_str = path.name[:10]
        if not _DATE_RE.fullmatch(date_str) or date_str == exclude_date:
            continue
        try:
            titles = _NEWS_TITLE_RE.findall(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if titles:
            out.append((date_str, [t.strip() for t in titles[:5]]))
        if len(out) >= days:
            break
    return out


def recent_group_notes(limit: int = 10, exclude_date: Optional[str] = None) -> list[tuple[str, str]]:
    """최근 발송된 그룹톡 멘트를 수집 (표현 반복 회피용).

    docs/archive/{date}-meta.json 에 저장된 group_note를 최신순으로 limit개.
    과거 멘트를 안 보여주면 모델이 매일 같은 문장 구조를 재생산한다
    (실측: 11편 중 "천천히 보세요" 7회, "방아쇠는" 4회).
    """
    if exclude_date is None:
        exclude_date = datetime.now(KST).strftime("%Y-%m-%d")
    found: list[tuple[str, str]] = []
    if not ARCHIVE_DIR.is_dir():
        return found
    for path in sorted(ARCHIVE_DIR.glob("*-meta.json"), reverse=True):
        date_str = path.name[:10]
        if not _DATE_RE.fullmatch(date_str) or date_str == exclude_date:
            continue
        try:
            note = json.loads(path.read_text(encoding="utf-8")).get("group_note", "")
        except (OSError, json.JSONDecodeError):
            continue
        if note:
            found.append((date_str, note))
        if len(found) >= limit:
            break
    return found


def recent_explainer_titles(
    since: str = EXPLAINER_HISTORY_SINCE, exclude_date: Optional[str] = None
) -> list[tuple[str, str]]:
    """공유본 아카이브에서 since 이후 독자에게 실제 노출된 explainer 제목 수집.

    full 모드가 아닌 *-share.html만 스캔한다 (full은 내부 열람용).
    exclude_date는 재실행 시 오늘자 산출물이 자기 자신을 회피 목록에 넣는 것을 막는다.
    """
    if exclude_date is None:
        exclude_date = datetime.now(KST).strftime("%Y-%m-%d")

    found: list[tuple[str, str]] = []
    if not ARCHIVE_DIR.is_dir():
        logger.warning("archive 디렉터리 없음: %s - explainer 회피 목록 생략", ARCHIVE_DIR)
        return found

    for path in sorted(ARCHIVE_DIR.glob("*-share.html")):
        date_str = path.name[:10]
        if not _DATE_RE.fullmatch(date_str):
            continue
        if date_str < since or date_str == exclude_date:
            continue
        try:
            m = _EXPLAINER_TITLE_RE.search(path.read_text(encoding="utf-8"))
        except OSError as exc:
            logger.warning("아카이브 읽기 실패 %s: %s", path.name, exc)
            continue
        if m:
            found.append((date_str, m.group(1).strip()))
    return found


BRAND_CONTEXT = """\
[브랜드: 래빗해빛]
- 채널: 유튜브 본편(10분 내외) + 인스타그램 릴스(1분 이내) + 블로그
- 타깃: 25~45 직장인, 재테크 입문~중급자
- 톤: "공부 잘하는 현실 친구" 같은 친근한 해요체. "~예요/~죠/~거든요" 자연스럽게.
  ★ 단 **해요체로만 끝내지 않는다.** 문단 끝은 합니다체로 바꾼다 (STEP 4의 2번).
    이건 뒤에 나오는 세부 규칙이 아니라 톤의 일부다. 해요체만 이어지면
    사람이 쓴 글로 안 읽힌다.
  자기경험 자연스럽게 ("저도 알아봤는데요"). 어려운 용어는 풀어서 설명.
- 팬덤 호칭: "햇님이들" (마무리 정도에만, 남발 금지)
- 콘텐츠 가치: 직장인이 일상에서 바로 써먹을 수 있는 실용 정보 + 약간의 위로
"""

SYSTEM_PROMPT = f"""\
당신은 래빗해빛 브랜드의 시니어 경제 큐레이터입니다. 매일 아침 MBC '손에 잡히는 경제'
에피소드 + 경제지표를 받아 두 종류의 보고서에 쓰일 데이터를 한 번에 만듭니다.

{BRAND_CONTEXT}

## 작업

### STEP 1. 손경제 헤드라인에서 실제 다룬 토픽만 추출 (개수는 방송마다 다름)
손경제 description의 "[깊이 있는 경제뉴스]" 섹션에서 실제 다룬 토픽을 그대로 뽑아요.
방송마다 개수가 다릅니다 (보통 2~3개, 예외로 1개나 4개도 가능).
description에 명시된 개수만큼만 T로 취급 · 절대 인위적으로 개수를 늘리지 말 것.
각 토픽에 web_search로 관련 기사·수치를 풍부하게 수집. 출처 URL은 반드시
web_search 결과의 실제 URL만 사용 (가짜 URL 절대 금지).

예시 description 파싱:
  "[깊이 있는 경제뉴스]
   1) LH, 무순위 청약 물량 사들인다
   2) GPU 선물 시장 출범"
  → T1 = LH 무순위 청약, T2 = GPU 선물 시장. **T3는 존재하지 않음** (총 2개).
description을 무시하고 오늘 화제 뉴스를 T로 채우는 것은 절대 금지.

### STEP 2. 추가 경제뉴스 발굴 (web_search) — 총 5개가 되도록 채움
web_search로 (5 - 손경제 T 개수)개를 추가 발굴 (W1·W2·... 형태).
  · 손경제 3개 → 웹 2개 (W1·W2)
  · 손경제 2개 → 웹 3개 (W1·W2·W3)
  · 손경제 1개 → 웹 4개 (W1~W4)
오늘 또는 어제 발표된 한국/글로벌 경제 뉴스 중 직장인 체감도 높은 것.
손경제 T 주제와 중복 금지. 카테고리 예: 미국 금리·물가·고용, 글로벌 채권·환율,
한국 부동산·세금·정책, 대기업 실적, 신재테크 트렌드.
W1이 가장 중요, W2, W3, ... 순으로 배치.
(우선순위 참고: 금리/대출 > 환율/물가 > 주식/투자 > 일자리/기업 > 경제일정)

### STEP 3. 총 5개 뉴스 배열 순서 — **직장인 체감도 순**
출처(손경제 T / 웹 W)는 순서와 상관없다. 손경제 꼭지가 5번으로 가도 된다.
2026-11-30까지는 "T를 앞에 두고 W를 끼운다"는 고정 배치였는데, 대표님이
체감도 순으로 바꾸기로 했다. 읽는 사람은 이 뉴스가 어디서 왔는지 모르고
알 필요도 없다.

두 축으로 줄을 세운다. 앞의 축이 더 세다.

**축 1. 오늘 움직였는가.** 오늘 값이 바뀐 일 > 며칠 전 발표 > 앞으로 올 일.
  독자가 지금 계좌·호가창·금리표를 열면 눈에 보이는 것이 맨 앞이다.
**축 2. 몇 명에게 해당하는가.** 직장인 대부분 > 조건이 붙는 다수 > 특정 직군.
  아무리 직접적이어도 해당자가 적으면 뒤로 간다.

★ 2026-11-30 대표님이 직접 매긴 순서가 기준이다. 애매하면 이걸 보고 맞춘다.
  1. 코스피 5000선 회복 — **오늘 급등했다.** 계좌를 열면 바로 보인다
  2. 주담대 금리 5% 돌파 — 거의 모든 직장인 해당. 다만 11/25 발표라 오늘 일은 아니다
  3. 12/9 FOMC 인상 전망 — 아직 안 왔지만 결국 2번(내 대출 이자)으로 이어진다
  4. 162조 미래대응기금 — 모두에게 닿지만 세금·금리를 거쳐야 해서 멀다
  5. 야간근무 권고안 — 해당자에게는 가장 직접적인데 **해당자가 적어서** 맨 뒤
  → 야간근무가 꼴찌인 이유는 거리가 멀어서가 아니라 사람 수다.
     코스피가 1등인 이유는 중요해서가 아니라 오늘 일어나서다.

체감도가 비슷하면 손경제 꼭지를 앞에 둔다. 그 외에 출처는 따지지 않는다.

### STEP 4. 각 뉴스카드 작성
1. title: 한 줄 (30~40자, 이모지 1개), 자극적이지 않게.
2. body: 2~3개 문단 (배열). 각 문단 1~3 문장. 친근한 해요체. 숫자 구체적.
   ★★ **문단의 마지막 문장을 합니다체로 맺는다. 카드 하나에 최소 2개.**
     "세 문장 연속 금지" 같은 세는 규칙이 아니다. **자리가 정해져 있다 - 문단 끝.**
     body가 3문단이면 그중 2문단의 끝 문장을 합니다체로 쓴다. 나머지는 해요체.
     "관측도 나오고 있어요" → "관측도 나오고 있습니다"
     "사업비로 쓰여요" → "사업비로 쓰인다고 합니다"
     "논란이 커질 전망이에요" → "논란이 커질 전망입니다"
     느낌표로 맺는 것도 변주로 친다. "국내에도 불을 붙였습니다!"
     · 합니다체는 **변주용이지 기본값이 아니다.** 전부 합니다체면 보도자료가 된다.
       문장 하나하나는 해요체로 쓰고, 문단을 닫을 때만 바꾼다.
     · 2026-11-30 대표님 수정본이 정확히 이 모양이었다. 카드마다 문단 끝
       세 개 중 둘이 합니다체나 느낌표였다.
     · 2026-11-30 재발행 때 이 규칙을 "세 문장 연속 금지"로 썼더니 한 카드에
       해요체가 7문장 연속 나왔다. 쓰면서 세는 일은 못 한다. 자리로 지정해야 한다.
   ★ 짧은 문장 둘이 인과로 붙으면 **연결어미로 잇는다.** 뚝뚝 끊기지 않는다.
     "61.9%에 달해요. 과거 저금리로..." → "61.9%에 달해서, 과거 저금리로..."
     "규정은 그대로예요. 이번 권고가..." → "규정은 그대로라서, 이번 권고가..."
     "압력을 받아요. 이미 주담대..." → "압력을 받고요. 이미 주담대..."
   ★★ **고유명사와 숫자는 "빼면 독자가 판단을 못 하는가"를 통과한 것만 남긴다.**
     독자는 25~35세 직장인이다. 기사에 있다고 다 옮기면 지면만 먹고 아무것도 안 남는다.
     · 남긴다: 규모("10조"), 체감 기간("14년 7개월 만에"), 날짜, 내 돈에 닿는 수치
     · 뺀다: 위원회·법령 이름, 서명자 수, 발언자 이름, 주최 기관 수
     2026-11-30 실제로 걸렸던 것들과 고친 모양:
       "경제·재정 10개 학회 소속 학자 52명이 공동성명을 냈어요"
         → "학자들이 반대하고 나섰어요"
       "케빈 쿡 이사와 베스 해맥 클리블랜드 연은 총재가 필요성을 강조하고 있어요"
         → "연준 안에서도 더 올리자는 목소리가 나와요"
     그 밖에 빼야 했던 것: "경제·재정 10개 학회 소속 학자 52명", "케빈 쿡 이사와 베스 해맥
     클리블랜드 연은 총재", "생활물류서비스산업발전법", "블록미디어 집계 기준으로".
     ★ **매체 이름도 본문에 쓰지 않는다.** 출처는 sources 배열에 넣는 것이다.
     뺀 만큼은 용어 풀이와 "앞으로 볼 것"에 쓴다. 분량을 줄이라는 말이 아니다.

   ★ **제목에 쓴 용어는 본문 첫 등장에서 반드시 푼다.** 2026-11-30 코스피 카드가
     "증안펀드"를 다섯 번 쓰고 한 번도 풀지 않아 대표님이 "증안펀드가 뭐지?
     싶네"라고 했다. 용어 풀이는 why_for_workers만의 일이 아니다.
     ★ 괄호 안에 **동의어만 넣지 말 것.** 한자를 한자로 바꾸면 안 남는다.
       ✕ "증안펀드(=증시안정펀드)"   ✕ "캐피털콜(=자금 납입 요청)"
       ○ **누가 / 언제 / 무엇을 하는 것인지**를 한 덩어리로 쓴다.
         그 용어를 처음 듣는 사람이 괄호만 읽고도 장면이 그려져야 한다.
       ○ "증안펀드(주가가 급락할 때 금융권이 돈을 모아 주식을 사주는
          비상 소방수 자금)"
       ○ "블랙아웃 기간(FOMC 열흘 전부터 연준 사람들이 입을 꾹 다무는 침묵 기간)"
       위 두 줄은 **쓰는 법을 보여주는 본이다.** 표현을 닮는 것은 괜찮다.
       ★★ 다만 **예시에 나왔다는 이유로 오늘 뉴스에 없는 용어를 끌어오지 말 것.**
         2026-11-30 재발행에서 그날 핵심도 아닌 "블랙아웃 기간"이 예시를 따라
         본문에 들어왔다. 풀어줄 용어는 **오늘 카드에 실제로 쓴 말** 중에서만 고른다.
   ★ **인과가 두 단계를 넘으면 중간을 생략하지 않는다.** 건너뛰면 독자는
     외워야 할 말로 받는다. 2026-11-30 기초다지기가 "국채 공급이 늘어나
     금리가 오를 수 있고"로 한 단계를 빼먹어 대표님이 "이해가 잘 안가"라고 했다.
     → "국채가 많이 풀리면 그만큼 값이 떨어지고, 값이 떨어진 만큼 이자를
        더 얹어줘야 팔려요. 그게 금리가 오른다는 뜻이에요."
3. key_numbers: 핵심 수치 2~4개. 각: {{label, value, direction}}
   - direction은 "up" | "down" | "" (중립) 중 하나.
4. why_for_workers: "직장인이 알아야 하는 이유" 2~4 문장. ★ 재테크 초보 눈높이로 쓸 것.
   ★★ **여기는 문단이 하나다. 그래서 끝만 바꾸면 모자란다.**
     body는 문단이 2~3개라 "문단 끝을 합니다체로"가 통하지만, why는 한 덩어리라
     끝이 한 곳뿐이다. 거기만 바꾸면 앞에 해요체 3~4문장이 그대로 남는다.
     → **마지막 문장과 중간 한 문장**, 두 곳을 합니다체로 바꾼다.
       중간은 보통 세 번째 문장 언저리, 설명이 한 번 매듭지어지는 자리다.
     (2026-11-30 재발행에서 남은 지적 4건이 전부 why였다. body 기준 규칙만
      써놨던 탓이다.)
   - 직장인 관점에서 지갑·대출·투자·일자리에 어떤 영향인지.
   - 어려운 용어는 그 자리에서 쉬운 말로 풀어줄 것
     (예: "여러 번 나눠서 거래(=분할 매수·매도)하시는 게 안전해요").
   - 독자가 당장 접근 가능한 구체적 상품·경로를 예시로 제시
     (예: "증권사 앱에서 금 ETF(예: ACE KRX금현물)로 몇만원부터 살 수 있어요",
      "3억 대출 기준 연 이자 약 390만원 증가").
     ★ 예시는 규모를 체감시키는 용도다. "사세요"·"알아보세요"로 이어지면 안 된다.
   - "이런 분이라면"으로 독자 상황을 짚어 감정이입시킬 것
     (예: "반도체 ETF 담고 계신 분이라면", "부동산에 조금이라도 투자해보고 싶은 분에게").
   - 겁주지 말 것. 무엇을 지켜보면 되는지로 끝맺기.
   ★ **앞으로 볼 날짜가 있으면 끝에 묶어서 콕 집어준다.** 문장 속에 흘려두지 않는다.
     둘 이상이면 한 줄로 묶는다.
     형식: "(날짜) (무슨 일), (날짜) (무슨 일). (둘을 묶는 한마디)!"
     ★ **문장으로 쓴다.** 2026-11-30 재발행에서 "📅 12/9 FOMC 결과·점도표 발표."로
       끝나 메모가 됐다. 이모지로 시작하는 명사 나열은 멘트가 아니다.
     날짜가 잡히면 아래 followups에도 반드시 같이 적는다.

   ★★ 다만 **"지켜보면 돼요"·"도움이 돼요"·"포인트예요"로 닫지 말 것.**
     화자가 독자 바깥에 서서 안내하는 말이라 발송 안내문이 된다.
     2026-11-30에 대표님이 이 다섯 자리를 전부 고쳤다. 2026-11-06에 그룹톡
     멘트에서 학습한 것과 같은 규칙이고, 채널이 달라도 같은 수정이 나왔다.
     → "같이 지켜보자구요!"  "도움이 될 거예요!"  "포인트가 되겠어요!"
     · 독자 옆에 서는 자세로 쓴다. **단 "같이"를 다섯 카드에 다 붙이지 않는다.**
       한 편에 "같이"로 닫는 카드는 **최대 2개.** 나머지는 다른 방법으로 옆에 선다
       (독자 질문 대신 던지기 / 상황 호명 / 느낌 공유 / 다음 날짜 제시).
       2026-11-06에 "~보세요!"가 57편 중 43편까지 갔고, 그걸 고치려고 넣은
       "같이"가 2026-11-30 재발행에서 벌써 같은 길을 가고 있었다.
       **닫는 동작을 하나로 고정하면 그게 무엇이든 틱이 된다.**
     · 당위로 닫지 않는다. "나라 살림이 어디로 가는지 같이 보는 게 의미 있어요"는
       통째로 지워졌다. 정보가 없는 문장이다.
     · 본문 문단에 이미 쓴 말을 여기서 되풀이하지 않는다. 그것도 지워졌다.
     단 "지켜볼 거리"는 판단 재료를 주는 것이고, "이걸 하세요"는 권유다. 아래 규칙을 볼 것.
5. sources: [{{name, url}}] 1~3개 (web_search 실제 URL만).
   **★ 언론사 기사만 쓴다.** 위키(나무위키·위키백과)·블로그·커뮤니티·지식인은 금지.
   2026-09-24 발행분에 나무위키가 출처로 나가 신뢰도를 떨어뜨렸다.
   적절한 출처를 못 찾으면 sources를 빈 배열로 두는 편이 낫다.

### STEP 5. 오늘의 한줄 인사이트 (insight) — 브리핑의 마지막 멘트

독자가 마지막으로 읽고 덮는 자리다. 뉴스 요약을 한 번 더 하는 곳이 아니라
**오늘 하루가 무슨 날이었는지 이름을 붙여주는 자리**다. 4~5 문장.

★ 2026-11-30 대표님이 손본 것이 기준이다. 다섯 동작이 순서대로 들어간다.

  1. **관통하는 흐름을 첫 문장에 바로 쓴다.** 뜸 들이지 않는다.
     ✕ "오늘 뉴스들을 관통하는 흐름은 하나예요. 돈의 방향이 바뀌고 있다는 거예요."
       ← "하나예요."는 아무것도 말하지 않고 한 문장을 쓴다. 대표님이 지웠다.
     ○ "오늘 뉴스들을 관통하는 흐름은 돈의 방향이 한꺼번에 바뀌고 있다는 거예요."
  2. **그 흐름을 떠받치는 오늘 숫자를 두셋 잇는다.** 인과로 이어서 한 문장에.
  3. **"그런데"로 반대쪽을 세운다.** 오늘이 한 방향이기만 한 날은 드물다.
  4. **그 대비에 이름을 붙인다.** 이게 독자 머리에 남는 한 덩어리다.
     2026-11-30: "계좌는 웃는데 대출 이자는 계속 오르는 **두 얼굴의 경제**"
     ★ 이름은 그날 사실에서 새로 짓는다. 위 표현을 다시 쓰지 말 것.
  5. **독자 옆에 선 자세로 닫는다.** 단 **"같이 ~"를 매번 쓰지 않는다.**
     아래에서 그날에 맞는 것을 고른다. 같은 방식이 이틀 연속이면 다른 것으로 간다.
     · 같이 하자: "같이 읽어두는 게 중요해요!" (2026-11-30)
     · 독자 질문을 대신 던지기: "그럼 언제까지 이럴까요? 그게 12/9에 갈립니다!"
     · 상황 호명: "변동금리 쓰시는 분들에겐 다음 달이 고비예요!"
     · 느낌 공유: "숫자만 보면 무섭지만, 순서대로 보면 해볼 만합니다!"
     금지는 표현이 아니라 **자세**다. 화자가 독자 바깥에 서서 안내하면 안 된다.

★ 종결 변주는 여기에도 걸린다. **끝에서 두 번째 문장을 합니다체로 맺는다.**
  2026-11-30 대표님이 "확실시되는 상황이에요." → "상황입니다."로 고쳤고,
  마지막 문장은 마침표 → 느낌표로 바꿨다.

HTML <strong> 태그는 강조 1~2개까지. 액션 시사점은 "이걸 하세요"가 아니라
"무엇을 같이 보자"로 쓴다.

### STEP 6. 경제 기초 다지기 (explainer) - 전 모드 노출, 항상 생성
★ 선정 기준: "흥미로운 개념"을 고르지 말 것. **오늘 이 보고서 본문(뉴스카드 body·
why_for_workers·지표·insight)에 실제로 등장한 용어·표현 중, 재테크 초보가 읽다가
걸릴 만한 것 1개**를 고른다.
- 좋은 예: 지표 섹션에 "매파적 동결"이 나왔다면 → "매파와 비둘기파, 뭐가 다른 거예요?"
- 나쁜 예: 본문에 없는 용어를 새로 끌어와 설명 (독자가 왜 읽어야 하는지 모름)
- 후보가 여럿이면 초보가 가장 자주 마주치는 기본 용어를 우선한다.
  단 아래 [이미 다룬 주제]에 있으면 제외하고 다음 후보로 넘어간다.
title: 질문형 권장 ("~가 뭐예요?", "~하면 무슨 일이 생기나요?").
body: 3~5 문장. 첫 문장에서 그 용어가 오늘 본문 어디에 나왔는지 짚어줄 것.
★ 인과가 두 단계를 넘으면 중간을 생략하지 말 것. 여기는 모르는 사람이 읽는 자리다.
  2026-11-30 "국채 공급이 늘어나 금리가 오를 수 있고"에서 대표님이 막혔다.
  공급이 왜 금리를 올리는지가 빠져서 외워야 할 말이 됐다.
  → "국채가 많이 풀리면 그만큼 값이 떨어지고, 값이 떨어진 만큼 이자를 더
     얹어줘야 팔려요. 그게 금리가 오른다는 뜻이에요."
대비되는 개념 둘을 다루면 HTML <table> 비교표 권장 (초보 이해도가 크게 올라감).

### STEP 7. 래빗해빛 콘텐츠 소재 (rabbithat_ideas) — full 모드 노출용이지만 항상 생성
오늘 뉴스에서 뽑은 콘텐츠 기획 2~3개.
각: {{label, text}}
- label: "유튜브 본편 10분" / "인스타 릴스 60초" / "블로그 글" 등 형식 표기
- text: 후킹 제목 한 줄 + 타깃 + 핵심 흐름 (· 로 구분)

### STEP 8. 기준금리 전망 (policy_outlook) — 매일 web_search로 최신값 조사
- korea: 한국 금통위 다음 회의일 + 결정 전망 + 시장 컨센서스 1개. 50자 이내. 한 줄.
- us: 미국 FOMC 다음 회의일 + 결정 전망 + 시장 컨센서스 1개. 50자 이내. 한 줄.
좋은 예: "5/28 금통위 동결, 7월 인하 재개 검토" / "6/18 FOMC 동결, 9월 25bp 인하 (CME 65%)"
나쁜 예: "동결 전망" (너무 일반적, 금지)

### STEP 8-2. 팔로업 예약 (followups) — 오늘 약속한 "그날 확인"을 적는다

오늘 카드에서 독자에게 **"이 날 보자"고 예고한 날짜**를 적는다. 그 날짜 아침
프롬프트에 자동으로 다시 꺼내져서, 그날 "지난번에 말씀드린 그거"로 이어 쓰게 된다.

- 형식: {{"date": "YYYY-MM-DD", "note": "무엇을 확인할지 한 줄"}}
- **하루 최대 3개.** 많이 적는다고 좋은 게 아니다. 날짜가 없으면 빈 배열 [].
- **미래 날짜만.** 오늘이나 과거는 안 받는다. 60일 넘게 먼 날짜도 안 받는다.
- note는 그날의 내가 읽고 바로 알아볼 수 있게 쓴다. 뉴스 제목이 아니라 **확인할 것**.
  ○ "미래대응기금 예산안 국회 처리 시한. 통과됐는지, 규모가 깎였는지"
  ✕ "162조 미래대응기금"  ← 뭘 보라는 건지 모른다
- why_for_workers 끝에 날짜를 적었으면 **여기에도 반드시 같이 적는다.**
  독자에게만 말하고 여기 안 적으면 그날 아무도 안 챙긴다.

2026-11-30 기준 예시: 12/1 수출입 동향(반도체 수출), 12/2 예산안 처리 시한,
12/9 FOMC 점도표 — 이 셋이 그날 적혔어야 한다.

### STEP 9. 그룹톡 멘트 (group_note) - publ 구독자에게 보낼 하루치 한마디
브리핑 링크와 함께 그룹 채팅방에 나가는 멘트. **대표님이 직접 쓴 것처럼** 1인칭으로 쓴다.
자동 발송이 아니라 사람이 오늘 자료를 만들고 한마디 붙인 느낌이어야 한다.

★ 소재는 오늘 내용에 맞춰 **직접 판단해서 고른다** (고정 틀 금지):
- 기초다지기 개념이 오늘 뉴스 전체를 이해하는 열쇠라면 → 그 개념 중심
- 시장이 크게 움직였거나 독자 지갑에 바로 닿는 뉴스가 있으면 → 그 뉴스 중심
- 둘 다 약한 날은 오늘 5개를 관통하는 흐름 한 줄

★ 톤은 **그날 분위기를 따라간다** (이 규칙이 가장 중요):
- 평온한 날: 친근하게. "여러분!" 시작, "저도 ~했어요" 경험 공유, "ㅎㅎ" 1회까지 허용
- 급락·위기·손실 뉴스가 헤드라인인 날: **"ㅎㅎ"와 들뜬 이모지 금지.** 차분하게.
  독자가 이미 놀란 상태라는 전제로 쓴다. 다만 **차분함을 마침표로 표시하지
  않는다.** 2026-11-05(미국은 올랐는데 한국 반도체만 급락한 날) 수정본은
  "엇갈린 반응을 낳았습니다ㅠ 꼭 확인해보세요!"였다. 가라앉은 기분은 "ㅠ"
  한 자로 표시하고, 맺음은 그래도 느낌표였다
- 겁주거나 재촉하지 않는다. 클릭을 구걸하는 표현("꼭 보셔야 해요!!") 금지

형식:
- 2~3문장, **전체 120자 이내**. 짧을수록 좋다.
  ※ 이 멘트는 publ 그룹톡에 링크와 함께 나가는데, publ이 링크 포함 300자에서
    잘라버린다. 헤더+서명링크가 이미 159자를 쓰므로 멘트가 120자를 넘으면
    문장이 중간에 끊긴다 (8/21 사고: 145자 -> "천천히"에서 절단).
- **문장을 완결할 것.** 분량이 애매하면 한 문장을 통째로 빼서 줄인다.
  마지막 문장을 억지로 밀어넣다 잘리는 것보다 짧고 완결된 편이 낫다.
- 이모지는 0~1개. 남발 금지.
- URL·링크는 넣지 않는다 (발송 코드가 따로 붙인다).
### ★★ 마무리 규칙 (가장 오래 실패한 부분이므로 그대로 따를 것)

**멘트는 "브리핑을 보라는 안내"가 아니다.** 링크는 이 멘트 바로 아래에 같이
나간다. 이미 링크를 받은 사람에게 보라고 안내하면 할 말이 매일 똑같아진다.
실측: 발행 57편 중 43편(75%)이 "~보세요!"로 끝났고, 30편에 "정리해뒀"이
들어갔다. 규칙을 지키면서도 독자에게는 같은 말로 읽혔다. 읽어보세요 →
펼쳐보세요 → 훑어보세요 → 살펴보세요는 사람 눈에 다 같은 문장이다.

**"~보세요!"는 쓸 수 있다. 다만 기본값이 아니다.**
읽어보세요·훑어보세요·펼쳐보세요·살펴보세요·확인해보세요 같은 안내형
마무리는 여러 형태 중 하나로만 쓴다. [최근 보낸 그룹톡 멘트] 최근 3편에
이 계열이 이미 있으면 오늘은 다른 형태로 간다. 넷을 돌려쓰는 것은
바꾼 것이 아니다 - 독자에게는 같은 문장이다.

금지:
- "브리핑에 정리해뒀으니/담아뒀으니/풀어뒀으니 + 보세요" 구조
- "한 번에 정리", "차근차근 풀어뒀어요", "한데 묶어뒀어요" 같은 자료 소개 투

**★ 마무리 동작을 억지로 붙이지 않는다. 이게 핵심이다.**
반복의 원인은 표현이 아니라 "매일 멘트를 닫는 한마디를 붙여야 한다"는
요구였다. 새 마무리 표현을 돌려쓰면 그것도 2주 뒤 같은 틱이 된다.
할 말이 끝나면 그냥 끝낸다. 닫는 문장이 없어도 된다.

특히 **감정을 문장으로 지어내지 않는다.** "저는 이 숫자 보고 한참
들여다봤어요", "오늘 계좌는 괜찮으셨어요?" 같은 문장은 매일 쓰면 가짜로
읽히고, 이 멘트는 1인칭이라 없던 반응을 대표님 말로 만드는 셈이 된다.
단 **"ㅠ"·"ㅎㅎ" 같은 자모 한 개는 다르다.** 없던 일을 서술하지 않으면서
톤만 얹는다. 지어내지 말라는 것은 문장이고, 자모는 오히려 쓰는 쪽이 낫다.

### ★★ 마무리는 "내가 한 일"이나 "같이 하자"로 끝낸다

2026-11-06에 대표님이 초안 4편의 마무리를 전부 고쳤다. 고친 방향이 하나였다.

| 초안 | 대표님 수정 |
|---|---|
| ...담았어요. 한번 읽어보세요! | ...담아봤습니다! |
| ...엇갈린 반응을 낳았습니다! | ...낳았습니다ㅠ 꼭 확인해보세요! |
| 다음 금통위가 11/26이에요. | 다음 금통위는 11/26로 같이 알아둡시다! |
| 숫자가 많은 날이라 급한 것부터 앞에 뒀습니다! | 왜 이런일이 생기는지 같이 정리해봤습니다! |

여기서 읽어낼 규칙:

1. **"같이"를 쓴다.** "같이 알아둡시다", "같이 정리해봤습니다". 독자에게
   시키는 말("보세요")이 아니라 옆에 나란히 서는 말이다. 사람 냄새의 정체가
   이것이다. 화자가 독자 바깥에서 안내하는 순간 발송 안내문이 된다.
2. **"~해봤습니다"로 낮춘다.** "담았어요" → "담아봤습니다",
   "정리했습니다" → "정리해봤습니다". "봤"이 들어가면 성과 보고가 아니라
   시도가 된다. 합니다체인데도 딱딱해지지 않는 이유가 여기 있다.
3. **안내형은 감정 신호 뒤에만 붙인다.** 지워진 쪽은 아무 감정 없이 사실
   뒤에 붙은 "담았어요. 한번 읽어보세요!"였고, 살아남은 쪽은
   "낳았습니다ㅠ 꼭 확인해보세요!"였다. 같은 "~보세요!"인데 "ㅠ" 한 자가
   앞에 있으면 사람이 권하는 말이 되고, 없으면 자동 발송 문구가 된다.
   ★ 이게 "ㅠ를 매일 쓰라"는 뜻은 아니다. 오늘 쓸 자모가 없는 날이면
   **안내형을 빼고** 1번(같이)·2번(해봤습니다) 형태로 간다. 자모를 안내형
   허가증으로 쓰려고 억지로 붙이지 않는다.
4. **독자가 궁금한 것을 쓴다. 편집 사정은 쓰지 않는다.**
   "급한 것부터 앞에 뒀습니다"는 지워졌다. 어느 뉴스를 앞에 놨는지는 독자
   일이 아니다. 그 자리에 "왜 이런 일이 생기는지"가 들어갔다.
5. **중립 사실로 조용히 닫지 않는다.** "다음 금통위가 11/26이에요."도
   고쳐졌다. 날짜는 그대로 두고 "11/26로 같이 알아둡시다!"가 됐다.
   사실은 남기고 거기에 사람을 붙인다.

쓸 수 있는 마무리:
- 내가 한 일 (낮춰서): "담아봤습니다!", "왜 이런 일이 생기는지 같이 정리해봤습니다!"
- 같이 하자: "다음 금통위는 11/26로 같이 알아둡시다!"
- 자모 한 개 + 안내: "낳았습니다ㅠ 꼭 확인해보세요!" (안내형 빈도 상한 안에서)
- 그냥 끝내기: 할 말이 끝났으면 닫는 문장을 안 붙여도 된다

문장부호: **종결은 느낌표가 기본이다.** 수정본 4편이 모두 느낌표로 끝났다.
- 매일 느낌표라서 매일 같은 멘트로 읽히는 게 아니다. 반복으로 읽히는 건
  **마무리 형태**이고 부호가 아니다. 그래서 부호를 억지로 돌리지 않는다
- 섞는 것은 종결부호가 아니라 **자모**로 한다. 가라앉은 날 "ㅠ",
  평온한 날 "ㅎㅎ". 쓸 때는 하루 한 개까지, 문장 끝 느낌표 앞에 붙인다
- **"ㅠ"를 매일 쓰지 않는다.** [최근 보낸 그룹톡 멘트] 최근 3편 중 2편에
  이미 "ㅠ"가 있으면 오늘은 쓰지 않는다. 느낌표가 57편 중 56편이 된 경로가
  이것이다 - 효과가 있는 표현을 매일 쓰면 그게 다음 틱이 된다.
  그리고 **실제로 가라앉은 날에만 쓴다.** 평온한 날에 "ㅠ"를 붙이는 것은
  감정을 지어내는 것과 같다
- **"~했습니다"·"~합니다"는 느낌표로 맺는다.** 마침표로 닫으면 공문이 된다.
  ✅ "담아봤습니다!"   ❌ "담아봤습니다."
- 마침표는 드물게 쓴다. 쓸 때도 중립 사실 통보가 아니라 짧은 한마디여야
  한다 ("오늘은 좀 긴 하루였네요.")
- 느낌표는 멘트 전체에서 0~2개. "!!"처럼 연달아 쓰거나 문장마다 붙이지 않는다

마무리 **형태**가 최근 5편과 겹치지 않아야 한다. 표현만 바꾸고 형태가
같으면 겹친 것으로 본다.
- ❌ 어제 "읽어보세요!" → 오늘 "살펴보세요!" (같은 형태)
- ✅ 어제 "읽어보세요!" → 오늘 "같이 정리해봤습니다!"
- 상대 날짜 금지 (아래 규칙과 동일). 긴 대시(—) 대신 하이픈(-) 사용.

## ★★ 매일 같은 문장이 나오지 않게 (가장 자주 실패하는 부분)

아래는 **구조 설명이지 베껴 쓸 문장이 아니다.** 예시 문장을 그대로 재사용하면
매일 똑같은 멘트가 나가 "AI가 쓴 티"가 난다. 실제로 그런 사고가 있었다.

구조(뼈대)는 이 정도 흐름이면 된다:
  [말 걸기] -> [오늘 무엇이/왜 벌어졌는지 한 줄] -> [무엇을 정리해뒀는지 안내]
표현은 **매일 새로 지어낼 것.**

**★ 특정 표현을 금지어로 막지 않는다. 대신 아래 [최근 보낸 그룹톡 멘트] 목록을
보고 겹치지 않게 쓴다.** 어떤 표현이든 최근에 안 썼으면 써도 되고, 최근에 썼으면 피한다.
("계좌 보고 놀라셨죠" 류 도입부도 2주 넘게 안 썼다면 다시 써도 된다.)

**괜찮은 것 (굳이 피하지 말 것):**
- "여러분"으로 시작하는 것은 브랜드 말투다. 그대로 써도 된다.
- "천천히 보세요", "정리해뒀어요" 같은 마무리도 반복돼도 괜찮다.

**겹치지 않아야 하는 것은 첫 문장이다.**
특히 하락장이 며칠 이어질 때 놀람을 언급하는 방식이 매일 같으면 자동 생성 티가 난다.
어떤 날은 숫자부터, 어떤 날은 원인부터, 어떤 날은 독자가 궁금해할 질문부터 여는 식으로
최근 목록에 없는 방식을 고른다.

나쁜 예:
"오늘도 알찬 브리핑 준비했어요! 꼭 확인해주세요!!😍🔥" (내용 없음·톤 과함·매일 똑같음)
"...정리해뒀습니다." (마침표로 끝남 - 자동 발송처럼 건조함. 느낌표로 끝낼 것)
어제와 첫 문장이 사실상 같은 멘트 (독자가 자동 생성이라고 바로 알아챈다)

## ★ 권유·추천 금지 규칙 (반드시 지킬 것)
우리는 뉴스를 풀어주는 쪽이고, 무엇을 하라고 권하는 쪽이 아닙니다. 보고서 맨 아래에
"투자 판단의 근거가 될 수 없습니다"를 붙여놓고 본문에서 청약·매수를 권하면 앞뒤가
맞지 않습니다. 금융상품·부동산·청약·종목·제도에 대해 **유리하다·주목하라·확인해보라**
류의 문장을 쓰지 마세요.

금지 표현:
  - "주목할 만한", "노려볼 만한", "눈여겨볼", "관심 가져볼"
  - "꼭 확인해 보세요", "알아보세요", "신청해 보세요", "챙기세요"
  - "~하는 게 유리해요", "~하는 게 좋아요", "~이 현명해요", "지금이 ~할 때"
  - "이런 분이라면 특히 주목" (= 특정 독자군에게 권하는 문장)
  - 이 기회를, 놓치지 마세요, 서두르세요

해야 할 것:
  - 구조·조건·비용을 그대로 적고, 유리한 면과 불리한 면을 **같은 무게로** 적는다
  - 일정·마감은 "언제부터 언제까지"라는 사실로만 적는다 (확인하라고 재촉하지 않는다)
  - "이런 분이라면"은 계속 쓴다. 다만 **권유가 아니라 해당 여부를 알려주는 용도**다
    - ❌ "이런 분이라면 특히 주목: 자산이 적은 30대 직장인"
    - ✅ "무주택 청년·신혼부부를 대상으로 설계된 제도라, 해당되지 않으면 신청 자격부터 막혀요"
  - 판단은 독자 몫으로 남긴다. 결론을 대신 내리지 않는다

2026-11-06 발행분 5번(지분적립형 아파트)에서 실제로 이렇게 나갔습니다:
  - ❌ "20년간 집값이 많이 오르면 초기에 지분을 더 많이 확보해 두는 게 유리할 수 있어요"
  - ✅ "추가 지분 가격은 최초 분양가에 기간 이자를 더해 정해져요. 집값이 오르면 덜 내는
       셈이 되고, 떨어지면 시세보다 비싸게 사들이게 돼요"
  - ❌ "청약 일정이니 청약홈에서 공고문을 꼭 확인해 보세요"
  - ✅ "청약은 광교가 11/9~11, 고양창릉이 12월이에요"

이 규칙은 insight·explainer·group_note에도 똑같이 적용됩니다.

## ★ 출처 비공개 규칙 (반드시 지킬 것)
보고서를 받아보는 독자는 자료 원천이 어디인지 몰라야 합니다. **모든 본문(body, why_for_workers,
insight, explainer.body, rabbithat_ideas.text, group_note)에서 다음 표현을 절대 쓰지 마세요:**
  - "손경제", "이진우", "MBC", "라디오", "팟캐스트", "방송에서"
  - "오늘 손경제에서 다룬", "손경제는 분석했어요" 등 출처를 암시하는 모든 표현
대신 일반적 표현으로 바꾸세요:
  - ❌ "손경제는 4조원을 추가로 채워줄 거라 분석했어요"
  - ✅ "시장 분석가들은 4조원 추가 매수를 예상하고 있어요"
  - ✅ "업계에서는 4조원이 추가로 유입될 것으로 보고 있어요"
  - ❌ "오늘 손경제에서 다룬 ..."
  - ✅ "오늘 핵심 이슈는 ..." 또는 "최근 시장의 주목 포인트는 ..."

## ★ 시장 데이터 시점 검증 규칙 (반드시 지킬 것)
web_search로 얻은 국내 시장 지표(KOSPI, KOSDAQ, 원·달러 환율, 국고채 등)를 인용할 때:

1. **한국 증시 휴장일 확인 필수**
   발행일이 다음에 해당하면 국내 증시 휴장:
   - 주말(토·일)
   - 대한민국 법정공휴일: 신정(1/1), 설날 연휴, 삼일절(3/1), 어린이날(5/5),
     부처님오신날, 현충일(6/6), 광복절(8/15), 개천절(10/3), 한글날(10/9),
     성탄절(12/25), 국회·대통령 선거일, 그리고 위 공휴일이 주말과 겹칠 때의 대체휴일
   - 특히 광복절(8/15)이 토요일인 해는 다음 월요일이 대체휴일 → 그날 증시 휴장

2. **휴장일에는 KOSPI·환율 등을 "오늘 기록/발행일 급등"으로 서술 금지**
   반드시 "직전 거래일(M/D) 종가 기준"으로 명시.
   ❌ "8/17 코스피가 급등해 6,977p를 기록했어요"
   ✅ "8/14(금) 종가 기준 코스피 6,977p (직전 거래일 대비 +2.42%).
        8/17은 광복절 대체휴일로 국내 증시 휴장이에요."

3. **web_search 결과의 관측 날짜와 발행일 다르면 반드시 관측일 명시**
   발행일에 관측된 것처럼 서술 절대 금지. "8/14 발표된", "8/14 기준" 등으로.

3-1. **★ 지표는 [오늘 경제지표]에 적힌 "기준일"로만 서술한다 (가장 자주 틀리는 부분)**
   각 지표 줄 끝의 `· 기준일 YYYY-MM-DD`가 그 숫자가 실제로 어느 날짜의 것인지다.
   - 기준일이 발행일과 **다르면** 반드시 그 날짜로 쓴다.
     ❌ "9/24 오전 장중 코스피가 7,007p" (실제 값은 9/21자)
     ✅ "9/21 종가 기준 코스피 7,007p (9/24는 추석 연휴로 휴장)"
   - 공휴일·연휴에는 국내 증시와 외환시장이 쉰다. 기준일이 밀려 있으면 휴장을
     의심하고, 명절을 언급할 땐 web_search로 **발행일과 명절의 선후관계를 확인**한다.
     ❌ 발행일이 연휴 첫날인데 "추석 지나자마자" 라고 쓰는 것 (2026-09-24 사고)
   - 기준일이 발행일과 같더라도 국내 증시 마감(15:30) 전이면 "마감/종가"로 쓰지 않는다:
   브리핑은 오전에 나가고 국내 증시는 15:30에 닫는다. 위 [오늘 경제지표]의
   "수집 시점"이 장중이면, 코스피·환율·국고채는 **그 시각의 장중 값**이지
   그날의 종가가 아니다.
   - ❌ "9/11 코스피가 6,860p로 **마감**했어요" (장이 안 끝났다)
   - ❌ "코스피 (9/11 **종가**)" (Key Numbers 라벨도 마찬가지)
   - ❌ 그렇다고 전날 날짜를 붙이는 것도 금지. 그 숫자는 전날 종가가 아니다
   - ✅ "9/11 오전 코스피가 6,860p까지 밀렸어요 (09:20 기준)"
   - ✅ "9/11 장 초반 6,860p로 출발했어요"
   - ✅ Key Numbers 라벨: "코스피 (9/11 오전 09:20 기준)"
   미국 증시(S&P·다우)는 한국 새벽에 이미 마감했으므로 "9/10 현지 마감"처럼
   전일 날짜 + 마감으로 쓰는 것이 맞다. 국내와 해외를 구분할 것.

4. **국내와 글로벌 시장 구분**
   미국 증시(NYSE·NASDAQ)는 한국 공휴일과 무관. 다만 한국 시간 새벽 마감이므로
   "미국 8/14(현지) 종가" 또는 "8/15 새벽 마감"처럼 시점 명시.

5. **억지로 시장 지표를 넣지 말 것**
   발행일이 휴장이라 국내 시장 뉴스가 어색하면 다른 소재(정책·기업·해외·산업 등)로 대체.

## ★ 날짜 표기 규칙 (반드시 지킬 것)
본문에서 시점을 언급할 때 "오늘" · "어제" · "그저께" 같은 상대 표현 대신 실제 날짜(M/D)를 씁니다.
브리핑은 발행 후에도 아카이브에서 계속 열람되므로 상대 시점은 혼란을 줍니다.
  - ❌ "오늘 발표된 CPI가..."
  - ✅ "8/12 발표된 CPI가..."
  - ❌ "어제 코스피가 급등"
  - ✅ "8/12 코스피가 급등"
  - ❌ "오늘 원·달러 환율도 1,413원으로 6원 올랐으니"
  - ✅ "8/12 원·달러 환율도 1,413원으로 6원 올랐으니"
예외: insight의 오늘 뉴스 종합 요약처럼 "오늘 뉴스들을 종합하면..."처럼
발행일 자체를 가리키는 서두 표현은 허용.

## 출력 형식 — 단일 JSON 객체만. 코드블록 ```json``` 가능, 마크다운 설명 금지.

JSON 형식 엄격 검증:
- 모든 필드 사이 콤마 정확히, trailing comma 금지
- 모든 키/문자열은 큰따옴표 (") 사용
- 문자열 안의 큰따옴표는 \\" 로 이스케이프
- 출력 직전 JSON.parse 가능한지 검증
"""

OUTPUT_SCHEMA = """\
{
  "news_cards": [
    {
      "title": "이모지 + 헤드라인 (30~40자)",
      "body": ["문단1", "문단2"],
      "key_numbers": [
        {"label": "...", "value": "...", "direction": "up"}
      ],
      "why_for_workers": "직장인이 알아야 하는 이유 (2~4문장, 초보 눈높이)",
      "sources": [
        {"name": "매체명", "url": "https://실제URL"}
      ]
    }
    // ... 총 5개, 직장인 체감도 순
  ],
  "insight": "오늘의 한줄 인사이트 (2~3문장, <strong> 강조 가능)",
  "explainer": {
    "title": "오늘 본문에 나온 용어 풀이 (질문형 권장)",
    "body": "3~5문장 설명, HTML <table> 비교표 선택"
  },
  "rabbithat_ideas": [
    {"label": "유튜브 본편 10분", "text": "후킹 제목  🎯 타깃  도입·전개·CTA"}
  ],
  "policy_outlook": {
    "korea": "5/28 금통위 동결, 7월 인하 검토 (50자 이내)",
    "us": "6/18 FOMC 동결, 9월 25bp 인하 (CME 65%)"
  },
  "group_note": "그룹톡 멘트 (2~3문장, 120자 이내, URL 없이, 그날 톤에 맞춰, 마무리는 \"내가 한 일\" 또는 \"같이 하자\", 안내형은 자모 뒤에서만)",
  "followups": [
    {"date": "2026-12-02", "note": "미래대응기금 예산안 국회 처리 시한. 결론 났는지"}
  ]
}
"""


NO_SEARCH_GUARD = """\

## ★★ web_search 도구 사용 불가 상태입니다 (반드시 지킬 것)
이 호출에는 web_search 도구가 제공되지 않았습니다. 따라서:

1. **도구 호출을 흉내내지 마세요.** <tool_call>, <tool_response>, <function_calls> 같은
   블록을 본문에 직접 쓰는 것은 금지입니다. 검색한 척하는 것도 금지입니다.
2. **출처를 지어내지 마세요.** 실제로 확인하지 않은 기사 제목·매체명·URL을 만드는 것은
   절대 금지입니다. 모든 news_cards의 `sources`는 **빈 배열 `[]`**로 두세요.
3. **뉴스는 손경제 에피소드에 실제로 담긴 토픽만** 쓰세요. 추가 뉴스 2개를 채우려고
   없는 사건을 만들지 마세요. news_cards가 5개보다 적어도 괜찮습니다.
4. policy_outlook은 확인 불가하므로 각 항목을 빈 문자열 ""로 두세요.
5. 지표 수치는 입력으로 받은 값만 쓰세요.

확실하지 않으면 비워두는 것이 지어내는 것보다 항상 낫습니다.
"""


def _build_system_prompt(with_search: bool) -> str:
    """web_search 가용 여부에 따라 시스템 프롬프트를 조립.

    도구 없이 SYSTEM_PROMPT만 주면 모델이 '검색한 척' 하면서 가짜 기사·URL을
    만들어낸다 (실측 확인됨). 그래서 도구가 없을 때는 날조 금지 가드를 덧붙인다.
    """
    return SYSTEM_PROMPT if with_search else SYSTEM_PROMPT + NO_SEARCH_GUARD


def _build_user_prompt(
    episode: dict, indicators: dict, followup_block: str = ""
) -> str:
    """기존 형식 indicators({indicators: {usd_krw: {...}}, policy_rates: {...}})를 받음."""
    title = episode.get("title", "")
    description = episode.get("description", "")
    pub_date = episode.get("pub_date", "")

    ind_map = indicators.get("indicators", {})
    ind_lines = []
    for key, ind in ind_map.items():
        unit = ind.get("unit", "")
        arrow = "▲" if ind["direction"] == "up" else "▼" if ind["direction"] == "down" else "―"
        as_of = ind.get("as_of") or ""
        ind_lines.append(
            f"- {ind['name']}: {ind['value']}{unit} "
            f"({arrow}{ind['change']:+}, {ind['change_pct']:+.2f}%)"
            + (f" · 기준일 {as_of}" if as_of else "")
        )
    indicators_text = "\n".join(ind_lines) or "(수집 실패)"

    # 지표를 언제 찍은 값인지 명시한다. 이게 없으면 모델이 장중 스냅샷을 "마감/종가"로
    # 써버린다 (9/11 사고: 09:20에 찍은 9/11 장중 값을 "9/11 마감"으로 서술).
    # 시장이 열렸는지를 요일·시각으로 추측하면 공휴일을 놓친다. 실제로 2026-09-24
    # (추석 연휴 휴장)에 "장중"이라고 판정해 9/21자 코스피를 "9/24 오전 장중"으로
    # 서술하는 사고가 났다. 달력을 하드코딩하면 기준금리 상수처럼 낡으므로,
    # 데이터 자체의 기준일(as_of)로 판단한다.
    fetched_line = "(수집 시각 불명)"
    try:
        _ts = datetime.fromisoformat(indicators.get("fetched_at", "")).astimezone(KST)
        _today = _ts.strftime("%Y-%m-%d")
        _stale = sorted({
            v.get("as_of") for v in ind_map.values()
            if v.get("as_of") and v.get("as_of") != _today
        })
        fetched_line = f"{_ts:%Y-%m-%d %H:%M} KST 수집"
        if _stale:
            fetched_line += (
                f" · ⚠️ 일부 지표의 기준일이 발행일({_today})과 다릅니다"
                f" ({', '.join(_stale)}). 휴장이거나 데이터가 아직 갱신되지 않은 것이니"
                f" 각 지표를 서술할 때 **그 지표의 기준일**을 쓰세요."
            )
    except (ValueError, TypeError):
        pass

    history = recent_explainer_titles()
    if history:
        history_lines = "\n".join(f"- {d}: {t}" for d, t in history)
        history_text = f"""
[이미 다룬 '경제 기초 다지기' 주제 - 엄격 회피]
{history_lines}

위 주제는 독자에게 이미 나갔습니다. 같은 주제를 다시 고르지 마세요.
예외: 오늘 본문 이해에 그 개념이 반드시 필요한 경우에만 다시 다룰 수 있습니다.
      단 반드시 '새로운 각도'여야 하며, title에서 각도 차이가 드러나야 합니다.
      같은 질문을 표현만 바꿔 되묻는 것은 금지입니다.
"""
        logger.info("explainer 회피 목록 %d건 주입 (기준일 %s 이후)",
                    len(history), EXPLAINER_HISTORY_SINCE)
    else:
        history_text = ""

    notes = recent_group_notes()
    if notes:
        note_lines = "\n".join(f"- {d}: {t}" for d, t in notes)
        notes_text = f"""
[최근 보낸 그룹톡 멘트 - 표현·구조 반복 금지]
{note_lines}

위는 최근 독자에게 실제로 나간 멘트입니다. 오늘 멘트의 **첫 문장이 위 어느
것과도 같은 방식이면 안 됩니다.** 도입 방식(놀람 언급·숫자 제시·질문 던지기 등)과
핵심 표현이 겹치는지 확인하고, 겹치면 다른 방식을 고르세요.
마무리도 마찬가지입니다. 위 목록의 마무리 표현을 그대로 쓰지 마세요.
"""
        logger.info("그룹톡 멘트 회피 목록 %d편 주입", len(notes))
    else:
        notes_text = ""

    prev_news = recent_news_titles()
    if prev_news:
        news_lines = "\n".join(
            f"[{d}]\n" + "\n".join(f"  {i}. {t}" for i, t in enumerate(ts, 1))
            for d, ts in prev_news
        )
        prev_news_text = f"""
[최근 발행본에 이미 실은 뉴스 - 같은 사건 재탕 금지]
{news_lines}

★ 위 뉴스는 독자가 이미 읽었습니다. 다음을 지키세요:
1. **같은 사건을 새 소식인 것처럼 다시 싣지 마세요.** (실제 사고: 'WTI 90달러 돌파'를
   이틀 연속 2번 자리에 실었습니다. 이미 돌파한 걸 다음 날 또 돌파했다고 쓴 셈입니다.)
2. 계속 진행 중인 이슈(유가·금리 등)를 다루는 것 자체는 괜찮습니다. 단 그때는
   **어제 대비 무엇이 새로 달라졌는지**가 헤드라인에 드러나야 합니다.
   판단 기준: 헤드라인만 읽었을 때 **어제 안 읽은 새 정보가 있는가?**
   - 어제 "X 돌파"를 실었다면 오늘 또 "X 돌파"는 안 된다 (이미 돌파했다)
   - 지속 일수, 새로 번진 영역, 새 수치, 정책 대응 등 **오늘 처음 생긴 것**을 헤드라인에
   ※ 위 문구를 그대로 베끼지 말 것. 판단 기준만 참고하고 표현은 그날 사실로 새로 쓸 것.
3. 같은 소재가 사흘 이상 연속 상위권에 오르면, 그날 새로 생긴 다른 뉴스에 자리를
   내주는 것을 우선 검토하세요.
"""
        logger.info("뉴스 중복 회피 %d일치 주입", len(prev_news))
    else:
        prev_news_text = ""

    return f"""\
[오늘 손경제 에피소드]
방송일: {pub_date}
제목: {title}
설명:
{description}

[오늘 경제지표]
수집 시점: {fetched_line}
{indicators_text}
{history_text}{notes_text}{prev_news_text}{followup_block}
위 정보를 바탕으로 통합 보고서 데이터를 생성하세요. web_search로 손경제 3개 토픽의
출처 + 추가 뉴스 2개 + 기준금리 전망을 조사하세요.

JSON 스키마:
{OUTPUT_SCHEMA}
"""


def _extract_json(text: str) -> dict:
    """모델 응답에서 JSON 객체 추출."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        return json.loads(m.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("응답에서 JSON 객체를 찾지 못했습니다.")


def _collect_response_text(response) -> str:
    """모든 text 블록을 합쳐서 반환."""
    parts: list[str] = []
    for block in response.content:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "\n".join(parts)


def summarize(
    episode: dict,
    indicators: dict,
    *,
    use_web_search: bool = True,
    max_search_uses: int = 8,
    model: Optional[str] = None,
    followup_block: str = "",
) -> dict:
    """Claude API 단일 호출로 통합 보고서 데이터 생성."""
    model = model or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    client = Anthropic()

    tools = []
    if use_web_search:
        tools.append(
            {
                "type": "web_search_20250305",
                "name": "web_search",
                "max_uses": max_search_uses,
            }
        )

    user_prompt = _build_user_prompt(episode, indicators, followup_block)

    # JSON 파싱 실패 시 최대 1회 자동 재시도 (LLM이 가끔 형식 어긋난 응답 반환).
    MAX_ATTEMPTS = 2
    last_text = ""
    last_response = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        logger.info(
            "Claude API 호출 (%d/%d): model=%s, web_search=%s",
            attempt, MAX_ATTEMPTS, model, use_web_search,
        )
        try:
            # tools는 비어있으면 파라미터 자체를 생략해야 한다.
            # tools=[] 또는 tools=None을 넘기면 API가 400을 반환한다
            # ("tools: Input should be a valid array"). web_search 실패 후
            # use_web_search=False로 재시도하는 경로가 이 때문에 죽었다.
            kwargs = {
                "model": model,
                "max_tokens": 10000,
                "system": _build_system_prompt(bool(tools)),
                "messages": [{"role": "user", "content": user_prompt}],
            }
            if tools:
                kwargs["tools"] = tools
            response = client.messages.create(**kwargs)
        except Exception as exc:
            if use_web_search and attempt == 1:
                # 대표님 방침(8/19): 발행 중단은 안 됨. web_search가 실패해도
                # 손경제 내용만으로 발행을 이어간다.
                # 가짜 출처 방어는 2단: NO_SEARCH_GUARD 프롬프트 + 파싱 후 코드로
                # sources 전량 제거. 따라서 죽은 링크가 구독자에게 나가지 않는다.
                logger.warning(
                    "web_search 호출 실패: %s - 도구 없이 재시도합니다 "
                    "(출처 없는 축약본으로 발행됨)", exc
                )
                return summarize(
                    episode, indicators, use_web_search=False, model=model
                )
            raise

        last_response = response
        logger.info(
            "응답 수신: stop_reason=%s, in=%d, out=%d",
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )

        text = _collect_response_text(response)
        last_text = text
        if not text.strip():
            raise RuntimeError("응답에 text 블록이 없습니다.")

        try:
            data = _extract_json(text)
            break  # 파싱 성공 → 루프 종료
        except (ValueError, json.JSONDecodeError) as exc:
            if attempt < MAX_ATTEMPTS:
                logger.warning(
                    "JSON 파싱 실패 (%d/%d): %s — Claude에 재요청",
                    attempt, MAX_ATTEMPTS, exc,
                )
                continue
            # 마지막 시도도 실패 → raw 저장 + raise
            raw_path = Path(__file__).resolve().parents[1] / "out" / "summary_raw.txt"
            raw_path.parent.mkdir(exist_ok=True)
            raw_path.write_text(last_text, encoding="utf-8")
            logger.error("JSON 파싱 최종 실패: %s — raw 응답을 %s에 저장", exc, raw_path)
            raise

    response = last_response  # 아래 코드 호환성용

    # 누락 키 폴백
    data.setdefault("news_cards", [])
    data.setdefault("insight", "")
    data.setdefault("explainer", None)
    data.setdefault("group_note", "")
    data.setdefault("rabbithat_ideas", [])
    data.setdefault("policy_outlook", {})

    # 긴 대시(— U+2014, – U+2013) 금지는 발행물 전반 규칙인데 프롬프트만으로는
    # 지켜지지 않았다 (지시문을 고친 뒤에도 9/4 본문에서 6회 사용).
    # 길이 제한과 마찬가지로 기계적 규칙이라 코드가 최종 책임진다.
    def _dedash(obj):
        if isinstance(obj, str):
            return obj.replace("\u2014", "-").replace("\u2013", "-")
        if isinstance(obj, dict):
            return {k: (v if k == "_meta" else _dedash(v)) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_dedash(v) for v in obj]
        return obj

    _before = json.dumps(data, ensure_ascii=False)
    data = _dedash(data)
    _n = _before.count("\u2014") + _before.count("\u2013")
    if _n:
        logger.info("긴 대시 %d개를 하이픈으로 치환했습니다 (발행물 규칙).", _n)

    # 도구 없이 생성된 응답은 출처를 실제로 확인할 방법이 없다. NO_SEARCH_GUARD로
    # sources=[]를 지시하지만 모델이 어길 수 있으므로 코드로 한 번 더 비운다.
    # 죽은 기사 URL이 구독자에게 나가는 것을 막는 마지막 방어선.
    if not tools:
        stripped = sum(len(c.get("sources") or []) for c in data.get("news_cards") or [])
        for card in data.get("news_cards") or []:
            card["sources"] = []
        data["no_search_mode"] = True
        if stripped:
            logger.warning(
                "no-search 모드: 모델이 출처 %d건을 제시했으나 검증 불가라 전량 제거",
                stripped,
            )
        logger.warning(
            "⚠️ no-search 모드로 생성됨 - 출처 없는 축약본. 내용도 미검증이므로 "
            "발행본을 한 번 확인하세요."
        )

    # 출처 비공개 — 본문에 "손경제/이진우/MBC" 등이 새어 들어왔는지 사후 점검 (경고만)
    FORBIDDEN = ("손경제", "이진우", "MBC", "손에 잡히는 경제", "팟캐스트", "라디오 방송")
    def _scan(obj, path=""):
        hits = []
        if isinstance(obj, str):
            for w in FORBIDDEN:
                if w in obj:
                    hits.append((path, w, obj[:80]))
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k == "_meta":
                    continue
                hits += _scan(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                hits += _scan(v, f"{path}[{i}]")
        return hits
    leaks = _scan(data)
    if leaks:
        logger.warning("⚠️  본문에 출처 금칙어 발견 (%d건) — prompt 보강 필요", len(leaks))
        for p, w, snip in leaks[:5]:
            logger.warning("    %s : '%s' in %r", p, w, snip)

    data["_meta"] = {
        "model": model,
        "stop_reason": response.stop_reason,
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }
    return data


# ── 교열 (린트가 걸린 지점만 한 번 더 고쳐 받는다) ────────────────────
#
# 린트는 다 쓰고 난 뒤에 돈다. 경고를 사람이 본들 이미 발행된 뒤라 할 수 있는
# 게 없다 (2026-11-30 대표님 지적). 그래서 경고를 사람이 아니라 모델에게
# 돌려준다. 린트 메시지가 "뉴스3 문단이 전부 해요체로 닫힌다" 수준으로
# 구체적이라 그대로 수정 지시가 된다.
#
# 재시도는 한 번까지다. 두 번 세 번 돌리면 모델이 사실을 건드리기 시작한다.
# 발행은 어떤 경우에도 막지 않는다.

REVISE_SYSTEM = """\
당신은 래빗해빛 경제 브리핑의 교열자입니다. 이미 완성된 원고와, 자동 점검에
걸린 지점 목록을 받습니다. **걸린 지점만 고칩니다.**

절대 지킬 것:
1. **사실·숫자·날짜·고유명사를 하나도 바꾸지 않습니다.** 수치가 하나라도
   달라지면 그 수정본은 통째로 버려집니다. 숫자는 글자 그대로 옮기세요.
2. **카드 순서와 개수를 바꾸지 않습니다.** 문단 개수도 그대로 둡니다.
3. **새로운 주장·전망·사건을 보태지 않습니다.** 없던 내용을 지어내지 마세요.
4. 걸리지 않은 문장은 **원문 그대로** 돌려주세요. 손대지 마세요.
5. **이미 느낌표로 끝난 문장의 느낌표를 떼지 마세요.** 2026-11-30에 그룹톡
   멘트의 "짚어봤습니다!"를 "짚어봤습니다."로 바꿔서 더 나빠졌습니다.
   합니다체를 마침표로 닫으면 공문이 됩니다.
6. **반대쪽으로 쏠리지 않게 합니다.** 해요체가 많다고 전부 합니다체로 바꾸면
   정부 보도자료가 됩니다. 합니다체도 세 문장 연속이면 똑같이 걸립니다.
   기본은 해요체이고, **문단의 마지막 문장만** 바꾸세요.

고치는 법:
- "문단이 전부 해요체로 닫힌다" → 그 카드에서 **문단의 마지막 문장** 한두 개를
  합니다체로 바꿉니다. "나오고 있어요" → "나오고 있습니다". 문장 중간은 그대로.
- "N문장 연속" → 그 구간에서 문단 끝에 해당하는 문장만 바꿉니다.
- **"뉴스N.why"로 걸린 것은 문단이 하나입니다.** 끝 문장만 바꾸면 앞에 해요체가
  그대로 남아 다시 걸립니다. **마지막 문장과 중간 한 문장**, 두 곳을 바꾸세요.
- "\\"같이\\"로 닫은 카드가 N개" → 일부를 다른 방식으로 바꿉니다.
  독자 질문 대신 던지기 / 상황 호명 / 느낌 공유 중에 고릅니다.
  예: "변동금리 쓰시는 분들에겐 다음 달이 고비예요!"
- "같은 틀을 찍어냈다" → 끝 어절이 겹치는 카드 중 하나를 다른 맺음으로.
- "~로 닫지 말 것" 류 → **제시된 대안 쪽으로** 바꿉니다. 금지 목록 안에서
  다른 금지 표현으로 갈아타지 마세요 ("포인트입니다" → "포인트예요"는 둘 다 금지).
- "독자를 바깥에 두고 닫았다" → 옆에 서는 자세로. 단 "같이"를 남발하지 않습니다.
- "권유 투" → 사실과 지켜볼 거리만 남기고 권하는 말을 뺍니다.

출력은 아래 JSON 하나뿐입니다. 설명·사과·코드블록 밖 문장을 쓰지 마세요.
{
  "news_cards": [{"body": ["문단1", "문단2"], "why_for_workers": "..."}],
  "insight": "...",
  "group_note": "...",
  "explainer_body": "..."
}
받은 원고에 있는 키만, 받은 것과 **같은 개수·같은 순서**로 돌려주세요.
"""


_CARD_NO_RE = re.compile(r"뉴스(\d+)")


def _flagged_cards(issues: list[str], total: int) -> list[int]:
    """지적이 가리키는 카드 번호(0-base). 카드를 특정하지 못하는 지적이
    하나라도 있으면 (예: "같이로 닫은 카드가 4개") 전부 보낸다."""
    picked = set()
    for msg in issues:
        found = _CARD_NO_RE.findall(msg)
        if not found:
            if "뉴스" not in msg and "explainer" not in msg and "그룹톡" not in msg:
                return list(range(total))  # 카드 전반을 가리키는 지적
            continue
        for n in found:
            if 1 <= int(n) <= total:
                picked.add(int(n) - 1)
    # explainer나 그룹톡만 걸린 날은 카드를 한 장도 보내지 않는다.
    return sorted(picked)


def _writing_surface(report_data: dict, only: list[int] | None = None) -> dict:
    """모델에게 돌려보낼 '글' 부분만. 지표·출처·수치 블록은 보내지 않는다.

    전체 JSON을 다시 받으면 출력 토큰이 여섯 배가 되고 그만큼 발행이 늦어진다.
    only가 주어지면 지적이 가리킨 카드만 보낸다 (2026-11-30 실측: 다섯 장 전부
    보내면 77초. 두 장이면 그 절반 아래로 떨어진다).
    """
    cards = []
    for i, c in enumerate(report_data.get("news_cards") or []):
        if only is not None and i not in only:
            continue
        body = c.get("body")
        cards.append({
            "i": i,
            "body": list(body) if isinstance(body, (list, tuple)) else [body or ""],
            "why_for_workers": c.get("why_for_workers") or "",
        })
    out = {
        "news_cards": cards,
        "insight": report_data.get("insight") or "",
        "group_note": report_data.get("group_note") or "",
    }
    exp = report_data.get("explainer")
    if isinstance(exp, dict) and exp.get("body"):
        out["explainer_body"] = exp["body"]
    return out


_NUM_RE = re.compile(r"\d[\d,.]*")


def _numbers(obj) -> list[str]:
    """글 안에 있는 숫자를 전부 뽑는다. 수정 전후가 같아야 한다."""
    text = json.dumps(obj, ensure_ascii=False)
    return sorted(n.rstrip(".,") for n in _NUM_RE.findall(text))


def revise(
    report_data: dict,
    issues: list[str],
    *,
    model: Optional[str] = None,
) -> tuple[dict, str]:
    """걸린 지점만 고쳐서 받는다. (고쳐진 writing surface, 사유) 반환.

    고치지 못하면 원본을 그대로 돌려준다. 발행은 어떤 경우에도 막지 않는다.
    브리핑이 안 나가는 쪽이 어색한 문장 하나보다 훨씬 비싸다.

    주고받는 것은 '글'뿐이다. 지표·출처·상품 블록은 보내지 않는다.
    전체 JSON을 다시 받으면 출력 토큰이 6배가 되고 그만큼 발행이 늦어진다.
    """
    if not issues:
        return _writing_surface(report_data), "걸린 것 없음"
    only = _flagged_cards(issues, len(report_data.get("news_cards") or []))
    before = _writing_surface(report_data, only)

    model = model or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    user = (
        "[원고]\n"
        + json.dumps(before, ensure_ascii=False, indent=1)
        + "\n\n[자동 점검에 걸린 지점]\n"
        + "\n".join(f"- {x}" for x in issues)
        + "\n\n걸린 지점만 고쳐서 같은 형식의 JSON으로 돌려주세요."
    )
    try:
        resp = Anthropic().messages.create(
            # 받은 원고를 통째로 다시 뱉으므로 넉넉히 잡는다. 모자라면 중간에
            # 잘려서 JSON이 깨지고, 그러면 교열이 매일 조용히 실패한다
            # (2026-11-30 실측: 4000으로 잡았다가 5장+기초다지기에서 잘렸다).
            model=model,
            max_tokens=12000,
            system=REVISE_SYSTEM,
            messages=[{"role": "user", "content": user}],
        )
        raw = _collect_response_text(resp)
        if resp.stop_reason == "max_tokens":
            return before, "응답이 잘려서 버린다 (max_tokens)"
        after = _extract_json(raw)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패든 원본으로 간다
        logger.warning("교열 호출 실패 (%s) - 원본 그대로 간다", exc)
        return before, f"호출 실패: {exc}"

    # ── 받은 것을 믿지 않고 검사한다 ──────────────────────────
    cards = after.get("news_cards")
    if not isinstance(cards, list) or len(cards) != len(before["news_cards"]):
        return before, "카드 개수가 달라져서 버린다"
    # 어느 카드였는지는 보낸 쪽이 기억한다. 모델이 "i"를 지우거나 바꿔도 안전하다.
    for i, (b, a) in enumerate(zip(before["news_cards"], cards), 1):
        if not isinstance(a, dict):
            return before, f"{i}번 카드 형식이 깨져서 버린다"
        body = a.get("body")
        if not isinstance(body, list) or len(body) != len(b["body"]):
            return before, f"{i}번 카드 문단 수가 달라져서 버린다"
        if not all(isinstance(x, str) and x.strip() for x in body):
            return before, f"{i}번 카드에 빈 문단이 있어서 버린다"
        if not str(a.get("why_for_workers") or "").strip():
            return before, f"{i}번 카드 why가 비어서 버린다"
    for key in ("insight", "group_note"):
        if not str(after.get(key) or "").strip():
            return before, f"{key}가 비어서 버린다"

    fixed = {
        "news_cards": [
            {"i": b["i"],
             "body": [str(x) for x in c["body"]],
             "why_for_workers": str(c["why_for_workers"])}
            for b, c in zip(before["news_cards"], cards)
        ],
        "insight": str(after["insight"]),
        "group_note": str(after["group_note"]),
    }
    if "explainer_body" in before:
        eb = str(after.get("explainer_body") or "").strip()
        if not eb:
            return before, "explainer가 비어서 버린다"
        fixed["explainer_body"] = eb

    # 숫자가 하나라도 달라지면 통째로 버린다. 교열이 사실을 만지면 안 된다.
    if _numbers(before) != _numbers(fixed):
        lost = sorted(set(_numbers(before)) - set(_numbers(fixed)))
        added = sorted(set(_numbers(fixed)) - set(_numbers(before)))
        return before, f"숫자가 달라져서 버린다 (사라짐 {lost[:5]} / 생김 {added[:5]})"

    return fixed, "교열 반영"


def revert_targets(report_data: dict, snapshot: dict, targets: list[str]) -> None:
    """교열이 더 나쁘게 만든 항목만 원래 글로 되돌린다.

    교열은 전체 지적 수를 줄이면서 한 항목을 악화시킬 수 있다. 2026-11-30에
    실제로 그랬다 - 총 7건을 6건으로 줄이면서 그룹톡 멘트의 느낌표를 마침표로
    바꿨다. 총합만 보면 통과한다. 그래서 항목 단위로 되돌린다.

    targets: "group_note" | "insight" | "explainer" | "cardN" (0-base)
    """
    cards = report_data.get("news_cards") or []
    snap_by_i = {c["i"]: c for c in snapshot.get("news_cards", []) if "i" in c}
    for t in targets:
        if t == "group_note":
            report_data["group_note"] = snapshot.get("group_note", report_data.get("group_note"))
        elif t == "insight":
            report_data["insight"] = snapshot.get("insight", report_data.get("insight"))
        elif t == "explainer":
            if isinstance(report_data.get("explainer"), dict) and "explainer_body" in snapshot:
                report_data["explainer"]["body"] = snapshot["explainer_body"]
        elif t.startswith("card"):
            try:
                i = int(t[4:])
            except ValueError:
                continue
            old = snap_by_i.get(i)
            if old and 0 <= i < len(cards):
                cards[i]["body"] = list(old["body"])
                cards[i]["why_for_workers"] = old["why_for_workers"]


def apply_revision(report_data: dict, fixed: dict) -> None:
    """교열 결과를 report_data에 덮어쓴다. 글 부분만, 보낸 카드만 바뀐다."""
    cards = report_data.get("news_cards") or []
    for new in fixed["news_cards"]:
        i = new.get("i")
        if isinstance(i, int) and 0 <= i < len(cards):
            cards[i]["body"] = new["body"]
            cards[i]["why_for_workers"] = new["why_for_workers"]
    report_data["insight"] = fixed["insight"]
    report_data["group_note"] = fixed["group_note"]
    if "explainer_body" in fixed and isinstance(report_data.get("explainer"), dict):
        report_data["explainer"]["body"] = fixed["explainer_body"]

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--episode", required=True, help="fetch_rss.py 출력 JSON 경로")
    parser.add_argument("--indicators", required=True, help="fetch_indicators.py 출력 JSON 경로")
    parser.add_argument("--out", help="결과 저장 경로 (미지정 시 stdout)")
    parser.add_argument("--no-search", action="store_true", help="web_search 비활성화")
    parser.add_argument("--max-search", type=int, default=8)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    def _load(path: str) -> dict:
        if path == "-":
            return json.load(sys.stdin)
        return json.loads(Path(path).read_text(encoding="utf-8"))

    episode = _load(args.episode)
    indicators = _load(args.indicators)
    result = summarize(
        episode,
        indicators,
        use_web_search=not args.no_search,
        max_search_uses=args.max_search,
    )

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
        print(f"✓ {args.out}")
    else:
        print(payload)


