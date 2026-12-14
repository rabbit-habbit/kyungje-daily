"""오늘 발행이 구독자에게 실제로 닿았는지 기계가 판정한다.

2026-12-14에 그룹톡이 실패하고 아티클이 아예 안 돌았는데, 10:15 점검은
"발행과 카톡 알림은 정상"이라고 보고했다. 대표님 카톡만 성공했고 그것만
보고 판단한 것이다. 구독자는 그날 치를 못 받았고, 대표님이 저녁에
발견했다.

사람(모델)의 판단에 맡기면 또 놓친다. 그래서 여기서 **기계가 판정한다.**
한 줄이라도 ✗면 exit 1. 점검 작업은 이 결과를 맨 위에 그대로 옮긴다.

쓰는 법:
  python tools/check_today.py              # 오늘(KST)
  python tools/check_today.py 2026-12-14   # 날짜 지정
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
REPO = "rabbit-habbit/kyungje-daily"

# (워크플로 이름, 없으면 사고인가)
FLOWS = [
    ("Daily Brief", True),
    ("Publ Group Post", True),
    ("Publ Article Post", True),
]


def gh(*args: str) -> str:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"gh 실패: {' '.join(args)}\n{out.stderr[:300]}")
    return out.stdout


def runs_today(date_iso: str) -> list[dict]:
    raw = gh("run", "list", "--repo", REPO, "--limit", "40", "--json",
             "name,status,conclusion,createdAt,databaseId,event")
    out = []
    for r in json.loads(raw):
        d = datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")).astimezone(KST)
        if d.strftime("%Y-%m-%d") == date_iso:
            r["kst"] = d.strftime("%H:%M")
            out.append(r)
    return out


def log_of(run_id: int) -> str:
    try:
        return gh("run", "view", str(run_id), "--repo", REPO, "--log")
    except Exception:
        return ""


def http_code(url: str) -> int:
    # 워커는 파이썬 기본 User-Agent(Python-urllib/..)를 403으로 막는다.
    # 평범한 브라우저 UA로 보낸다. 대표님 정보는 아무것도 싣지 않는다.
    req = urllib.request.Request(
        url, method="GET",
        headers={"User-Agent": "Mozilla/5.0 (link check)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def main() -> int:
    date_iso = sys.argv[1] if len(sys.argv) > 1 else datetime.now(KST).strftime("%Y-%m-%d")
    today = runs_today(date_iso)
    lines: list[tuple[bool, str]] = []

    picked: dict[str, dict] = {}
    for name, _ in FLOWS:
        # gh run list는 최신이 먼저다. [0]이 오늘의 마지막 실행이다.
        mine = [r for r in today if r["name"] == name]
        ok = [r for r in mine if r["conclusion"] == "success"]
        if ok:
            r = ok[0]
            picked[name] = r
            lines.append((True, f"{name}: 성공 ({r['kst']} KST)"))
        elif mine:
            r = mine[0]
            lines.append((False, f"{name}: **{r['conclusion']}** ({r['kst']} KST, run {r['databaseId']})"))
        else:
            lines.append((False, f"{name}: **오늘 아예 안 돌았다**"))

    brief = picked.get("Daily Brief")
    if brief:
        lg = log_of(brief["databaseId"])
        lines.append((("✓ 카카오톡 알림 전송 완료" in lg),
                      "대표님 카톡 전송" + ("" if "✓ 카카오톡 알림 전송 완료" in lg else " **실패**")))
        # ★ 구독자가 실제로 열 수 있는 링크인가. 2026-12-14에 죽은 링크가 나갔다.
        m = re.findall(r"https://economy-proxy[^\s\"'<]+", lg)
        if m:
            url = m[-1].rstrip(")")
            code = http_code(url)
            lines.append((code == 200, f"서명 링크 응답: HTTP {code}"
                                       + ("" if code == 200 else " **구독자가 못 연다**"))) 
        else:
            lines.append((False, "서명 링크를 로그에서 못 찾았다"))
        if "[rate]" in lg and ("::error" in lg or "기준금리 불일치" in lg):
            hit = next((l for l in lg.splitlines() if "기준금리 불일치" in l), "")
            lines.append((False, "기준금리 상수가 낡았다: " + hit.split("[rate]")[-1].strip()[:120]))

    grp = picked.get("Publ Group Post")
    if grp:
        lg = log_of(grp["databaseId"])
        mark = "GROUPTALK" + "_SENT_MARK"
        lines.append((mark in lg, "그룹톡 발송 표식" + ("" if mark in lg else " **없음**")))

    art = picked.get("Publ Article Post")
    if art:
        lg = log_of(art["databaseId"])
        lines.append(("발행 완료" in lg, "아티클 등록" + ("" if "발행 완료" in lg else " **확인 안 됨**")))
        lines.append(("유료 콘텐츠 연결 완료" in lg,
                      "유료 카탈로그 연결" + ("" if "유료 콘텐츠 연결 완료" in lg else " **안 됨**")))

    bad = [m for ok, m in lines if not ok]
    print(f"=== {date_iso} 발행 점검 ===")
    for ok, m in lines:
        print(("  OK  " if ok else "  ✗   ") + m)
    print()
    if bad:
        print(f"★ 사고 {len(bad)}건. 구독자에게 안 닿았을 수 있다. 대표님께 맨 위에 보고할 것.")
        return 1
    print("구독자에게 닿는 경로 전부 정상.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
