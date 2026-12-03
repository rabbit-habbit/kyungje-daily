# kyungje-daily

손에 잡히는 경제(MBC) Daily Brief 자동화 보고서.

매일 아침 손경제 에피소드 + 7대 경제지표 + Claude API의 뉴스 요약·인사이트·"래빗해빛" 콘텐츠 소재를 묶어 HTML 보고서로 생성하고 GitHub Pages로 배포합니다.

## 구조

```
kyungje-daily/
├── pipeline/
│   ├── fetch_rss.py        # MBC 손경제 RSS 수집
│   ├── fetch_indicators.py # 환율/코스피/국고채/S&P500/다우/WTI/금 수집
│   ├── summarize.py        # Claude API + web_search 도구로 뉴스 요약
│   ├── render_report.py    # Jinja2 HTML 렌더링
│   ├── run.py              # 오케스트레이터 (전 단계 + git push)
│   └── check_api_key.py    # ANTHROPIC_API_KEY 검증
├── templates/
│   └── report.html.j2      # 보고서 템플릿 (래빗해빛 디자인)
├── docs/                   # GitHub Pages 루트 (/docs)
│   ├── index.html          # 최신 보고서
│   ├── latest.html         # 최신 보고서 (동일 파일)
│   └── archive/{date}.html # 일자별 아카이브
├── out/                    # 중간 산출물 (git ignore)
├── .env                    # ANTHROPIC_API_KEY 등 (git ignore)
└── requirements.txt
```

## 셋업 (1회)

```bash
# 1. venv + 패키지
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. API 키
cp .env.example .env
# .env 열어서 ANTHROPIC_API_KEY 입력
python pipeline/check_api_key.py   # ✅ 응답: pong 확인
```

## 사용

### 매일 실행 (수동)

```bash
source .venv/bin/activate
python pipeline/run.py --push       # 전체 파이프라인 + git push
```

옵션:
- `--no-search` — Claude API 비용 절감 (web_search 비활성화)
- `--no-save` — 중간 JSON(`out/`) 저장 안 함
- `--dry-run-push` — git 변경사항만 출력 (실제 푸시 X)

### 단위 호출 (디버깅)

```bash
python pipeline/fetch_rss.py            # RSS 단독
python pipeline/fetch_indicators.py     # 지표 단독
python pipeline/render_report.py --mock # mock 데이터로 렌더 미리보기

# 캐시된 데이터로 요약만
python pipeline/summarize.py \
  --episode out/episode.json \
  --indicators out/indicators.json \
  --out out/summary.json
```

## 데이터 소스

| 지표 | 소스 |
|------|------|
| 원/달러 환율, 코스피, S&P500, 다우, WTI, 금(GC=F) | Yahoo Finance |
| 국고채 10년물 | tradingeconomics.com (스크래핑) |
| 한국·미국 기준금리 | 고정값 (`pipeline/fetch_indicators.py` 상단의 `POLICY_RATES`) |
| RSS | MBC 손경제 podcast feed |

## 비용 (대략)

| 항목 | 1회 | 월 (30일) |
|------|-----|-----------|
| Claude API (sonnet-4-6 + web_search) | ~$0.40 | ~$12 |
| Yahoo / tradingeconomics / RSS | 무료 | 무료 |

`--no-search`로 web_search를 끄면 회당 ~$0.05 수준. `.env`의 `ANTHROPIC_MODEL`을 `claude-opus-4-7`로 바꾸면 회당 약 5배.

## 자동화 (선택)

매일 한국 시간 9시(손경제 방송 30분 후)에 실행하려면 GitHub Actions 워크플로 추가 (예: `.github/workflows/daily.yml`). 로컬 cron으로도 가능:

```
0 9 * * 1-5 cd /path/to/kyungje-daily && .venv/bin/python pipeline/run.py --push
```

## GitHub Pages (닫혀 있음)

공개 Pages는 2026-08-19에 닫았다. `https://rabbit-habbit.github.io/kyungje-daily/`는
지금 404다. 구독자에게 가는 링크는 워커의 **서명 URL**이다
(`pipeline/signed_link.py` → `economy-proxy.rabbit-habbit.workers.dev/brief/k/<날짜>`).
워커는 Pages가 아니라 `raw.githubusercontent.com`에서 `docs/archive/`를 직접 읽는다.

`Deploy Pages` 워크플로는 2026-12-01에 껐다. 저장소에 Pages가 꺼져 있어서
설정 단계에서 바로 실패했고, 조회한 40회가 전부 실패였다. 그 40회 동안 브리핑은
하루도 안 빠졌다. 매일 뜨는 빨간 X가 진짜 실패를 가리는 쪽이 더 비쌌다.
되살리려면 `gh workflow enable pages.yml`.

## 카톡 토큰 재발급 (약 2개월마다)

카카오는 refresh_token 수명이 1개월 미만 남으면 갱신 응답에 새 토큰을 끼워주고
**기존 토큰을 버린다.** Actions 컨테이너는 실행이 끝나면 사라지므로 새 토큰이
`.kakao_tokens.json`에만 남고, GitHub Secret에는 이미 죽은 토큰이 남는다.
그 다음 실행부터 `KOE322`가 난다 (2026-10-20 사고, 이틀 묵음).

