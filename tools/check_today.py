"""오늘 발행이 구독자에게 실제로 닿았는지 기계가 판정한다.

2026-12-14에 그룹톡이 실패하고 아티클이 아예 안 돌았는데, 10:15 점검은
"발행과 카톡 알림은 정상"이라고 보고했다. 대표님 카톡만 성공했고 그것만
보고 판단한 것이다. 구독자는 그날 치를 못 받았고, 대표님이 저녁에
발견했다.

사람(모델)의 판단에 맡기면 또 놓친다. 그래서 여기서 **기계가 판정한다.**
한 줄이라도 ✗면 exit 1. 점검 작업은 이 결과를 맨 위에 그대로 옮긴다.

2026-12-18에는 반대로 틀렸다. 대표님 카톡 단계 하나가 접속 타임아웃으로
죽었을 뿐인데 워크플로 전체를 실패로 보고 "구독자에게 안 닿았을 수 있다"고
외쳤다. 더 나쁜 건, 실패한 실행은 picked에서 빠져서 **서명 링크 검사가 통째로
건너뛰어졌다는 것**이다. 제일 중요한 검사가 조용히 사라졌다.

그래서 판정을 둘로 나눈다. 구독자에게 닿는 경로(그룹톡·아티클·링크)만
사고로 센다. 대표님 카톡은 따로 적되 사고로 세지 않는다 - 경로가 다르고,
실패해도 구독자는 받는다. 그리고 카톡 단계만 죽은 실행은 발행 자체는
정상이므로 그 로그로 링크까지 끝까지 검사한다.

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


# 카톡 알림 단계. 이름이 바뀌면 여기만 고친다.
_KAKAO_STEP = re.compile(r"카톡|카카오")


def failed_steps(run_id: int) -> list[str]:
    """실패한 단계 이름들. 못 읽으면 빈 목록(= 판단 보류)."""
    try:
        raw = gh("run", "view", str(run_id), "--repo", REPO, "--json", "jobs")
    except Exception:  # noqa: BLE001
        return []
    out = []
    for job in json.loads(raw).get("jobs", []):
        for st in job.get("steps", []):
            if st.get("conclusion") == "failure":
                out.append(st.get("name", ""))
    return out


def kakao_only(run_id: int) -> bool:
    """죽은 단계가 카톡뿐인가. 그러면 발행 자체는 멀쩡하다."""
    steps = failed_steps(run_id)
    return bool(steps) and all(_KAKAO_STEP.search(n) for n in steps)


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


def kakao_why(lg: str) -> str:
    """카톡이 왜 실패했는지 한 줄로. 성공했거나 모르겠으면 빈 문자열.

    토큰 만료와 일시적 장애는 할 일이 다르다. KOE322면 재발급,
    접속 타임아웃이면 다음 발행 때 대개 그냥 된다.

    ★ 로그 전체를 뒤지면 안 된다. 워크플로가 "KOE322이면 재발급이
      필요합니다"라는 **안내 문구**를 실패할 때마다 찍는다. 그걸 실제
      오류로 읽고 2026-12-18에 멀쩡한 토큰을 만료됐다고 했다.
      실패를 적은 그 줄만 본다.
    """
    hit = next((l for l in lg.splitlines() if "카카오톡 알림 실패" in l), "")
    if "KOE322" in hit or "expired_or_invalid_refresh_token" in hit:
        return " - 토큰 만료, 재발급 필요 (README '카톡 토큰 재발급')"
    if "timed out" in hit or "ConnectTimeout" in hit:
        return " - 접속 타임아웃 (토큰 문제 아님, 대개 다음 발행 때 복구)"
    if hit:
        return " - " + hit.split("실패")[-1].lstrip(" :(")[:90]
    return ""


def main() -> int:
    date_iso = sys.argv[1] if len(sys.argv) > 1 else datetime.now(KST).strftime("%Y-%m-%d")
    today = runs_today(date_iso)
    lines: list[tuple[bool, str]] = []   # 구독자에게 닿는 경로. ✗면 사고
    notes: list[tuple[bool, str]] = []   # 구독자와 무관. 적되 사고로 안 센다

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
            # ★ 카톡 단계만 죽었으면 발행 자체는 정상이다. 2026-12-18에 이걸
            #   사고로 세서 헛경고가 났고, 링크 검사까지 건너뛰었다.
            if name == "Daily Brief" and kakao_only(r["databaseId"]):
                picked[name] = r
                lines.append((True, f"{name}: 성공 ({r['kst']} KST) "
                                    f"※ 카톡 단계만 실패, 발행 자체는 정상"))
            else:
                lines.append((False, f"{name}: **{r['conclusion']}** "
                                     f"({r['kst']} KST, run {r['databaseId']})"))
        else:
            lines.append((False, f"{name}: **오늘 아예 안 돌았다**"))

    brief = picked.get("Daily Brief")
    if brief:
        lg = log_of(brief["databaseId"])
        kakao_ok = "✓ 카카오톡 알림 전송 완료" in lg
        why = "" if kakao_ok else kakao_why(lg)
        notes.append((kakao_ok, "대표님 카톡 전송"
                      + ("" if kakao_ok else " **실패**" + why)))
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
    if notes:
        print()
        print("구독자와 무관:")
        for ok, m in notes:
            print(("  OK  " if ok else "  ✗   ") + m)
    print()
    if bad:
        print(f"★ 사고 {len(bad)}건. 구독자에게 안 닿았을 수 있다. 대표님께 맨 위에 보고할 것.")
        return 1
    print("구독자에게 닿는 경로 전부 정상.")
    if any(not ok for ok, _ in notes):
        print("(대표님 카톡만 실패했다. 구독자 발송과는 경로가 다르다.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
