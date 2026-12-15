"""이미 발행된 퍼블 아티클을 제자리에서 고친다 (지표 바 숫자 / 본문 문장).

왜 제자리 수정인가:
  글을 지우고 다시 올리면 URL(.../-783154)과 조회수가 바뀐다. 이미 그룹톡으로
  나간 링크도 죽는다. 그래서 같은 글을 열어 본문 HTML의 숫자만 바꾼다.
  2026-12-09에 처음 썼다. 그 전까지 코드와 에러 문구는 "기존 글을 지운 뒤
  --force"만 안내했는데, 지울 필요가 없다.

안전장치:
  - 지표 바(📌 기준금리 … </div>) 구간 안에서만 치환한다. 12/7 뉴스 카드의
    "현재 미국 기준금리 3.75~4.00%"는 맞는 값이라 건드리면 안 된다.
  - 구간 안에 바꿀 문자열이 정확히 하나씩 있어야 한다. 둘 이상이면 멈춘다.
  - 클릭 전에 그 행의 제목을 대조한다. 목록 순서는 새 글이 올라오면 밀린다.
  - --apply 를 주지 않으면 읽기만 하고 저장 버튼을 누르지 않는다.
  - 본문을 통째로 바꾸지 않는다. Source code 안의 HTML은 에디터가 이미
    정규화한 형태라, 아카이브 파일로 덮어쓰면 상단 [필독] 안내와 그날
    그룹톡 멘트가 날아간다.

쓰는 법:
  # 읽기만 (저장 안 함)
  python tools/fix_publ_post.py --row 0 --label 26/12/8/화
  # 실제 저장
  python tools/fix_publ_post.py --row 0 --label 26/12/8/화 --apply
  # 바꿀 짝을 직접 주기 (기본값은 한국 3.00→3.25, 미국 3.75→4.00)
  python tools/fix_publ_post.py --row 3 --label 26/12/4/금 \\
      --pairs "3.75%=4.00%,-0.50%p=-0.75%p" --apply

  # 본문 문장 고치기 (쉼표가 든 긴 문장은 --pairs로 못 준다)
  python tools/fix_publ_post.py --row 0 --label 26/12/14/월 \\
      --edits edits.json --apply

--row 는 목록 화면의 위에서부터 0번. 먼저 --label 과 대조하므로 틀리면 멈춘다.

--edits 는 [{"old": "...", "new": "..."}, ...] 꼴의 JSON 파일이다. 본문 어디든
바꾸되 **각 old가 본문에 정확히 하나** 있어야 한다. 둘 이상이면 어느 것인지
알 수 없으므로 멈춘다. 지표 바와 달리 구간을 좁히지 않으니 old를 넉넉히 길게
준다. 2026-12-14에 처음 썼다 (역접이 틀린 문장 하나, 보유세 방향을 안 밝힌
문장 하나).
"""
import argparse
import html as html_mod
import json
import logging
import re
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
from dotenv import load_dotenv
load_dotenv(ROOT / ".env", override=True)
from pipeline.notify_publ import _dismiss_overlays
from pipeline.notify_publ_article import LIST_URL, SESSION_PATH, _perform_login

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("fix_publ")
OUT = ROOT / ".publ_images"
OUT.mkdir(parents=True, exist_ok=True)

BAR_START = "📌 기준금리"
# 지표 바는 자기 <div> 하나다. 금리차 괄호까지 포함해야 -0.50%p 같은 값도
# 같은 구간 안에서 고칠 수 있다.
BAR_END = "</div>"
DEFAULT_PAIRS = [("3.00%", "3.25%"), ("3.75%", "4.00%")]


def patch_bar(html: str, pairs: list[tuple[str, str]] | None = None) -> tuple[str, list[str]]:
    """지표 바 구간 안의 문자열만 바꾼다. 못 바꾸면 사유를 돌려준다."""
    pairs = pairs or DEFAULT_PAIRS
    notes = []
    i = html.find(BAR_START)
    if i < 0:
        return html, ["지표 바를 찾지 못했습니다 (📌 기준금리 없음)"]
    if html.count(BAR_START) != 1:
        return html, [f"지표 바가 {html.count(BAR_START)}개입니다 - 손대지 않습니다"]
    j = html.find(BAR_END, i)
    if j < 0:
        return html, ["지표 바 끝(</div>)을 찾지 못했습니다"]
    bar = html[i:j]
    for old, new in pairs:
        n = bar.count(old)
        if n == 0:
            notes.append(f"'{old}'가 지표 바에 없습니다 (이미 고쳐졌을 수 있습니다)")
            continue
        if n > 1:
            return html, [f"지표 바 안에 '{old}'가 {n}개 - 어느 것인지 알 수 없어 손대지 않습니다"]
        bar = bar.replace(old, new)
        notes.append(f"{old} -> {new}")
    return html[:i] + bar + html[j:], notes


