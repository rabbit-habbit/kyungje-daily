"""오늘 약속한 "그날 확인"을 적어두고, 그날 아침에 꺼내 준다.

2026-11-30 브리핑에만 12/1 수출입, 12/2 예산안 처리, 12/9 FOMC 세 개가 걸렸다.
대표님이 "이렇게 다뤘으면 12/2 즈음에 팔로업 해줘야 해"라고 했다.

사람이 기억할 수도 있지만 매일 세 개씩 쌓이면 못 한다. 그래서 모델이 카드를
쓰면서 날짜를 적게 하고, 그 날짜 아침에 프롬프트 맨 앞으로 꺼내 준다.
구독자 입장에서는 "저번에 말한 그거 어떻게 됐지"가 저절로 따라온다.

설계에서 신경 쓴 것:
  · **모델이 적은 것을 그대로 믿지 않는다.** 날짜가 과거거나 너무 멀면 버린다.
    믿고 넣었다가 "2026-13-45에 확인"이 들어오면 영영 안 꺼내진다.
  · **하루 3개까지만 받는다.** 상한이 없으면 모델이 문장마다 날짜를 적는다.
  · **꺼낸 것은 그날 닫는다.** 모델이 안 써줘도 닫는다. 안 닫으면 같은 항목이
    매일 따라붙어서 프롬프트가 불어난다. 놓친 건 린트가 따로 알려준다.
  · **지난 것은 치운다.** 기한이 2주 넘게 지난 항목은 버린다. 그때 못 꺼냈으면
    이제 와서 꺼내도 독자에게는 남의 이야기다.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "state" / "followups.json"

MAX_PER_DAY = 3        # 하루에 새로 받는 개수
MAX_AHEAD_DAYS = 60    # 이보다 먼 날짜는 안 받는다
EXPIRE_DAYS = 14       # 기한이 이만큼 지나면 버린다
MAX_NOTE = 100


def _parse(d: str) -> date | None:
    try:
        return datetime.strptime(d.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError, TypeError):
        return None


def load(path: Path | None = None) -> list[dict]:
    p = path or STORE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        # 창고가 깨졌다고 발행을 멈추지 않는다. 팔로업은 있으면 좋은 것이다.
        logger.warning("팔로업 창고를 읽지 못했다 (%s) - 빈 목록으로 간다", exc)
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


def due(items: list[dict], today: str) -> list[dict]:
    """오늘 꺼낼 것. 기한이 지난 것도 아직 안 닫혔으면 꺼낸다."""
    t = _parse(today)
    if not t:
        return []
    out = []
    for it in items:
        if it.get("done"):
            continue
        d = _parse(it.get("date", ""))
        if d and d <= t:
            out.append(it)
    return sorted(out, key=lambda x: x.get("date", ""))


def accept(raw, today: str) -> list[dict]:
    """모델이 낸 followups를 검사해서 받을 것만 추린다."""
    t = _parse(today)
    if not t or not isinstance(raw, (list, tuple)):
        return []
    out = []
    for x in raw:
        if not isinstance(x, dict):
            continue
        d = _parse(str(x.get("date", "")))
        note = str(x.get("note") or "").strip()
        if not d or not note:
            continue
        # 과거 날짜는 약속이 아니다. 너무 먼 날짜는 그때 가서 의미가 없다.
        if d <= t or d > t + timedelta(days=MAX_AHEAD_DAYS):
            logger.info("팔로업 날짜가 범위를 벗어나 버린다: %s (%s)", d, note[:30])
            continue
        out.append({
            "date": d.isoformat(),
            "note": note[:MAX_NOTE],
            "created": t.isoformat(),
            "done": None,
        })
        if len(out) >= MAX_PER_DAY:
            break
    return out


def merge(items: list[dict], new: list[dict]) -> list[dict]:
    """같은 날짜에 같은 말이 또 들어오면 받지 않는다."""
    seen = {(x.get("date"), x.get("note")) for x in items}
    return items + [x for x in new if (x["date"], x["note"]) not in seen]


def close(items: list[dict], closed: list[dict], today: str) -> list[dict]:
    """오늘 꺼낸 것을 닫는다. 같은 객체를 받으므로 id로 맞춘다."""
    ids = {id(x) for x in closed}
    for it in items:
        if id(it) in ids:
            it["done"] = today
    return items


def prune(items: list[dict], today: str) -> list[dict]:
    """닫힌 지 오래됐거나 기한이 한참 지난 것을 치운다."""
    t = _parse(today)
    if not t:
        return items
    cutoff = t - timedelta(days=EXPIRE_DAYS)
    out = []
    for it in items:
        d = _parse(it.get("date", ""))
        if it.get("done"):
            # 닫힌 것은 기록으로 조금 남겼다가 치운다
            dd = _parse(it["done"])
            if dd and dd >= cutoff:
                out.append(it)
            continue
        if d and d < cutoff:
            logger.info("기한이 지나 치운다: %s (%s)", it.get("date"), it.get("note", "")[:30])
            continue
        out.append(it)
    return out


def as_prompt_block(items: list[dict], today: str) -> str:
    """프롬프트에 끼울 블록. 꺼낼 게 없으면 빈 문자열."""
    if not items:
        return ""
    lines = []
    for it in items:
        d = _parse(it["date"])
        when = f"{d.month}/{d.day}" if d else it["date"]
        made = _parse(it.get("created", "")) if it.get("created") else None
        made_s = f" (「{made.month}/{made.day}」자에 예고)" if made else ""
        late = ""
        t = _parse(today)
        if d and t and d < t:
            late = " ※ 예고한 날이 지났다. 늦었더라도 결론을 전한다"
        lines.append(f"- {when}{made_s}: {it['note']}{late}")
    return f"""

