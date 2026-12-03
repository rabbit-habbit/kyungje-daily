"""대표님이 "이건 다뤄줘"라고 지정한 소재를 그날 아침에 꺼내 준다.

2026-12-03 09:53에 "오늘같은 날은 워런버핏 하나 다루면 좋겠는데"를 들었다.
발행 7분 전이었고, 소재를 꽂을 자리가 파이프라인에 없었다. 그날 편에는 못
넣었다. 다음부터 넣을 수 있게 만든 것이 이 창고다.

팔로업(followups.py)과 모양은 같지만 성격이 반대다. 팔로업은 **모델이 적고
모델이 꺼낸다** - 그래서 모델 말을 의심해서 걸러낸다. 여기는 **사람이 적고
모델이 받는다** - 그래서 적힌 대로 내보내고, 안 실렸으면 사람에게 알린다.

설계에서 신경 쓴 것:
  · **하루 한 개만 받는다.** 두 개면 다섯 칸 중 둘이 지정석이 되고 체감도 순
    배열(STEP 3)이 무너진다. 같은 날에 또 적으면 뒤에 적은 것이 이긴다.
  · **자리를 모델이 고르게 한다.** "워런버핏"은 오늘 일어난 일이 아니다.
    뉴스 카드로 만들면 날짜 없는 카드가 되고 독자가 바로 알아본다. 인물·원칙·
    개념은 기초 다지기나 한줄 인사이트가 제 자리다.
  · **지정 소재도 한 칸을 먹는다.** 다섯 칸은 그대로다. 넣는 만큼 체감도
    꼴찌를 버린다. 여섯 칸으로 늘리지 않는다.
  · **안 실리면 알려준다.** 지정한 말이 지면에 한 번도 안 나오면 Actions
    경고를 띄운다. 조용히 빠지면 대표님은 다음 날 아침에야 안다.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "state" / "picks.json"

MAX_AHEAD_DAYS = 60   # 이보다 먼 날짜는 그때 가서 의미가 없다
EXPIRE_DAYS = 7       # 그날 못 쓰면 버린다. 팔로업보다 짧게 둔다
MAX_TOPIC = 120

# 자리를 사람이 못 박을 수도 있게 열어둔다. 기본은 모델이 고르는 것이다.
SLOTS = {
    "auto": "모델이 고른다",
    "news": "뉴스 카드",
    "explainer": "경제 기초 다지기",
    "insight": "한줄 인사이트",
}


def _parse(d: str) -> date | None:
    try:
        return datetime.strptime(str(d).strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError, TypeError):
        return None


def load(path: Path | None = None) -> list[dict]:
    p = path or STORE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        # 창고가 깨졌다고 발행을 멈추지 않는다.
        logger.warning("지정 소재 창고를 읽지 못했다 (%s) - 빈 목록으로 간다", exc)
        return []
    items = data.get("items") if isinstance(data, dict) else data
    return [x for x in (items or []) if isinstance(x, dict)]


def save(items: list[dict], path: Path | None = None) -> Path:
    p = path or STORE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return p


def add(items: list[dict], topic: str, when: str, slot: str = "auto") -> list[dict]:
    """사람이 적는다. 같은 날짜에 이미 있으면 덮어쓴다 (하루 한 개)."""
    topic = str(topic or "").strip()
    d = _parse(when)
    if not topic or not d:
        raise ValueError(f"소재와 날짜가 둘 다 있어야 한다 (topic={topic!r}, date={when!r})")
    if slot not in SLOTS:
        raise ValueError(f"자리는 {'·'.join(SLOTS)} 중 하나다 (받은 값: {slot!r})")
    out = [x for x in items if x.get("date") != d.isoformat() or x.get("done")]
    out.append({
        "date": d.isoformat(),
        "topic": topic[:MAX_TOPIC],
        "slot": slot,
        "done": None,
    })
    return sorted(out, key=lambda x: x.get("date", ""))


def due(items: list[dict], today: str) -> list[dict]:
    """오늘 꺼낼 것. 하루 한 개라 사실상 0개 아니면 1개다.

    기한을 여기서 다시 본다. prune도 같은 기한을 보지만 prune은 발행이
    **끝난 뒤에** 돌기 때문에, due가 안 보면 기한 넘긴 소재가 그날 한 번
    꺼내진 다음에 치워진다. 그리고 아래 "오래된 것 먼저" 때문에 그 묵은
    소재가 오늘 지정한 소재를 밀어낸다. 2026-12-04에 실제로 그랬다.

    오늘 날짜로 적힌 것이 있으면 그것이 이긴다. 사람이 "오늘"이라고 못 박은
    것이기 때문이다. 없으면 기다린 것 중 가장 오래된 것을 꺼낸다.
    """
    t = _parse(today)
    if not t:
        return []
    cutoff = t - timedelta(days=EXPIRE_DAYS)
    live = []
    for it in items:
        if it.get("done"):
            continue
        d = _parse(it.get("date", ""))
        if not d or d > t or d < cutoff:
            continue
        live.append(it)
    if not live:
        return []
    for it in live:
        if _parse(it.get("date", "")) == t:
            return [it]
    return sorted(live, key=lambda x: x.get("date", ""))[:1]


def close(items: list[dict], closed: list[dict], today: str) -> list[dict]:
    """꺼낸 것은 그날 닫는다. 안 닫으면 매일 따라붙는다."""
    ids = {id(x) for x in closed}
    for it in items:
        if id(it) in ids:
            it["done"] = today
    return items


def prune(items: list[dict], today: str) -> list[dict]:
    t = _parse(today)
    if not t:
        return items
    cutoff = t - timedelta(days=EXPIRE_DAYS)
    out = []
    for it in items:
        d = _parse(it.get("date", ""))
        if it.get("done"):
            dd = _parse(it["done"])
            if dd and dd >= cutoff:
                out.append(it)
            continue
        if d and d < cutoff:
            logger.info("지정 소재가 기한을 넘겨 치운다: %s (%s)", it.get("date"), it.get("topic", "")[:30])
            continue
        if d and d > t + timedelta(days=MAX_AHEAD_DAYS):
            logger.info("지정 소재 날짜가 너무 멀어 치운다: %s", it.get("date"))
            continue
        out.append(it)
    return out


# ── 지면에 실렸는지 보는 검사 ────────────────────────────────────────────
_WORD_RE = re.compile(r"[가-힣A-Za-z0-9]{2,}")
# 소재를 적을 때 같이 쓰기 쉬운 말들. 이게 걸려서 "실렸다"가 되면 검사가 무의미하다.
_STOP = {
    "관련", "소식", "이야기", "내용", "하나", "오늘", "최근", "다루", "다뤄",
    "그리고", "에서", "으로", "이야", "얘기", "정도", "부분", "경제", "뉴스",
}


def keywords(topic: str) -> list[str]:
    """소재에서 지면을 훑을 낱말을 뽑는다. 긴 것이 먼저다."""
    found = [w for w in _WORD_RE.findall(str(topic or "")) if w not in _STOP]
    return sorted(set(found), key=len, reverse=True)


def covered(topic: str, surface: str) -> bool:
    """지정 소재가 지면에 한 번이라도 나왔는가.

    띄어쓰기는 세지 않는다 - "워런버핏"으로 적어도 지면의 "워런 버핏"은
    실린 것이다. 낱말 하나만 걸려도 통과시킨다. 이 검사는 **통째로 빠진
    경우**를 잡는 것이고, 제대로 다뤘는지는 사람이 읽고 판단한다.
    """
    words = keywords(topic)
    if not words:
        return True  # 볼 게 없으면 시비 걸지 않는다
    flat = re.sub(r"\s+", "", str(surface or ""))
    return any(re.sub(r"\s+", "", w) in flat for w in words)


def as_prompt_block(items: list[dict], today: str = "") -> str:
    """프롬프트에 끼울 블록. 꺼낼 게 없으면 빈 문자열."""
    if not items:
        return ""
    it = items[0]
    d = _parse(it.get("date", ""))
    late = ""
    t = _parse(today) if today else None
    if d and t and d < t:
        late = f" ※ {d.month}/{d.day}에 넣기로 한 것이 밀렸다. 오늘 넣는다"
    where = SLOTS.get(it.get("slot", "auto"), SLOTS["auto"])
    return f"""

