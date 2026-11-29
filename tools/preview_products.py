"""상품 블록(사다리·트리거)이 실제로 어떻게 보이는지 HTML로 뽑는다.

문구나 사진을 고친 뒤 "그래서 구독자 화면에 어떻게 뜨는데"를 확인하는 용도다.
표로 요약하면 사진이 안 보이고 문구가 잘려서 판단이 안 된다는 지적을 받고
만들었다 (2026-11-29).

  .venv/bin/python tools/preview_products.py [출력경로]

기본 출력은 저장소 바로 바깥의 상품블록_미리보기.html. docs/ 아래에 두지
않는다 - 거기는 GitHub Pages로 공개되는 자리다.

두 가지를 일부러 이렇게 했다.

1. 스타일과 마크업을 report.html.j2에서 **그대로 떼어 쓴다.** 비슷하게 다시
   그리면 미리보기만 예쁘고 실제와 다른 것을 보게 된다.
2. 사진을 base64로 **파일 안에 박는다.** 외부 주소로 두면 미리보기 렌더러가
   네트워크를 막아 전부 깨진 아이콘으로 나온다.

★ 순번은 docs/archive/의 발행 파일 수로 센다. 저장소가 최신이 아니면 번호가
  통째로 밀린다. 돌리기 전에 git pull 할 것 (11/6 상태로 뽑아 15회 어긋난
  표를 내놓은 적이 있다).
"""

from __future__ import annotations

import base64
import datetime
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from jinja2 import Environment  # noqa: E402

from pipeline import products  # noqa: E402

DAYS_AHEAD = 10
IMG_SRC_RE = re.compile(
    r'src="https://economy-proxy\.rabbit-habbit\.workers\.dev/img/([^"]+)"')


def _embedded_images() -> dict[str, str]:
    out = {}
    for f in sorted((REPO / "docs" / "img").glob("*.jpg")):
        out[f.name] = "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode()
    return out


def _upcoming(n: int) -> list[str]:
    """다음 평일 n개. 브리핑은 평일에만 나간다."""
    d = datetime.date.today()
    out = []
    while len(out) < n:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.isoformat())
    return out


PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>상품 블록 회전 미리보기</title>
<style>{{ style }}</style>
<style>
  body { background:#ECEAE4; padding:24px 16px 60px; }
  h1 { font-size:20px; margin:0 0 6px; }
  .note { font-size:13px; color:#6B6560; line-height:1.7; margin:0 0 22px; max-width:780px; }
  h2 { font-size:15px; margin:34px 0 12px; padding-bottom:6px; border-bottom:2px solid #FF6B35; }
  .grid { display:flex; flex-wrap:wrap; gap:18px; }
  .phone { width:360px; background:#FFFDF5; border:1px solid #DDD6CA; border-radius:14px;
           overflow:hidden; box-shadow:0 2px 8px rgba(0,0,0,.06); }
  .phone-cap { font-size:12.5px; font-weight:700; padding:9px 14px; background:#FFF4E6;
               border-bottom:1px solid #F0E8D8; display:flex; justify-content:space-between; }
  .phone-cap small { font-weight:400; color:#8A827A; }
  .phone-body { padding:4px 14px 14px; }
  .meta { font-size:11px; color:#8A827A; padding:8px 14px 12px; border-top:1px dashed #E6DFD2;
          line-height:1.8; font-family:ui-monospace,Menlo,monospace; word-break:break-all; }
  .kwline { font-size:12px; color:#6B6560; margin:0 0 8px; }
  .kwline b { color:#E8820C; }
</style>
</head><body>
<h1>상품 블록 회전 미리보기</h1>
<p class="note">실제 파이프라인 코드(<code>products.ladder_items()</code>)를 돌려 뽑았습니다.
사진·문구·링크가 구독자에게 나가는 것과 같습니다. 폭 360px은 휴대폰 화면에 맞춘 것이고,
아래 회색 글씨가 문구 번호·사진 파일명·실제 추적 링크입니다.
기준: 발행 {{ n }}회 (마지막 {{ last }}).</p>
<h2>사다리 블록 (매일, 기초다지기와 한줄 인사이트 사이)</h2>
<div class="grid">
{% for day in days %}<div class="phone">
  <div class="phone-cap"><span>{{ day.label }}</span><small>사다리</small></div>
  <div class="phone-body">{{ lad(day['items']) }}</div>
  <div class="meta">{% for it in day['items'] %}{{ it.code }} · {{ it.url.split('&v=')[1].split('&')[0] }} · {{ it.img.rsplit('/',1)[-1] }}<br>{% endfor %}</div>
</div>{% endfor %}
</div>
<h2>기사 트리거 블록 (주 1~2회, 맞는 기사 밑에)</h2>
<div class="grid">
{% for t in trigs %}<div class="phone">
  <div class="phone-cap"><span>{{ t.code }}</span><small>트리거</small></div>
  <div class="phone-body"><p class="kwline">걸리는 키워드: <b>{{ t.kw }}</b></p>{{ trg(t.trigger) }}</div>
</div>{% endfor %}
</div>
</body></html>"""


def build() -> str:
    data = _embedded_images()

    def embed(html: str) -> str:
        return IMG_SRC_RE.sub(
            lambda m: 'src="%s"' % data.get(m.group(1), m.group(0)), html)

    tpl = (REPO / "templates" / "report.html.j2").read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", tpl, re.S).group(1)
    ladder_mk = re.search(r'(  <div class="ladder">.*?\n  </div>)', tpl, re.S).group(1)
    trig_mk = re.search(r'(    <div class="trigbox">.*?\n    </div>)', tpl, re.S).group(1)

    real = products.published_dates()
    future = _upcoming(DAYS_AHEAD)

    days = []
    for k, target in enumerate(future):
        # 그날까지 발행이 쌓였다고 보고 순번을 민다. 하루씩 진짜로 돌려야
        # 세 상품의 시작점이 어긋나는 모습이 그대로 나온다.
        dates = real + future[:k]
        products.published_dates = lambda dates=dates: dates
        wd = "월화수목금"[datetime.date.fromisoformat(target).weekday()]
        days.append({
            "label": f"{int(target[5:7])}/{int(target[8:10])} ({wd})",
            "items": products.ladder_items(target),
        })

    trigs = [
        {
            "code": t["code"],
            "kw": ", ".join(r["kw"]),
            "trigger": {
                "title": t["title"], "intro": t["intro"], "text": r["text"],
                "facts": t["facts"], "cta": t["cta"],
                "img": products.image(t["image"]),
                "url": products.link(t["code"], "article_n", 0, t["angle"]),
                "coupon": None,
            },
        }
        for t in products.TRIGGERS for r in t["rules"]
    ]

    env = Environment()
    lad_t, trig_t = env.from_string(ladder_mk), env.from_string(trig_mk)
    return env.from_string(PAGE).render(
        style=style, days=days, trigs=trigs, n=len(real), last=real[-1],
        lad=lambda items: embed(lad_t.render(ladder=items, mode="share")),
        trg=lambda tr: embed(trig_t.render(trigger=tr, has_attach=True)),
    )


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO.parent / "상품블록_미리보기.html"
    page = build()
    out.write_text(page, encoding="utf-8")
    left = page.count("workers.dev/img/")
    print(f"저장: {out}  ({len(page) // 1024}KB)")
    if left:
        print(f"⚠️  사진 {left}개가 외부 주소로 남았다 - docs/img/에 없는 파일이다")


if __name__ == "__main__":
    main()
