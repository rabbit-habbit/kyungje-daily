"""개념 정리 표가 모바일에서 눌리지 않는지 지킨다.

2026-11-30 대표님 제보. 모델이 표에 inline style을 붙이는 날과 안 붙이는 날이
섞여서, 안 붙인 날은 브라우저 기본값으로 떨어져 "국가채무"가 "국가채 / 무"로
쪼개지고 열이 한 글자 폭까지 눌렸다.

고친 방향은 "모델에게 스타일을 붙이라고 시킨다"가 아니라 "붙여 와도 벗기고
템플릿 한 곳에서 정한다"이다. 모델 출력은 날마다 달라지지만 템플릿은 안 변한다.
"""
from pathlib import Path

from pipeline.render_report import mock_data, render, strip_table_styles

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "report.html.j2"


def test_모델이_붙인_표_스타일을_벗긴다():
    src = (
        '<table style="border-collapse:collapse;width:100%">'
        '<tr style="background:#f4f4f4"><th style="border:1px solid #ccc">구분</th></tr>'
        '<tr><td style="padding:6px">값</td></tr></table>'
    )
    out = strip_table_styles(src)
    assert "style=" not in out
    assert "<table>" in out and "<th>" in out and "<td>" in out


def test_표_바깥의_스타일은_건드리지_않는다():
    src = '<div style="color:red"><table style="x"><td style="y">값</td></table></div>'
    out = strip_table_styles(src)
    assert '<div style="color:red">' in out
    assert "<table>" in out


def test_렌더_결과에_표_스타일이_남지_않는다():
    html = render(mock_data(), mode="share")
    assert "<table>" in html, "mock 데이터의 표가 사라졌다"
    for tag in ("<table", "<th", "<td"):
        for chunk in html.split(tag)[1:]:
            assert "style=" not in chunk.split(">")[0], f"{tag}에 style이 남았다"


def test_템플릿이_낱말_쪼개짐을_막는다():
    css = TEMPLATE.read_text(encoding="utf-8")
    # keep-all이 빠지면 한글 낱말이 글자 단위로 쪼개져 열이 눌린다.
    assert "word-break: keep-all" in css
    # 퍼블 아티클은 <head>를 버리므로 @media 안에 두면 안 된다.
    # (주석에도 "@media"라는 말이 나오므로 실제 쿼리 시작을 찾는다.)
    head, _, _tail = css.partition("@media (max-width")
    assert "word-break: keep-all" in head, "표 규칙이 @media 안으로 들어갔다"