[오늘 반드시 다룰 소재 - 대표님 지정]
- {it.get('topic', '')} (자리: {where}){late}

★ 이것은 대표님이 직접 지정한 소재다. 오늘 지면에 **반드시** 들어간다.
  web_search로 먼저 조사한 뒤 쓴다. 아는 것만으로 쓰지 않는다.
★ 자리가 "모델이 고른다"면 셋 중에서 고른다.
  ① 오늘·어제 실제로 일어난 일이면 → 뉴스 카드 (STEP 2·4)
  ② 인물·원칙·개념처럼 날짜가 없으면 → 경제 기초 다지기 (STEP 6)
  ③ 한 문장으로 충분하면 → 한줄 인사이트 (STEP 5)
  날짜 없는 소재를 뉴스 카드로 만들지 않는다. "오늘"이 없는 카드는 독자가
  바로 알아본다. 인물 이름이 왔는데 그 사람이 오늘 한 일이 없으면 ②다.
★ ②로 가는 경우 STEP 6의 "오늘 본문에 등장한 용어만 고른다"는 제약은 이 소재에
  적용하지 않는다. 독자가 왜 읽어야 하는지는 그 제약으로 담보하는 것인데, 지정
  소재는 그 판단이 이미 끝난 것이다. 대신 **오늘 지면과 이어 붙인다** - 첫
  문장에서 오늘 뉴스 중 하나를 짚고 거기서 넘어간다. 쓰는 방식(3~5문장, 질문형
  제목, 인과 생략 금지)은 STEP 6 그대로다.