[오늘 챙길 팔로업]
{chr(10).join(lines)}

★ 위 항목은 **지난 브리핑에서 독자에게 "이 날 보자"고 예고한 것**이다.
  해당 뉴스를 오늘 카드로 다시 다루되, 새 소식인 척하지 말고
  **예고했던 그 일의 결론**으로 쓴다.
  → "11/30에 12/2까지 결론이 난다고 전해드렸죠. 어제 국회에서 ..."
  결론이 아직 안 났으면 안 났다고 쓰고, 다음 날짜를 다시 followups에 적는다.
  오늘 뉴스 가치가 전혀 없으면 억지로 싣지 않아도 된다. 그때는 그냥 건너뛴다."""


def pending(items: list[dict], today: str) -> list[dict]:
    """아직 날짜가 오지 않은 예약. 오늘 꺼낼 것(due)과는 겹치지 않는다."""
    return [
        it for it in items
        if isinstance(it, dict) and not it.get("done")
        and str(it.get("date") or "") > today
    ]


def as_pending_block(items: list[dict], today: str) -> str:
    """아직 날짜가 안 온 예약을 모델에게 보여준다.

    왜 보여주는가. 예고는 한 번으로 끝나야 하는데, "이틀 연속까지"라는 상한만
    두면 하루 걸러 계속 실을 수 있다. 12/2 FOMC 예고, 12/7 또 예고, 12/8에 또
    - 독자는 결론도 안 난 같은 이야기를 네 번 읽는다.

    그런데 오늘 프롬프트에는 **그날 꺼낼 팔로업만** 들어간다. 즉 모델은
    "12/10에 결론이 난다"는 자기 예약을 오늘 볼 수 없었다. 날짜를 모르면
    "그 날짜까지 참아라"는 지시를 지킬 방법이 없다. 그래서 따로 끼운다.
    """
    if not items:
        return ""
    lines = []
    for it in items:
        d = _parse(str(it.get("date") or ""))
        when = f"{d.month}/{d.day}" if d else it.get("date")
        lines.append(f"- {when}: {it.get('note')}")
    return f"""

[이미 예약해둔 것 - 그날까지는 싣지 않는다]
{chr(10).join(lines)}

★ 위는 지난 브리핑에서 독자에게 "이 날 보자"고 **이미 예고한** 것이다.
  오늘은 그 날이 아니다. 결과가 나오는 날에 자리를 준다.
  확률이 올라갔다·사실상 확정이라는 식으로 숫자만 바꿔 다시 싣지 않는다.
  단, 그 사건에 **예고 내용과 다른 새 사실**이 생겼다면 그건 새 뉴스다."""