`SECRETS_PAT`을 등록하면 `_persist_refresh_token()`이 Secret을 자동으로
덮어쓴다. 등록하지 않기로 했으므로(2026-11-06) 아래를 손으로 한다.
교체되는 날 Actions가 job을 실패시켜 메일이 오니, 그때 하면 된다.

```bash
# 1. 동의 URL 출력 → 브라우저로 열고 로그인·동의
.venv/bin/python pipeline/notify_kakao.py authorize-url

# 2. 리다이렉트된 주소의 ?code= 값을 그대로 넘긴다
.venv/bin/python pipeline/notify_kakao.py exchange-code <code>

# 3. 발급된 refresh_token을 Secret에 심는다 (stdin으로. --body는 프로세스 인자에 남는다)
python3 -c "import json;print(json.load(open('.kakao_tokens.json'))['refresh_token'],end='')" \
  | gh secret set KAKAO_REFRESH_TOKEN --repo rabbit-habbit/kyungje-daily

# 4. 확인
.venv/bin/python pipeline/notify_kakao.py send
```

2번에서 `KOE320`이 나면 code를 이미 썼거나 만료된 것이다. 1번부터 다시 한다.

## 알려진 이슈

- MBC 손경제 RSS는 가끔 description 텍스트가 중간에 잘려 반복됨. `pipeline/fetch_rss.py`의 `_dedup_description()`이 후처리.
- tradingeconomics는 자주 페이지 구조를 바꿈. 실패 시 백업 소스 추가 필요.
- yfinance는 비공식 API. 장 중 vs 마감 데이터 차이가 있을 수 있음.

## 팔로업 (state/followups.json)

브리핑에서 독자에게 "이 날 보자"고 예고한 날짜를 적어두고, 그날 아침 프롬프트에
자동으로 다시 꺼낸다. 2026-11-30 한 편에만 12/1·12/2·12/9 세 개가 걸렸다.

흐름:

1. 모델이 카드를 쓰면서 `followups`에 `{date, note}`를 적는다 (하루 3개까지)
2. `pipeline/followups.py`가 검사해서 받는다 — 미래 날짜만, 60일 이내만
3. 그 날짜 아침 `[오늘 챙길 팔로업]` 블록으로 프롬프트 맨 뒤에 붙는다
4. 꺼낸 항목은 그날 닫는다. 본문에 안 실렸으면 Actions 경고로 알린다
5. 기한이 2주 넘게 지나면 치운다

손으로 넣고 싶을 때:

```bash
.venv/bin/python -c "
import sys; sys.path.insert(0,'.')
from pipeline import followups as fu
fu.save(fu.merge(fu.load(), fu.accept([
  {'date':'2026-12-15','note':'무엇을 확인할지 한 줄'},
], today='2026-11-30')))
"
```

★ `state/`는 매일 실행에서 `docs/`와 함께 커밋된다. 빠지면 다음 날 컨테이너에서
사라져 약속이 매일 리셋된다 (`_COMMIT_PATHS`).

## 지정 소재 (state/picks.json)

"이건 다뤄줘"를 적어두면 그날 아침 프롬프트에 꺼내 준다. 2026-12-03 09:53,
발행 7분 전에 "오늘같은 날은 워런버핏 하나 다루면 좋겠는데"를 들었는데 꽂을
자리가 없어서 그날은 못 넣었다.

팔로업과 모양은 같고 성격이 반대다. 팔로업은 모델이 적고 모델이 꺼낸다 - 그래서
모델 말을 의심해서 걸러낸다. 지정 소재는 **사람이 적고 모델이 받는다** - 그래서
적힌 대로 내보내고, 안 실렸으면 사람에게 알린다.

```bash
.venv/bin/python -m pipeline.picks add "워런버핏이 지킨 원칙" 2026-12-04
.venv/bin/python -m pipeline.picks add "연준 점도표" 2026-12-09 --slot news
.venv/bin/python -m pipeline.picks list
```

- **하루 한 개.** 같은 날에 또 적으면 뒤에 적은 것이 이긴다. 두 개면 다섯 칸
  중 둘이 지정석이 되고 체감도 순 배열(STEP 3)이 무너진다.
- **자리는 기본이 `auto`** - 모델이 뉴스 카드·기초 다지기·한줄 인사이트 중에서
  고른다. 인물·원칙·개념처럼 날짜가 없는 소재를 뉴스 카드로 만들면 "오늘"이
  없는 카드가 되고 독자가 바로 알아본다. 못 박고 싶으면 `--slot`을 준다.
- **다섯 칸은 그대로다.** 뉴스 카드로 들어가면 체감도 꼴찌 한 장을 버린다.
- **기초 다지기로 갈 때는 STEP 6의 "오늘 본문에 나온 용어만" 제약이 빠진다.**
  대신 첫 문장에서 오늘 뉴스 하나를 짚고 거기서 넘어간다.
