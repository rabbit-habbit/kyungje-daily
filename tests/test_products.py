"""상품 블록 시험.

지난번에 배운 것: 경고선은 작동을 확인한 것만 경고선으로 인정한다.
여기서는 "돌아가겠지"를 확인 없이 넘기지 않는다. 특히 순번이 실제로
돌아가는지, 상한이 실제로 멈추는지를 시험한다.
"""

import re
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import products  # noqa: E402


# ── 문구가 실제로 돌아가는가 ──────────────────────────────────────────

def test_설명이_발행마다_바뀐다(monkeypatch):
    """대표님이 걱정하신 지점. 순번이 올라가면 문장이 실제로 달라져야 한다."""
    dates = [f"2026-10-{d:02d}" for d in range(1, 31)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)

    seen = {p["code"]: [] for p in products.LADDER}
    for d in dates:
        for it in products.ladder_items(d):
            seen[it["code"]].append(it["desc"])

    for code, lines in seen.items():
        assert len(set(lines)) > 1, f"{code}: 30회 발행 내내 같은 문장만 나왔다"


def test_같은_문장이_2주_안에_다시_안_나온다(monkeypatch):
    """풀이 얕아지면 여기서 먼저 걸린다."""
    dates = [f"2026-10-{d:02d}" for d in range(1, 31)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)

    last_at = {}
    for n, d in enumerate(dates):
        for it in products.ladder_items(d):
            key = (it["code"], it["desc"])
            if key in last_at:
                gap = n - last_at[key]
                assert gap >= 10, (
                    f"{it['code']}: 같은 문장이 발행 {gap}회 만에 재등장했다 "
                    f"(평일 10회 = 2주 이상이어야 한다)"
                )
            last_at[key] = n