★ 뉴스 카드로 넣는 경우 **다섯 칸은 그대로다.** 체감도 꼴찌 한 장을 버리고
  그 자리에 넣는다. 여섯 칸으로 늘리지 않는다.
★ 겹침 금지(STEP 2-2)와 체감도 순 배열(STEP 3)은 그대로 적용된다.
  지정 소재라고 1번 자리에 올리지 않는다.
★ 톤은 평소와 같다. "대표님이 다뤄달라고 하신"처럼 지정받은 티를 내지 않고,
  독자에게는 그냥 오늘의 한 꼭지로 읽혀야 한다."""


def main(argv: list[str] | None = None) -> int:
    """손으로 적는 입구.

        python -m pipeline.picks add "워런버핏 투자 원칙" 2026-12-04
        python -m pipeline.picks add "워런버핏" 2026-12-04 --slot explainer
        python -m pipeline.picks list
    """
    args = list(argv if argv is not None else sys.argv[1:])
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cmd = args.pop(0) if args else "list"

    if cmd == "list":
        items = load()
        if not items:
            print("지정된 소재가 없다.")
            return 0
        for it in items:
            mark = f"완료 {it['done']}" if it.get("done") else "대기"
            print(f"{it.get('date')}  [{mark}]  {it.get('topic')}  (자리: {it.get('slot')})")
        return 0

    if cmd == "add":
        slot = "auto"
        if "--slot" in args:
            i = args.index("--slot")
            slot = args[i + 1] if i + 1 < len(args) else ""
            del args[i:i + 2]
        if len(args) < 2:
            print('사용법: add "소재" YYYY-MM-DD [--slot auto|news|explainer|insight]')
            return 2
        topic, when = args[0], args[1]
        items = add(load(), topic, when, slot)
        p = save(items)
        print(f"적었다: {when}  {topic}  (자리: {slot})\n  → {p}")
        return 0

    print(f"모르는 명령이다: {cmd}  (add | list)")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