def patch_text(html: str, edits: list[dict]) -> tuple[str, list[str]]:
    """본문 어디서든 바꾼다. 각 old가 정확히 하나일 때만 손댄다.

    구간을 안 좁히는 대신 "하나뿐"을 조건으로 건다. 짧은 문자열을 주면
    여러 군데가 걸려 멈추게 되는데, 그게 엉뚱한 자리를 고치는 것보다 낫다.
    """
    notes = []
    out = html
    for e in edits:
        old, new = e["old"], e["new"]
        n = out.count(old)
        if n == 0:
            return html, [f"본문에 없습니다 (이미 고쳐졌을 수 있습니다): {old[:40]}..."]
        if n > 1:
            return html, [f"본문에 {n}군데 있습니다 - 어느 것인지 알 수 없어 멈춥니다: {old[:40]}..."]
        out = out.replace(old, new)
        notes.append(f"{old[:34]}... -> {new[:34]}...")
    return out, notes


def run(row_index: int, label: str, apply: bool,
        pairs: list[tuple[str, str]] | None = None,
        edits: list[dict] | None = None) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(
            viewport={"width": 1440, "height": 1000}, locale="ko-KR",
            extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5"},
            storage_state=str(SESSION_PATH) if SESSION_PATH.exists() else None,
        )
        page = ctx.new_page()
        try:
            page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(3_500)
            if "/posts" not in page.url:
                _perform_login(page, os.environ["PUBL_EMAIL"], os.environ["PUBL_PASSWORD"])
                page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(3_500)
            ctx.storage_state(path=str(SESSION_PATH))
            _dismiss_overlays(page)

            # 행 확인: 인덱스가 밀렸으면 여기서 멈춘다
            rows = page.evaluate("""() => Array.from(document.querySelectorAll('div'))
                .filter(d => (d.innerText||'').trim() === '상세' && d.children.length === 0)
                .map(d => { let el = d.parentElement, row = null, n = 0;
                  const c = (s,t) => s.split(t).length - 1;
                  while (el && n < 12) { const t = el.innerText || '';
                    if (c(t,'삭제') === 1) row = el; else if (row) break;
                    el = el.parentElement; n++; }
                  return row ? (row.innerText||'').split('\\n')[0] : ''; })""")
            if row_index >= len(rows) or label not in rows[row_index]:
                raise RuntimeError(
                    f"행 {row_index}의 제목이 '{rows[row_index] if row_index < len(rows) else '(없음)'}'"
                    f" - '{label}'를 기대했습니다. 목록이 바뀐 것 같아 멈춥니다."
                )
            log.info("대상 행 %d: %s", row_index, rows[row_index])

            page.get_by_text("상세", exact=True).nth(row_index).click(force=True)
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(5_000)
            post_url = page.url
            log.info("상세 URL: %s", post_url)

            # 연필(수정) 아이콘: '포스트 상세' 제목 옆 버튼
            head = page.get_by_text("포스트 상세", exact=True).first
            pencil = head.locator("xpath=..").locator("button")
            log.info("제목 옆 버튼 %d개", pencil.count())
            pencil.first.click()
            page.wait_for_timeout(4_000)
            log.info("수정 화면 URL: %s", page.url)

            sc = page.locator('button[aria-label="Source code"]')
            if sc.count() == 0:
                page.screenshot(path=str(OUT / f"edit_no_sourcecode_{row_index}.png"), full_page=True)
                raise RuntimeError("수정 화면에서 Source code 버튼을 찾지 못했습니다")
            sc.first.click()
            page.wait_for_timeout(2_500)
            ta = page.locator(".tox-dialog textarea").first
            ta.wait_for(state="visible", timeout=15_000)
            before = ta.input_value()
            (OUT / f"src_before_{row_index}.html").write_text(before, encoding="utf-8")
            log.info("본문 %d자", len(before))

            if edits:
                after, notes = patch_text(before, edits)
            else:
                after, notes = patch_bar(before, pairs)
            for n in notes:
                log.info("  · %s", n)
            if after == before:
                log.warning("바뀐 것이 없습니다 - 저장하지 않습니다")
                return
            (OUT / f"src_after_{row_index}.html").write_text(after, encoding="utf-8")
            if edits:
                for e in edits:
                    k = after.find(e["new"])
                    log.info("수정 후: ...%s...", after[max(0, k - 40):k + len(e["new"]) + 40])
            else:
                i = after.find(BAR_START)
                log.info("수정 후 지표 바: %s", after[i:i + 260])

            if not apply:
                log.info("🧪 DRY-RUN - 저장하지 않고 종료합니다")
                return

            ta.evaluate(
                "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles:true})); }",
                after,
            )
            page.wait_for_timeout(500)
            page.locator('.tox-dialog button:has-text("Save")').click()
            page.wait_for_timeout(2_000)

            labels = page.evaluate("""() => Array.from(document.querySelectorAll('button'))
                .map(b => (b.innerText||'').trim()).filter(Boolean)""")
            log.info("화면 버튼: %s", labels)
            save = page.locator(
                'button:has-text("수정"), button:has-text("저장"), button:has-text("완료")'
            ).last
            log.info("저장 버튼 텍스트: %s", save.inner_text())
            page.screenshot(path=str(OUT / f"before_save_{row_index}.png"), full_page=True)
            save.click()
            page.wait_for_timeout(5_000)
            page.screenshot(path=str(OUT / f"after_save_{row_index}.png"), full_page=True)
            log.info("저장 후 URL: %s", page.url)

            # 검증: 상세를 다시 읽어 숫자를 확인
            page.goto(post_url, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(5_000)
            txt = page.evaluate("() => document.body.innerText")
            if edits:
                plain = re.sub(r"<[^>]+>", "", txt)
                bad = []
                # ★ publ은 저장하면서 글자를 다시 인코딩한다 (… → &hellip;,
                #   · → &middot;). 그대로 비교하면 멀쩡히 저장된 글을 두고
                #   "안 바뀌었다"고 외친다. 2026-12-15에 실제로 그랬고, 그걸
                #   믿고 다시 돌리면 두 번 고치게 된다. 엔티티를 풀고 공백을
                #   눌러서 비교한다.
                def _norm(x: str) -> str:
                    x = html_mod.unescape(re.sub(r"<[^>]+>", "", x))
                    return re.sub(r"\s+", " ", x).strip()

                plain = _norm(plain)
                for e in edits:
                    o = _norm(e["old"])
                    n_ = _norm(e["new"])
                    if o in plain:
                        bad.append(f"옛 문장이 아직 보입니다: {o[:40]}...")
                    elif n_ not in plain:
                        bad.append(f"새 문장이 안 보입니다: {n_[:40]}...")
                if bad:
                    for m in bad:
                        log.error("  ✗ %s", m)
                    raise RuntimeError("저장은 했으나 본문이 바뀌지 않았습니다")
                log.info("✅ 반영 확인 (본문 %d곳)", len(edits))
                return
            line = next((l for l in txt.split("\n") if BAR_START in l), "(지표 바 줄 없음)")
            log.info("검증: %s", line)
            # 바꾼 값이 보이고 옛 값이 사라졌는지 짝마다 확인한다.
            bad = [
                f"'{old}'가 아직 보입니다" if old in line else f"'{new}'가 안 보입니다"
                for old, new in (pairs or DEFAULT_PAIRS)
                if old in line or new not in line
            ]
            if bad:
                for m in bad:
                    log.error("  ✗ %s", m)
                raise RuntimeError("저장은 했으나 지표 바가 바뀌지 않았습니다")
            log.info("✅ 반영 확인")
        finally:
            b.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="발행된 퍼블 아티클의 지표 바 숫자를 제자리에서 고친다")
    ap.add_argument("--row", type=int, required=True, help="목록 위에서부터 0번")
    ap.add_argument("--label", required=True, help="그 행의 제목 일부. 안 맞으면 멈춘다 (예: 26/12/8/화)")
    ap.add_argument("--apply", action="store_true", help="주지 않으면 읽기만 하고 저장하지 않는다")
    ap.add_argument(
        "--pairs",
        help='바꿀 짝. 예: "3.75%%=4.00%%,-0.50%%p=-0.75%%p" '
             "(기본값: 3.00%%=3.25%%,3.75%%=4.00%%)",
    )
    ap.add_argument("--edits", help='본문 치환 JSON 파일. [{"old": "...", "new": "..."}, ...]')
    a = ap.parse_args()
    pairs = None
    if a.pairs:
        pairs = []
        for part in a.pairs.split(","):
            if "=" not in part:
                ap.error(f"--pairs 형식이 '옛값=새값'이 아닙니다: {part}")
            old, new = part.split("=", 1)
            pairs.append((old.strip(), new.strip()))
    edits = None
    if a.edits:
        edits = json.loads(Path(a.edits).read_text(encoding="utf-8"))
        if not isinstance(edits, list) or not all(
                isinstance(e, dict) and "old" in e and "new" in e for e in edits):
            ap.error('--edits 는 [{"old": "...", "new": "..."}, ...] 이어야 합니다')
    run(a.row, a.label, a.apply, pairs, edits)