def test_세_상품이_동시에_안_넘어간다(monkeypatch):
    """셋이 같이 넘어가면 블록 전체가 한 덩어리로 바뀐 것처럼 보인다."""
    dates = [f"2026-10-{d:02d}" for d in range(1, 15)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    by_code = {p["code"]: p for p in products.LADDER}
    idx = [tuple(by_code[it["code"]]["desc"].index(it["desc"])
                 for it in products.ladder_items(d))
           for d in dates]
    assert len(set(idx)) == len(idx), "세 상품의 순번 조합이 반복된다"


def test_사진도_같이_돈다(monkeypatch):
    dates = [f"2026-10-{d:02d}" for d in range(1, 15)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    imgs = [it["img"] for d in dates
            for it in products.ladder_items(d) if it["code"] == "mf_wait4"]
    assert len(set(imgs)) == 3, "머니프리랩 사진 3종이 다 안 돈다"


# ── 순번이 날짜가 아니라 발행 횟수를 따르는가 ────────────────────────

def test_발행을_건너뛰어도_순번은_한_칸만_간다(monkeypatch):
    """주말·공휴일·정규방송 없는 날을 건너뛰어도 어긋나면 안 된다."""
    dates = ["2026-11-02", "2026-11-03", "2026-11-06", "2026-11-13"]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    assert [products.ordinal(d) for d in dates] == [0, 1, 2, 3]


# ── 링크 ──────────────────────────────────────────────────────────────

def test_모든_링크가_리다이렉터를_거친다(monkeypatch):
    monkeypatch.setattr(products, "published_dates", lambda: ["2026-11-02"])
    for it in products.ladder_items("2026-11-02"):
        assert it["url"].startswith(products.WORKER + "/r?"), it["url"]
        assert "s=ladder" in it["url"]
        assert it["img"].startswith(products.WORKER + "/img/")


def test_지면코드가_워커_허용목록과_같다():
    """워커가 아는 값만 보내야 한다. 어긋나면 전부 ok=0으로 쌓인다.

    실제로 첫 배포 때 여기가 어긋나 클릭 5건이 전부 규격 위반으로 기록됐다.
    """
    worker = (ROOT.parent / "molit-daily" / "proxy-worker" / "worker.js")
    if not worker.is_file():
        return  # 워커 저장소가 없는 환경에서는 건너뛴다
    src = worker.read_text(encoding="utf-8")
    for slot in ("ladder", "article_n"):
        assert f'"{slot}"' in src, f"워커 R_SLOTS에 {slot}이 없다"


# ── 트리거 ────────────────────────────────────────────────────────────

def _news(title, body="", why=""):
    return {"title": title, "body": [body], "why_for_workers": why}


def test_맞는_기사가_있으면_붙는다(monkeypatch, tmp_path):
    monkeypatch.setattr(products, "published_dates", lambda: [])
    monkeypatch.setattr(products, "ARCHIVE", tmp_path)
    t = products.pick_trigger(
        [_news("반도체 수출 호조"), _news("실질임금 2년째 제자리, 월급 그대로")],
        "2026-11-02",
    )
    assert t and t["news_index"] == 1 and t["code"] == "taling"
    assert "s=article_n" in t["url"]


def test_맞는_기사가_없으면_안_붙는다(monkeypatch, tmp_path):
    monkeypatch.setattr(products, "published_dates", lambda: [])
    monkeypatch.setattr(products, "ARCHIVE", tmp_path)
    assert products.pick_trigger(
        [_news("반도체 수출 호조"), _news("전세가율 상승")], "2026-11-02") is None


def test_주간_상한이_실제로_멈춘다(monkeypatch, tmp_path):
    """맞는 기사가 매일 있어도 주 2회에서 멈춰야 한다.

    안 세면 월급·금리 뉴스가 몰린 주에 매일 나간다.
    """
    dates = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    monkeypatch.setattr(products, "ARCHIVE", tmp_path)
    monkeypatch.setattr(products, "_meta_path",
                        lambda d: tmp_path / f"{d}-meta.json")

    hit = []
    for d in dates:
        t = products.pick_trigger([_news("월급과 실질임금 이야기")], d)
        hit.append(bool(t))
        (tmp_path / f"{d}-meta.json").write_text(
            json.dumps({"date": d, "trigger": {"p": "taling"} if t else None}),
            encoding="utf-8")

    for i in range(len(hit)):
        window = hit[max(0, i - products.TRIGGER_WINDOW): i + 1]
        assert sum(window) <= products.TRIGGER_MAX_PER_WEEK, (
            f"{dates[i]}까지 최근 5회 중 {sum(window)}회 붙었다 "
            f"(상한 {products.TRIGGER_MAX_PER_WEEK})"
        )
    assert any(hit), "상한이 너무 세서 한 번도 안 붙었다"


def test_책은_트리거_대상이_아니다():
    """사다리에 매일 나오는데 같은 날 두 번 나오면 광고로 읽힌다."""
    assert all(p["code"] != "book" for p in products.TRIGGERS)


# ── 문구 자체 ─────────────────────────────────────────────────────────

def test_긴_대시와_상대_날짜가_없다():
    bad = []
    for p in products.LADDER:
        for d in p["desc"]:
            if "—" in d:
                bad.append(("긴 대시", d))
            for w in ("오늘", "어제", "내일"):
                if w in d:
                    bad.append((w, d))
    assert not bad, bad


def test_금지_표현이_없다():
    """희소성·긴급성은 **만들지** 않는다. 실재하는 것을 적는 건 다른 일이다.

    1기 모집은 10/31에 실제로 끝나고 1기 가격 이점도 실재하므로
    "1기 놓치지 마세요"는 사실 기술이다. 반면 정원이 없는데 "선착순",
    없는 시한을 만드는 "얼마 안 남았" 같은 건 계속 금지다.
    """
    banned = ["서두르", "얼마 안 남", "선착순", "남은 자리", "지금 바로", "마감 임박"]
    found = [(w, d) for p in products.LADDER for d in p["desc"]
             for w in banned if w in d]
    found += [(w, r["text"]) for p in products.TRIGGERS for r in p["rules"]
              for w in banned if w in r["text"]]
    assert not found, found


def test_느낌표가_문장당_둘_이하():
    """초안 규칙은 문장당 1개였는데 대표님이 직접 쓰신 문구에 2개가 들어 있다.

    말투는 대표님 것이 기준이라 상한을 2로 올렸다. 3개부터는 톤이 아니라
    과열이라 그때는 잡는다.
    """
    over = [d for p in products.LADDER for d in p["desc"] if d.count("!") > 2]
    assert not over, over


def test_풀_깊이가_하한을_넘는다():
    """2주(평일 10회) 안에 같은 문장이 안 나오려면 최소 10종이 필요하지만,
    상품마다 시작점이 어긋나 있어 실제 재등장 주기는 풀 크기와 같다."""
    for p in products.LADDER:
        assert len(p["desc"]) >= 7, f"{p['code']}: 문구 {len(p['desc'])}종은 얕다"


# ── 퍼블 아티클용 인라인 변환 뒤에도 살아남는가 ──────────────────────
#
# 퍼블 에디터는 <head>를 버린다. 스타일이 요소에 박혀 있지 않으면 죽는다.
# 그리고 build_inline이 뉴스 카드에 !important를 덧씌우기 때문에, 나중에
# 붙는 선언이 앞의 것을 이긴다. 눈으로 봐서는 스타일이 다 들어가 있어
# 멀쩡해 보이므로 값을 직접 확인해야 한다.

def _inlined():
    import re
    from pipeline import build_inline, render_report
    d = {
        "date_display": "10/8", "generated_at": "x",
        "base_rates": {"kr": "3.00%", "us": "4.25%", "spread": "1.25%p"},
        "indicators": {"domestic": [
            {"name": "코스피", "value": "2,598", "change": -1.0,
             "change_pct": -0.1, "unit": ""}], "global": []},
        "news_cards": [{"title": "반도체 수출"},
                       {"title": "실질임금 2년째 제자리", "body": ["월급"],
                        "why_for_workers": "월급"}],
        "explainer": {"title": "x", "body": "y"}, "insight": "z",
    }
    d["ladder"] = products.ladder_items("2026-10-08")
    d["trigger"] = products.pick_trigger(d["news_cards"], "2026-10-08")
    assert d["trigger"], "시험 준비: 트리거가 붙어야 한다"
    return re, build_inline.build_inline(render_report.render(d, mode="share"))


def _last(style, prop):
    """인라인 style에 같은 속성이 여러 번 나오면 마지막 것이 이긴다."""
    import re
    hits = re.findall(rf'(?:^|;)\s*{re.escape(prop)}\s*:\s*([^;"]+)', style)
    return hits[-1].strip() if hits else None


def test_인라인_변환_뒤에도_블록이_남는다():
    re, html = _inlined()
    assert len(re.findall(r'<a class="ladder-row"', html)) == 3
    assert len(re.findall(r'<div class="trigbox"', html)) == 1
    # 사다리 3장 + 트리거 블록 1장
    assert len(re.findall(r'<img src="https://economy-proxy[^"]*/img/', html)) == 4
    assert len(re.findall(r'href="https://economy-proxy[^"]*/r\?', html)) == 4


def test_줄바꿈이_살아남는다():
    """트리거 문구는 두 줄이다. pre-line이 죽으면 한 줄로 붙는다."""
    re, html = _inlined()
    m = re.search(r'<div class="trigbox-text"([^>]*)>(.*?)</div>', html, re.S)
    assert "pre-line" in m.group(1), "white-space:pre-line이 인라인되지 않았다"
    assert "\n" in m.group(2), "본문에서 줄바꿈이 사라졌다"


def test_트리거가_기사에_붙어_보인다():
    """build_inline이 카드에 border-radius를 !important로 덧씌우므로,
    이어붙임 선언이 그 뒤에 와야 이긴다. 순서가 곧 우선순위다."""
    re, html = _inlined()
    card = re.search(r'<div class="news-card trigjoin"[^>]*style="([^"]*)"', html).group(1)
    assert _last(card, "margin-bottom") == "0!important"
    assert _last(card, "border-bottom-left-radius") == "0!important"
    assert _last(card, "border-bottom-right-radius") == "0!important"


def test_클래스_이름이_서로_안_먹는다():
    """\\battach\\b 는 has-attach 안의 attach까지 잡는다. 그러면 뉴스 카드가
    트리거 블록 배경을 뒤집어쓴다. 실제로 한 번 당한 자리다."""
    re, html = _inlined()
    card = re.search(r'<div class="news-card trigjoin"[^>]*style="([^"]*)"', html).group(1)
    assert _last(card, "background") == "#ffffff!important", "카드가 트리거 배경을 먹었다"
    plain = re.search(r'<div class="news-card"[^>]*style="([^"]*)"', html).group(1)
    assert _last(plain, "margin-bottom") == "12px!important", "보통 카드가 영향받았다"


def test_제목에_안_걸리면_안_붙는다(monkeypatch, tmp_path):
    """거시 기사는 본문 어딘가에서 소비·물가를 한 번씩 스친다. 그걸로 붙이면
    유가 기사 밑에 절약 챌린지가 붙는다. 9/28에 실제로 그랬다.

    기사가 그 주제를 다루는지는 제목이 말해준다."""
    monkeypatch.setattr(products, "published_dates", lambda: [])
    monkeypatch.setattr(products, "ARCHIVE", tmp_path)

    스침 = [{"title": "WTI 93달러대 유지, 유가 고공행진 언제까지?",
            "body": ["유가가 유지되면 소비자물가 압력도 지속돼요. 마트 장바구니 가격에도 반영되죠."],
            "why_for_workers": "물류비 상승이 식품 가격을 밀어올려요."}]
    assert products.pick_trigger(스침, "2026-11-02") is None

    주제 = [{"title": "퇴직연금 안전자산 30%룰, 나한테 득일까 독일까?",
            "body": ["연금과 채권 비중 이야기예요."], "why_for_workers": "IRP 계좌"}]
    t = products.pick_trigger(주제, "2026-11-02")
    assert t and t["code"] == "taling"


def test_트리거_블록에_소개와_사진이_있다(monkeypatch, tmp_path):
    """상품명만 던지면 처음 보는 사람은 왜 눌러야 하는지 모른다."""
    monkeypatch.setattr(products, "published_dates", lambda: [])
    monkeypatch.setattr(products, "ARCHIVE", tmp_path)
    t = products.pick_trigger(
        [{"title": "퇴직연금 30%룰", "body": ["연금"], "why_for_workers": "IRP"}],
        "2026-11-02")
    for k in ("title", "intro", "facts", "img"):
        assert t.get(k), f"{k}가 비어 있다"
    assert len(t["facts"]) >= 2
    assert t["img"].startswith(products.WORKER + "/img/")


def test_블록_자식에_박스가_안_씌워진다():
    """build_inline이 클래스를 접두사로 매칭하면 trigbox가 trigbox-head·
    trigbox-text까지 잡아 자식마다 배경·테두리가 생긴다. 블록 하나가
    네모 여러 개로 쪼개져 보인다. 두 번 당한 자리다.

    (attach / has-attach, 그리고 trigbox / trigbox-*)
    """
    import re
    _, html = _inlined()
    for child in ("trigbox-head", "trigbox-name", "trigbox-intro",
                  "trigbox-text", "trigbox-facts", "trigbox-cta",
                  "data-box-title"):
        m = re.search(r'class="(?:[^"]*\s)?' + child + r'(?:\s[^"]*)?"([^>]*)>', html)
        if not m:
            continue
        st = m.group(1)
        assert not ("background" in st and "border" in st), \
            f"{child}에 박스가 씌워졌다 - 부모 스타일이 자식까지 먹었다"

    # 바깥 블록에는 박스가 있어야 한다
    m = re.search(r'<div class="trigbox"([^>]*)>', html)
    assert "background" in m.group(1), "trigbox 자체에는 배경이 있어야 한다"


def test_사다리에_후기_인용이_없다():
    """한 줄짜리 자리에는 따옴표가 길어 뭉개지고 '~님 후기예요'로 끝나
    상품 설명이 흐려진다. 후기는 기사 밑 넓은 블록에서만 쓴다."""
    for p in products.LADDER:
        for d in p["desc"]:
            assert "후기예요" not in d, f"{p['code']}: 사다리에 후기 인용이 남아 있다 - {d}"


def test_모집이_끝나면_블록에서_빠진다(monkeypatch):
    """모집에는 끝이 있다. 지난 뒤에도 계속 권하면 닫힌 문을 가리키는 꼴이다.

    합성 상품으로 규칙을 지킨다. 실제 상품에 매어두면 그 상품의 모집이
    끝날 때 가드도 같이 사라진다. 2026-10-31 머니프리랩 1기가 끝나면서
    until을 쓰는 상품이 하나도 안 남았다.
    """
    fake = {"code": "zz_test", "title": "테스트", "angle": "role", "cta": "보기",
            "until": "2026-10-31", "images": ["book.jpg"], "desc": ["한 줄"]}
    monkeypatch.setattr(products, "LADDER", products.LADDER + [fake])
    monkeypatch.setattr(products, "published_dates",
                        lambda: ["2026-10-30", "2026-10-31", "2026-11-02"])
    during = [i["code"] for i in products.ladder_items("2026-10-31")]
    after = [i["code"] for i in products.ladder_items("2026-11-02")]
    assert "zz_test" in during, "모집 마지막 날인데 빠졌다"
    assert "zz_test" not in after, "모집이 끝났는데 아직 나간다"
    assert "book" in after and "taling" in after, "나머지까지 사라지면 안 된다"


def test_쿠폰은_어디에도_노출되지_않는다(monkeypatch):
    """햇님이 쿠폰은 1기(2026-10-31 마감)와 함께 끝났다.

    상수를 지웠는지가 아니라 **발행물에 안 나가는지**를 본다. 상수만 지우고
    문구에 쿠폰 코드가 박혀 있으면 아무 소용이 없다.
    """
    monkeypatch.setattr(products, "published_dates", lambda: ["2026-11-02"])
    for it in products.ladder_items("2026-11-02"):
        assert not it.get("coupon_short"), f"{it['code']}에 쿠폰이 붙었다"
    blob = " ".join(d for p in products.LADDER for d in p["desc"])
    blob += " " + " ".join(
        r["text"] for t in products.TRIGGERS for r in t["rules"])
    blob += " " + " ".join(
        f"{t.get('intro','')} {t.get('cta','')} {' '.join(t.get('facts', []))}"
        for t in products.TRIGGERS)
    for banned in ("rabbit_family", "쿠폰", "할인"):
        assert banned not in blob, f"문구에 '{banned}'이 남아 있다"


def test_사다리_순서는_책_탈잉_머프랩(monkeypatch):
    """2026-11-02 배치. 1기 마감으로 머니프리랩이 유료 신청에서 무료
    대기로 내려가면서 탈잉이 두 번째 칸으로 올라왔다.

    가격 오름차순이 아니라 "지금 실제로 살 수 있는 것"이 위로 온다.
    대기 신청을 가운데 두면 사다리 가운데가 막힌 칸이 된다.
    """
    monkeypatch.setattr(products, "published_dates", lambda: ["2026-11-02"])
    codes = [i["code"] for i in products.ladder_items("2026-11-02")]
    assert codes == ["book", "taling", "mf_wait4"], codes


def test_다음_기수_일정과_조건을_지어내지_않는다():
    """앞 기수 조건을 다음 기수 문구로 옮기면 그 자리에서 날조가 된다.

    1기는 "11월 4주"·"보증금 환급"·"평생 열람"이었고 3기는 아직 아무것도
    정해지지 않았다. 확정된 것만 쓴다.
    """
    mf = next(t for t in products.TRIGGERS if t["code"] == "mf_wait4")
    text = f"{mf['intro']} {' '.join(mf['facts'])} {mf['cta']} "
    text += " ".join(r["text"] for r in mf["rules"])
    text += " " + " ".join(
        next(p for p in products.LADDER if p["code"] == "mf_wait4")["desc"])
    for banned in ("평생 열람", "보증금", "11월", "2기 모집 중", "2기 신청", "원"):
        assert banned not in text, f"3기 문구에 확정되지 않은 '{banned}'이 들어갔다"


def test_사람_이름을_쓰지_않는다():
    """수강생 닉네임이든 공동 진행자 이름이든, 사람 이름은 문구에 넣지 않는다.

    탈잉에 후기를 남긴 분이 그 글이 다른 채널 유료 뉴스레터에 실릴 걸
    동의한 게 아니다. 지어내지 않는 것과 가져다 쓰는 것은 다른 문제다.
    """
    names = ["채린", "시샘달", "Sofia", "서연 님", "현수 님", "님 후기"]
    found = []
    for p in products.LADDER:
        found += [(n, d) for d in p["desc"] for n in names if n in d]
        found += [(n, p.get("intro", "")) for n in names if n in (p.get("intro") or "")]
    for pr in products.TRIGGERS:
        found += [(n, pr["intro"]) for n in names if n in pr["intro"]]
        found += [(n, r["text"]) for r in pr["rules"] for n in names if n in r["text"]]
    assert not found, found


def test_문구_풀_길이가_서로_다르다():
    """길이가 같으면 세 줄이 한 덩어리로 돈다.

    줄마다 시작점만 어긋나게 둬도, 길이가 같으면 세 줄이 매번 같이 넘어가고
    사다리 조합이 풀 길이만큼마다 그대로 되돌아온다. 2026-11-02 교체 때
    세 풀이 모두 10개가 되면서 조합이 발행 10회(평일 2주)마다 똑같아졌다.
    길이를 어긋나게 두면 겹치기까지 최소공배수만큼 걸린다.
    """
    import math
    lens = [len(p["desc"]) for p in products.LADDER]
    assert len(set(lens)) == len(lens), f"풀 길이가 겹친다: {lens}"
    # 평일 발행 기준 1년(약 250회)은 넘어야 "같은 화면"이 안 돌아온다.
    assert math.lcm(*lens) >= 250, f"조합이 {math.lcm(*lens)}회마다 반복된다"


def test_추적_링크가_go_워커를_거친다():
    """2026-11-29 교체. 탈잉·머프랩은 go.rabbit-habbit.workers.dev를 거친다.

    목적지 표는 워커에 있으므로 거기서 확인한다. 브리핑 쪽은 /r 리다이렉터를
    계속 쓴다 - go 링크로 직접 바꾸면 어느 지면·몇 번째 문구가 눌렸는지가
    사라진다. go의 src=brief로는 "브리핑에서 왔다"까지만 알 수 있다.
    """
    worker = (ROOT.parent / "molit-daily" / "proxy-worker" / "worker.js")
    if not worker.exists():
        import pytest
        pytest.skip("워커 저장소가 같은 트리에 없다")
    js = worker.read_text(encoding="utf-8")
    assert 'taling: "https://go.rabbit-habbit.workers.dev/taling?src=brief"' in js
    assert 'mf_wait3: "https://go.rabbit-habbit.workers.dev/pf?src=brief"' in js
    assert 'mf_sale3: "https://go.rabbit-habbit.workers.dev/mfl?src=brief"' in js
    # 2027-01-02 4기·주식테크 추가.
    assert 'mf_wait4: "https://go.rabbit-habbit.workers.dev/pf?src=brief"' in js
    assert 'mf_sale4: "https://go.rabbit-habbit.workers.dev/mfl?src=brief"' in js
    assert 'taling_stock: "https://go.rabbit-habbit.workers.dev/stock?src=brief"' in js
    # 지난 기수 코드는 목적지를 바꾸지 않는다. 과거 클릭의 뜻이 달라진다.
    assert 'mf_wait2: "https://pf.kakao.com/_RBZrX/friend"' in js
    assert 'mf_kakao: "https://pf.kakao.com/_RBZrX/friend"' in js
    # 책은 예스24 제휴 단축 코드다. 경유를 끼우면 수수료가 0이 된다.
    assert 'book: "https://link.yes24.com/a/' in js


def test_기수가_다른_코드를_섞지_않는다():
    """무료 알림 클릭과 유료 신청 클릭이 한 코드에 섞이면 전환 시점에
    "성과가 반토막 났다"가 나온다. 1기 때 데인 자리다."""
    codes = {p["code"] for p in products.LADDER}
    codes |= {t["code"] for t in products.TRIGGERS}
    assert "mf_wait2" not in codes, "지난 기수 코드가 아직 걸려 있다"
    assert "mf_wait3" not in codes, "지난 기수 코드가 아직 걸려 있다"
    assert "mf_sale4" not in codes, "모집 전인데 신청 페이지 코드가 걸렸다"
    assert "mf_wait4" in codes


# ── 2027-01-02 추가분 ────────────────────────────────────────────────

def test_주식테크는_월급테크와_코드가_다르다():
    """목적지부터 다른 상품이다(rabbitstock_2 vs rabbit_2). 한 코드에 담으면
    "탈잉 30클릭"이 어느 챌린지 것인지 알 수 없다."""
    codes = [t["code"] for t in products.TRIGGERS]
    assert "taling" in codes and "taling_stock" in codes
    a = next(t for t in products.TRIGGERS if t["code"] == "taling")
    b = next(t for t in products.TRIGGERS if t["code"] == "taling_stock")
    assert a["title"] != b["title"], "지면에서 두 챌린지가 같은 이름으로 보인다"


def test_트리거_키워드가_상품끼리_겹치지_않는다():
    """겹치면 한 기사에 두 상품이 동시에 걸려 점수로 갈리는데, 그 결과를
    사람이 미리 내다볼 수 없다. 주식테크를 넣으며 생긴 제약이다."""
    seen: dict[str, str] = {}
    for t in products.TRIGGERS:
        for rule in t["rules"]:
            for kw in rule["kw"]:
                prev = seen.get(kw)
                assert prev is None or prev == t["code"], (
                    f"'{kw}'가 {prev}와 {t['code']} 양쪽에 있다")
                seen[kw] = t["code"]


def test_주식테크_문구에_수익률과_할인율이_없다():
    """판매 페이지에는 "누적 수익률 +815%"와 "얼리버드 79%"가 있다. 둘 다
    유료 브리핑에 옮기지 않는다. 수익률은 투자 권유로 읽히고, 할인율은
    페이지가 "예고없이 종료될 수 있습니다"라고 적어둔 변동값이라 어제 지면이
    오늘 거짓이 된다."""
    t = next(x for x in products.TRIGGERS if x["code"] == "taling_stock")
    text = " ".join([t["intro"], t["cta"], *t["facts"],
                     *(r["text"] for r in t["rules"])])
    for banned in ("수익률", "815", "%", "할인", "얼리버드", "원"):
        assert banned not in text, f"주식테크 문구에 '{banned}'이 들어갔다"


def test_머프랩_문구에_확정되지_않은_날짜가_없다():
    """2027-01-02 시점에 받은 4기 오픈일은 "아마도 1/16"이라 확정이 아니다.
    날짜를 박았다가 밀리면 지난 날짜를 가리키는데, 그룹톡은 삭제도 수정도
    안 된다."""
    mf = next(p for p in products.LADDER if p["code"] == "mf_wait4")
    tr = next(t for t in products.TRIGGERS if t["code"] == "mf_wait4")
    text = " ".join([*mf["desc"], mf["cta"], tr["intro"], tr["cta"],
                     *tr["facts"], *(r["text"] for r in tr["rules"])])
    assert not re.search(r"\d{1,2}\s*/\s*\d{1,2}", text), "M/D 날짜가 들어갔다"
    assert "월 " not in text and "일 오픈" not in text, "오픈일이 들어갔다"


def test_탈잉_칸이_하루씩_번갈아_선다(monkeypatch):
    """월급테크와 주식테크를 각각 한 칸씩 주면 "60일 ○○테크 챌린지"가 매일
    나란히 떠서 한 지면에 두 상품이 겹쳐 보인다. 한 칸을 번갈아 쓴다."""
    dates = [f"2027-01-{d:02d}" for d in range(1, 15)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    rows = [[i["code"] for i in products.ladder_items(d)] for d in dates]
    assert all(len(r) == 3 for r in rows), "칸 수가 셋이 아니다"
    for r in rows:
        assert not ("taling" in r and "taling_stock" in r), (
            "두 챌린지가 같은 날 사다리에 같이 섰다")
    slot = [r[1] for r in rows]
    assert slot[::2] != slot[1::2], "번갈아 서지 않는다"
    assert set(slot) == {"taling", "taling_stock"}


def test_번갈아_서는_칸도_문구를_다_쓴다(monkeypatch):
    """순번에 발행 횟수(n)를 그대로 쓰면 두 칸씩 건너뛰며 돌아, 풀 길이가
    짝수인 상품은 절반의 문장이 영영 안 나온다. 그 상품이 실제로 나온
    횟수로 세야 한다."""
    dates = [f"2027-{m:02d}-{d:02d}" for m in (1, 2) for d in range(1, 29)]
    monkeypatch.setattr(products, "published_dates", lambda: dates)
    for code in ("taling", "taling_stock"):
        pool = next(p for p in products.LADDER if p["code"] == code)["desc"]
        seen = {i["desc"] for d in dates
                for i in products.ladder_items(d) if i["code"] == code}
        assert seen == set(pool), f"{code} 문구 {len(pool) - len(seen)}개가 안 나온다"
