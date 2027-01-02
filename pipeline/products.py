"""상위 퍼널 상품 블록.

브리핑 안에 두 종류의 블록을 넣는다.

  사다리 (매일)      기초 다지기와 한줄 인사이트 사이. 세 칸을 한 블록에.
  기사 트리거 (가끔) 그날 기사가 상품과 맞아떨어질 때 그 기사 밑에. 주 1~2회.

설계 원칙 셋. 전부 앞서 데인 자리라 코드로 박아둔다.

1. 문구는 여기 상수로 둔다. 프롬프트가 지어내면 몇 개 남았는지 알 수 없고,
   같은 말이 반복돼도 지표가 조용하다.
2. 순번은 발행 횟수로 센다. 날짜로 세면 주말·휴일에 건너뛰어 순번이
   들쭉날쭉해지고, 특정 문장이 특정 요일에만 걸리는 쏠림이 생긴다.
3. 트리거 판정과 주간 상한은 코드가 한다. 프롬프트에 맡기면 기준이 날마다
   흔들려서 왜 그날 나갔는지 사후에 설명할 수 없다.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "docs" / "archive"

WORKER = "https://economy-proxy.rabbit-habbit.workers.dev"

# 링크는 전부 리다이렉터를 거친다. 목적지를 여기 직접 쓰면 클릭이 안 잡힌다.
def link(product: str, slot: str, copy_idx: int, angle: str) -> str:
    return f"{WORKER}/r?p={product}&s={slot}&v=c{copy_idx}&a={angle}"


def image(name: str) -> str:
    return f"{WORKER}/img/{name}"


# ── 사다리 3종 ────────────────────────────────────────────────────────
# desc는 순번대로 돈다. 매일 같은 문장이면 3주쯤 뒤 눈이 그 자리를 건너뛴다.
# img가 여러 개인 상품은 사진도 같이 돈다.

# 햇님이 전용 쿠폰은 머니프리랩 1기(2026-10-31 마감)와 함께 끝났다. 상수를
# 남겨두면 2기 때 그대로 되살아나 "1기 한정" 문구가 다시 나갈 수 있어 지웠다.
# 쿠폰을 다시 쓸 때는 그 기수 조건으로 새로 쓴다. 템플릿의 coupon 분기는
# 그대로 남겨뒀으니 상품에 coupon 키만 붙이면 다시 뜬다.

LADDER = [
    {
        "code": "book",
        "title": "잘잘잘돈",
        "angle": "role",
        "cta": "보러 가기",
        "images": ["book.jpg"],
        "desc": [
            "용어는 알겠는데 뭘 먼저 할지 모르겠을 때가 있잖아요. 책에는 전체 로드맵과 생생한 제 스토리를 담았어요!",
            "0원에서 시작해 20대에 20억을 만든 과정, 순서대로 다 적어뒀어요!",
            "월급은 안 느는데 불안만 느는 것 같다면, 딱 그 얘기로 시작하는 책입니다!",
            "퇴근 후 2시간으로 돈이 일하게 만든 방법 모두를 「잘잘잘돈」에 담았어요!",
            "통장 세팅부터 주식, 부동산, N잡까지 순서대로 따라올 수 있게 쓴 책이 궁금하다면?",
            "재테크를 어디서부터 어떻게 시작할지 모르겠다면, 여기서부터 읽어보세요!",
            "내 돈 한 푼 안 쓰고 집을 산 이야기도 들어 있어요. 재테크는 운이 아니라 순서입니다.",
            "불안한 마음을 단단하게 만든 건 결국 돈 공부였어요. 제 이야기 한번 들어보실래요?",
            "회사 다니면서도 부자 되는 법이 궁금하셨다면, 그 방법을 꽈악 눌러 담았습니다!",
            "돈에 휘둘리지 않고 주도적으로 살고 싶다면, 그 시작을 여기 적어뒀습니다!",
            "돈 이야기를 이렇게까지 풀어도 되나 싶을 만큼 쉽게 썼어요.",
        ],
    },
    {
        "code": "taling",
        "title": "60일 월급테크 챌린지",
        "angle": "role",
        "cta": "보러 가기",
        "images": ["taling.jpg"],
        "desc": [
            "좀 더 구체적인 실행 플랜이 필요하다면? 60일 월급테크 챌린지, 따라만 오면 어느새 계좌 세팅이 완성되어 있을 거예요!",
            "브리핑에서 매일 보는 용어들, 60일 챌린지에서는 경제 기사 읽는 법까지 실습으로 다룹니다!",
            "예적금, ISA, ETF, 채권, 공모주. 이름만 알던 것들을 하나씩 정리해드려요!",
            "벌써 8000명이 넘게 함께한 1위 챌린지!",
            "미션만 해도 재테크 지원금이 나와요. 끝까지 완주하시라고 만든 구조입니다!",
            "연준, 기준금리, 환율, PER까지. 경제 상식 파트만 들어도 뉴스가 다르게 읽혀요!",
            # 후기 인용은 사다리에서 뺐다. 한 줄짜리 자리에는 따옴표가 길어 뭉개지고
            # "~님 후기예요"로 끝나 상품 설명이 흐려진다. 후기는 기사 밑 넓은 블록에서만 쓴다.
            "내 돈BTI부터 시작해요. 첫 주에 재무 상태를 진단하고 들어갑니다!",
            "부동산 입지분석이랑 경매까지 들어 있어요. 왕초보 기준으로 풀어드려요!",
            "하루 분량이 짧아서 출퇴근길에도 따라갈 수 있게 만들었습니다!",
            "강의는 1년 동안 다시 볼 수 있어요. 한 번 듣고 끝나는 게 아니에요!",
            "돈 공부하다 막히는 지점은 대체로 비슷해요. 그 지점들을 미리 짚어둔 체계적인 커리큘럼!",
            "아는 것과 해본 것은 다릅니다. 60일 동안 하나씩 직접 해볼 수 있게 설계했어요!",
        ],
    },
    {
        # 2027-01-02 추가. 탈잉 칸을 월급테크와 하루씩 번갈아 쓴다(RUNGS).
        # 네 번째 칸으로 붙이지 않은 이유: "60일 월급테크 챌린지"와 "60일
        # 주식테크 챌린지"가 매일 나란히 뜨면 한 지면에서 두 상품이 겹쳐
        # 보인다. 머프랩 이름을 "챌린지"에서 "스터디"로 바꾼 것과 같은 문제다.
        #
        # 문구는 커리큘럼에서 확인되는 것만 쓴다. 수익률과 할인율은 넣지
        # 않는다(트리거 쪽 주석 참고).
        "code": "taling_stock",
        "title": "60일 주식테크 챌린지",
        "angle": "role",
        "cta": "보러 가기",
        "images": ["taling_stock.jpg"],
        "desc": [
            "주식은 시작했는데 내 기준이 없다면, 60일 동안 규칙부터 만들어봐요!",
            "지수와 ETF로 상승에 올라타는 법, 처음부터 차근차근 풀어드려요!",
            "살 때보다 팔 때가 더 어렵죠. 매도 시점 정하는 법도 같이 다룹니다!",
            "차트 한 장으로 지금 주가가 어디쯤인지 읽는 법을 배워요!",
            "얼마씩 사고 언제 팔지, 내 규칙서를 한 장으로 만들어 갑니다!",
            "물타기 말고 다른 방법이 궁금하셨다면?",
            "내 투자 성향부터 진단하고 목표 금액을 세우는 것으로 시작해요!",
            "뉴스에서 본 종목을 덜컥 샀다가 후회한 적 있다면, 매수 전 기준부터 잡아봐요!",
            "주린이 맞춤 커리큘럼이에요. 60일이면 내 기준 하나는 생깁니다!",
        ],
    },
    {
        # 2027-01-02 3기 마감. 4기 오픈이 예정돼 있을 뿐 아직 모집 전이라
        # 무료 알림 대기(카톡 채널 추가)를 유지한다.
        #
        # 기수가 바뀔 때마다 코드를 새로 판다. 목적지가 같은 카톡 채널이어도
        # mf_kakao(1기 출시 전)·mf_wait2(2기)·mf_wait3(3기)·mf_wait4(4기)를
        # 한 코드에 담으면 "40클릭"이 어느 기수 숫자인지 날짜를 외워야만 읽힌다.
        #
        # ★ 오픈 날짜는 문구에 넣지 않았다. 2027-01-02 시점에 대표님이 받은
        #   날짜가 "아마도 1/16"이라 확정이 아니다. 날짜를 박았다가 밀리면
        #   지난 날짜를 가리키는 꼴이 되고, 그건 고칠 수도 없다(그룹톡은
        #   삭제·수정이 안 된다). 확정되면 그때 desc에 날짜를 넣는다.
        #
        # ★ 4기 모집이 열리면 여기만 바꾼다:
        #     "code"  mf_wait4 -> mf_sale4   (워커 R_DEST에 이미 있다)
        #     "angle" ask -> role           (알림 권유가 아니라 신청이므로)
        #     "cta"   4기 오픈 알림 받기 -> 신청 페이지 보러 가기
        #     "until" 모집 마감일을 넣는다 (지나면 블록에서 빠진다)
        #     desc 10줄을 모집 문구로 교체. 일정·가격은 확정된 것만 쓴다.
        "code": "mf_wait4",
        # 2026-11-30: "챌린지" -> "스터디". 탈잉이 "60일 월급테크 챌린지"라
        # 같은 말을 쓰면 한 지면에서 두 상품이 겹쳐 보인다.
        "title": "머니프리랩 4주 스터디",
        # 사겠냐가 아니라 알림을 받겠냐는 권유라서 ask.
        "angle": "ask",
        "cta": "4기 오픈 알림 받기",
        # 대기 신청에는 마감이 없다. until을 붙이지 않는다.
        # 4기 일정·가격·보증금 구조는 아직 모른다. 앞 기수 조건을 옮겨 쓰면
        # 그게 곧 날조가 되므로 문구에 숫자를 넣지 않았다.
        "images": ["moneyfreelab-1.jpg", "moneyfreelab-2.jpg", "moneyfreelab-3.jpg"],
        "desc": [
            "3기 절찬리 마감! 4기 열릴 때 가장 먼저 알려드릴게요💚",
            "4주 동안 자본주의 경제를 배우는 스터디예요. 카톡 친구해두면 4기 소식을 가장 먼저 받아보실 수 있어요!",
            "혼자 하면 자꾸 멈추게 되죠😢 다음 기수 열리면 알려드릴게요!",
            "돈 공부해야 하는 건 알겠는데 뭐부터 할지 막막하셨다면?",
            "자본주의 '룰'부터 주식, 부동산까지 4주로 한 바퀴 돌아요. 4기 알림 신청받고 있습니다!",
            "경제 기사는 읽는데 내 돈이랑 연결이 안 된다면, 머니프리랩에서 같이 해봐요!",
            "의지가 문제였던 게 아니라, 방법을 몰라서일 수도 있어요. 4기 열리면 알려드릴게요💛",
            "시작은 했는데 흐지부지된다면, 다음 스터디는 같이 가봐요!",
            "4주 뒤에 \u201c해냈다\u201d 소리 한 번 해보실래요? 4기 알림 신청부터 해두세요!",
            "3기 모집은 끝났지만, 4기 일정 나오면 바로 알려드릴게요!",
        ],
    },
]

# 사다리는 세 칸이다. 한 칸에 코드가 둘이면 발행 순번으로 번갈아 선다.
#
# 2027-01-02 탈잉 칸이 둘이 됐다. 월급테크와 주식테크를 각각 한 칸씩 주면
# "60일 ○○테크 챌린지"가 매일 나란히 떠서 한 지면에 두 상품이 겹쳐 보인다.
# 번갈아 두면 블록 길이도 그대로고 겹치지도 않는다. 대신 각각의 노출은
# 절반이 된다 - 그건 대표님이 고른 쪽이다.
RUNGS = [["book"], ["taling", "taling_stock"], ["mf_wait4"]]


# ── 기사 트리거 ───────────────────────────────────────────────────────
# 그날 기사 하나가 상품과 정면으로 맞을 때만 그 기사 밑에 붙는다.
# 책은 대상에서 뺐다. 이미 사다리에 매일 나오는데 같은 날 두 번 나오면
# 그때부터 광고로 읽힌다.

TRIGGERS = [
    {
        "code": "taling",
        "angle": "link",
        "title": "탈잉 60일 월급테크 챌린지",
        # 처음 보는 사람도 뭔지 알게. 상품명만 던지면 왜 눌러야 하는지 모른다.
        "intro": "통장 세팅부터 주식·부동산까지 60일간 직접 해보는 챌린지예요.",
        "facts": ["60일 온라인", "수강생 8000명+", "미션 시 재테크 지원금"],
        "image": "taling.jpg",
        "cta": "60일 월급테크 챌린지 보러 가기",
        "rules": [
            {
                "kw": ["월급", "임금", "실질임금", "급여", "연봉"],
                "text": "월급이 오르는 속도는 정하기 어렵지만, 나가는 순서는 정할 수 있거든요.\n"
                        "60일 동안 통장 세팅부터 투자까지 한 바퀴 돌아보는 챌린지가 있어요!",
            },
            {
                "kw": ["가계부채", "대출", "이자 부담", "원리금"],
                "text": "빚을 줄이는 것도 결국 돈이 나가는 순서를 정하는 일이라서요.\n"
                        "60일 월급테크 챌린지가 그 순서를 잡는 쪽이에요!",
            },
            {
                "kw": ["ISA", "연금", "채권", "공모주", "퇴직연금", "IRP"],
                # 남의 후기를 그대로 옮기지 않는다. 탈잉에 남긴 글이
                # 다른 채널 유료 뉴스레터에 실릴 걸 동의한 게 아니다.
                "text": "연금도 ISA도 채권도, 뉴스에서만 보고 넘기셨다면,\n"
                        "60일 챌린지에서는 직접 계좌까지 세팅해봅니다!",
            },
            {
                "kw": ["연말정산", "소득공제", "세액공제"],
                "text": "연말정산은 1월에 몰아서 되는 게 아니라 지금 쓰는 돈에서 갈려요.\n"
                        "챌린지에 연말정산 대비 소비 전략 파트가 따로 있어요!",
            },
        ],
    },
    {
        # 2027-01-02 추가. 탈잉 신규 상품으로, 주식 기사에만 붙는다.
        #
        # taling(월급테크)과 코드를 나눈다. 목적지부터 다른 상품이고
        # (rabbitstock_2 vs rabbit_2), 한 코드에 담으면 "탈잉 30클릭"이
        # 어느 챌린지 것인지 알 수 없다.
        #
        # ★ 문구에 수익률과 할인율을 쓰지 않았다. 판매 페이지에는 "누적
        #   수익률 +815%"와 "얼리버드 79%"가 있지만 둘 다 유료 브리핑에
        #   옮기지 않는다. 수익률은 투자 권유로 읽히고, 할인율은 페이지가
        #   "예고없이 종료될 수 있습니다"라고 적어둔 변동값이라 어제 지면이
        #   오늘 거짓이 된다. facts는 커리큘럼에서 확인되는 것만 남겼다.
        "code": "taling_stock",
        "angle": "link",
        "title": "탈잉 60일 주식테크 챌린지",
        "intro": "지수와 ETF부터 내 매수·매도 규칙까지, 60일간 직접 해보는 주식 챌린지예요.",
        "facts": ["60일 온라인", "지수·ETF 중심", "매수·매도 규칙 만들기"],
        "image": "taling_stock.jpg",
        "cta": "60일 주식테크 챌린지 보러 가기",
        "rules": [
            {
                # 월급테크 쪽 키워드와 한 낱말도 겹치지 않게 짰다. 겹치면
                # 같은 기사에 두 상품이 동시에 걸려 점수로 갈리는데,
                # 그 결과를 사람이 미리 내다볼 수 없다.
                "kw": ["코스피", "코스닥", "증시", "주가"],
                "text": "지수가 오르내릴 때마다 지금 사야 하나 싶어지죠.\n"
                        "60일 주식테크 챌린지에서는 내 매수·매도 규칙부터 한 장으로 만들어봐요!",
            },
            {
                "kw": ["ETF", "상장지수", "지수추종"],
                "text": "ETF 이름은 익숙한데 뭘 어떻게 고르는지는 또 다른 얘기더라고요.\n"
                        "지수와 ETF로 상승에 올라타는 법, 60일 챌린지에서 실습으로 다룹니다!",
            },
            {
                "kw": ["배당", "주주환원", "자사주"],
                "text": "배당은 받고 싶은데 언제 얼마씩 사야 할지가 늘 고민이죠.\n"
                        "주식테크 챌린지에 매수 금액과 매도 시점 정하는 파트가 따로 있어요!",
            },
        ],
    },
    {
        "code": "mf_wait4",
        "angle": "ask",
        "title": "머니프리랩 4주 스터디",
        "intro": "4주 동안 자본주의 경제를 처음부터 훑는 스터디예요. 3기는 마감됐어요.",
        # 1기 facts는 "11월 4주"·"보증금 환급"이었는데 둘 다 그 기수 조건이다.
        # 4기 일정과 운영 방식은 정해지지 않았으니 확정된 것만 남긴다.
        # 모르는 걸 그대로 옮기면 그 자리에서 날조가 된다.
        "facts": ["4주 과정", "카카오톡 진행", "4기 일정 나오면 알림 발송"],
        "image": "moneyfreelab-1.jpg",
        "cta": "4기 오픈 알림 받기",
        "rules": [
            {
                "kw": ["저축", "적금", "예금", "목돈", "종잣돈"],
                "text": "저축은 방법을 몰라서보다 혼자 하다 흐지부지돼서 못 하는 경우가 더 많더라고요.\n"
                        "4주 동안 같이 해보는 스터디가 있어요. 4기 열릴 때 알려드릴까요?",
            },
            {
                "kw": ["소비", "생활비", "물가", "장바구니"],
                "text": "쓰는 걸 줄이는 건 하루 만에 되는데, 그게 4주를 가는 게 어렵죠.\n"
                        "다음 기수 모집 시작하면 가장 먼저 알려드려요!",
            },
        ],
    },
]

# 한 주에 몇 번까지 붙일지. 최근 발행분을 훑어 센다.
TRIGGER_MAX_PER_WEEK = 2
TRIGGER_WINDOW = 4  # 직전 발행 4회를 본다 (오늘 포함 5회 = 평일 한 주)


# ── 발행 순번 ─────────────────────────────────────────────────────────

_ARCHIVE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-share\.html$")


def published_dates() -> list[str]:
    """지금까지 발행된 날짜를 오름차순으로."""
    if not ARCHIVE.is_dir():
        return []
    out = []
    for p in ARCHIVE.iterdir():
        m = _ARCHIVE_RE.match(p.name)
        if m:
            out.append(m.group(1))
    return sorted(out)


def ordinal(date_str: str) -> int:
    """이번이 몇 번째 발행인가.

    날짜가 아니라 발행 횟수로 세는 이유가 있다. 주말·공휴일·정규 방송분이
    없는 날은 발행을 건너뛰는데, 날짜 기준이면 그만큼 순번이 뛰어서 특정
    문장이 특정 요일에만 걸리는 쏠림이 생긴다. 발행 횟수로 세면 하루를
    건너뛰어도 순번은 정확히 한 칸만 간다.
    """
    dates = published_dates()
    if date_str in dates:
        return dates.index(date_str)
    # 아직 저장 전이면 오늘이 맨 뒤에 붙는다고 본다.
    return len([d for d in dates if d < date_str])


# ── 사다리 블록 ───────────────────────────────────────────────────────

def _is_open(p: dict, date_str: str) -> bool:
    """모집에는 끝이 있다. 지난 뒤에도 계속 권하면 닫힌 문을 가리키는 꼴이다."""
    until = p.get("until")
    if until and date_str > until:
        logger.info("  · %s 모집 종료(%s) - 블록에서 뺍니다", p["code"], until)
        return False
    return True


def ladder_items(date_str: str) -> list[dict]:
    """오늘 내보낼 사다리. 문구와 사진이 순번대로 돈다."""
    n = ordinal(date_str)
    items = []
    by_code = {x["code"]: x for x in LADDER}
    # RUNGS에 안 적힌 상품은 제 칸을 하나 받는다. 빠뜨리면 LADDER에 넣어도
    # 지면에 안 나오는데, 그건 오류 없이 조용히 사라지는 종류라 못 잡는다.
    placed = {c for codes in RUNGS for c in codes}
    rungs = [c for c in RUNGS if all(x in by_code for x in c)]
    rungs += [[x["code"]] for x in LADDER if x["code"] not in placed]

    offset = -1
    for codes in rungs:
        open_codes = [c for c in codes if _is_open(by_code[c], date_str)]
        if not open_codes:
            continue
        offset += 1
        k = len(open_codes)
        p = by_code[open_codes[n % k]]
        # 문구 순번은 **그 상품이 실제로 나온 횟수**로 센다. 번갈아 나오는
        # 칸에 n을 그대로 쓰면 두 칸씩 건너뛰며 돌아, 풀 길이가 짝수일 때
        # 절반의 문장이 영영 안 나온다.
        step = n // k
        # 상품마다 시작점을 어긋나게 둔다. 안 그러면 세 줄이 늘 같이 넘어가
        # 블록 전체가 한 덩어리로 바뀐 것처럼 보인다.
        i = (step + offset) % len(p["desc"])
        img = p["images"][(step + offset) % len(p["images"])]
        items.append({
            "code": p["code"],
            "title": p["title"],
            "desc": p["desc"][i],
            "cta": p["cta"],
            "img": image(img),
            "url": link(p["code"], "ladder", i, p["angle"]),
            # 사다리 줄은 좁아서 한 줄짜리만 넣는다. 전문은 기사 밑 블록에서.
            "coupon_short": (p.get("coupon") or {}).get("short"),
        })
    return items


# ── 기사 트리거 ───────────────────────────────────────────────────────

def _meta_path(date_str: str) -> Path:
    return ARCHIVE / f"{date_str}-meta.json"


def recent_trigger_count(date_str: str) -> int:
    """직전 발행 몇 회에 트리거가 몇 번 붙었나."""
    prev = [d for d in published_dates() if d < date_str][-TRIGGER_WINDOW:]
    n = 0
    for d in prev:
        p = _meta_path(d)
        if not p.is_file():
            continue
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("trigger"):
                n += 1
        except Exception:
            continue
    return n


def _match(title: str, body: str, kws: list[str]) -> tuple[int, int]:
    """(제목 일치 수, 본문 일치 수).

    제목과 본문을 나눠 세는 이유가 있다. 거시 기사는 본문 어딘가에서
    소비·물가를 한 번씩 스치고 지나간다. 그걸 "이 기사는 소비 이야기"로
    읽으면 유가 기사 밑에 절약 챌린지가 붙는다. 실제로 9/28에 그랬다.

    기사가 그 주제를 **다루는지**는 제목이 말해준다.
    """
    tl, bl = title.lower(), body.lower()
    return (sum(1 for k in kws if k.lower() in tl),
            sum(1 for k in kws if k.lower() in bl))


def pick_trigger(news_cards: list[dict], date_str: str) -> dict | None:
    """오늘 기사 중 상품과 가장 강하게 맞는 것 하나. 없으면 None.

    상한에 걸리면 맞는 기사가 있어도 붙이지 않는다. 안 세면 월급·금리
    뉴스가 몰린 주에 매일 나간다.
    """
    used = recent_trigger_count(date_str)
    if used >= TRIGGER_MAX_PER_WEEK:
        logger.info("  · 트리거 상한 도달 (직전 %d회 중 %d회) - 오늘은 붙이지 않습니다",
                    TRIGGER_WINDOW, used)
        return None

    best = None
    for idx, news in enumerate(news_cards):
        title = news.get("title") or ""
        body = " ".join([
            " ".join(news.get("body") or []),
            news.get("why_for_workers") or "",
        ])
        for prod in TRIGGERS:
            if not _is_open(prod, date_str):
                continue
            for rule in prod["rules"]:
                t_hit, b_hit = _match(title, body, rule["kw"])
                # 제목에 안 걸리면 그 기사의 주제가 아니다. 붙이지 않는다.
                if not t_hit:
                    continue
                score = t_hit * 3 + b_hit
                if best is None or score > best["score"]:
                    best = {
                        "score": score,
                        "news_index": idx,
                        "code": prod["code"],
                        "title": prod["title"],
                        "intro": prod["intro"],
                        "facts": prod["facts"],
                        "img": image(prod["image"]),
                        "coupon": prod.get("coupon"),
                        "text": rule["text"],
                        "cta": prod["cta"],
                        "angle": prod["angle"],
                    }
    if not best:
        logger.info("  · 오늘 기사에 맞는 상품 없음 - 트리거 없이 갑니다")
        return None

    best["url"] = link(best["code"], "article_n", 0, best["angle"])
    logger.info("  ✓ 트리거: %d번 기사 → %s (%d점, 제목 일치 있음)",
                best["news_index"] + 1, best["code"], best["score"])
    return best