- 그날 꺼낸 것은 닫는다. 7일 안에 못 쓰면 치운다 (그때 못 꺼냈으면 늦었다).
- 지정한 낱말이 지면에 한 번도 안 나오면 Actions 경고(`_lint_pick_missed`).
  띄어쓰기는 세지 않는다 - "워런버핏"으로 적어도 지면의 "워런 버핏"은 실린 것이다.

## 교열 (린트가 걸린 자리만 한 번 더 고쳐 받기)

린트는 다 쓰고 난 뒤에 돈다. 경고를 사람이 본들 이미 발행된 뒤라 할 수 있는 게
없다. 그래서 경고를 사람이 아니라 **모델에게** 돌려준다.

1. 평소처럼 생성 (웹 검색 포함)
2. 글 린트를 돌린다 (종결 쏠림 / 맺음 틱 / 권유 투 / 그룹톡 마무리)
3. 걸리면 **그 자리만** 들려서 한 번 더 호출 — 걸린 카드의 본문·why, 인사이트,
   그룹톡, 기초다지기만. 지표·출처·상품 블록은 안 보낸다
4. 받은 것을 검사한다. **숫자가 하나라도 달라지면 통째로 버리고 원본으로 간다.**
   카드 개수·문단 수가 달라져도, 응답이 잘려도, 호출이 터져도 원본으로 간다
5. 다시 린트해서 남은 것만 경고로 남기고 **발행한다**

재시도는 **한 번까지**다. 두 번 세 번 돌리면 모델이 사실을 건드리기 시작한다.
발행은 어떤 경우에도 막지 않는다. 어색한 문장 하나보다 브리핑이 안 나가는 쪽이
훨씬 비싸다.

2026-11-30 실측: 지적 11건 → 4건, 94초. 카드 다섯 장이 전부 걸린 최악의 경우다.
두세 장만 걸리는 날은 그만큼 짧아진다.

끄려면 `--no-revise` (API 호출 1회 절약).

### 교열으로 못 고치는 두 가지 (경고만 띄운다)

둘 다 "글을 고쳐서" 해결되지 않는다. 모델에게 돌려주면 없는 뉴스를 지어내므로
교열 묶음(`_writing_lints_for`)에 넣지 않고 Actions 경고로만 남긴다.

| 점검 | 보는 것 | 고치는 길 |
|------|---------|-----------|
| 팔로업 누락 (`_lint_followup_missed`) | 그날 꺼낸 예고가 본문에 없다 | 다음 날 다루거나 예고를 닫는다 |
| 카드 겹침 (`_lint_card_overlap`) | 두 장이 같은 사건이다 | 체감도 낮은 쪽을 버리고 새 뉴스로 채운다 |
| 지정 소재 누락 (`_lint_pick_missed`) | 적어둔 소재가 지면에 통째로 없다 | 다음 날로 다시 적거나 그날은 넘긴다 |

겹침은 **A 카드의 한 문장 안에 B 카드 제목의 낱말이 3개 이상** 들어가면 걸린다.
한 문장으로 좁힌 이유는 카드 전체로 넓혔을 때 "미국"·"추가"처럼 그날 지면에
흩어진 말까지 세어 코스피↔FOMC(분야만 같고 다른 사건)도 걸렸기 때문이다.
제목 셋 이상에 나오는 낱말은 그날의 배경 어휘라 빼고 센다. 안 걸리게 하는 쪽은
프롬프트 STEP 2-2가 맡는다 - 고르는 단계에서 걸러야 칸을 안 잃는다.

2026-12-01 실측: 1번 "코스피 나흘째 상승"의 본문이 반등 배경으로 "역대 최대
반도체 수출 발표"를 들었고, 그게 2번 카드의 제목이었다.

### 발행 뒤에 남은 지적만 고치기 (`--revise-only`)

```bash
python -m pipeline.run --revise-only --dry-run-push   # 뭐가 바뀌는지만 본다
python -m pipeline.run --revise-only --push           # 덮어쓰고 푸시
```

`out/report_data.json`을 읽어 **린트 → 교열 → 렌더 → 푸시**만 한다. 원고를 다시
뽑지 않는다. 카카오톡도 보내지 않고 팔로업 창고도 건드리지 않는다. 이미 나간
메시지의 서명 링크가 가리키는 파일만 바뀌므로, 링크를 누르면 고친 게 나온다.

쓸 자리는 하나다. 발행이 끝난 뒤 점검에 남은 한두 자리를 고치고 싶을 때.
전체 재생성(`--force`)은 뉴스 선택부터 달라져서 비교가 안 되고(2026-12-01에
실제로 다섯 장이 전부 바뀌었다) 비용도 여덟 배다.

전제: `out/report_data.json`은 중간 산출물이라 **같은 머신에서 방금 돌린 날에만**
있다. Actions에서 발행한 날 로컬에서 쓰려면 먼저 한 번 돌려야 한다.

2026-12-01 실측: 지적 1건 → 0건. 바뀐 건 한 어절("신호입니다" → "신호예요").
