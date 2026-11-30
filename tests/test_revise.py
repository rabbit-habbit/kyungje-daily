"""교열 (린트가 걸린 자리만 한 번 더 고쳐 받기).

린트는 다 쓰고 난 뒤에 돈다. 경고를 사람이 본들 이미 발행된 뒤라 할 수 있는
게 없다 (2026-11-30 대표님: "이미 발행되고 경고문구가 나한테 떠봤자").
그래서 경고를 사람이 아니라 모델에게 돌려준다.

여기서 지키는 것은 **교열이 사실을 만지지 못하게 하는 것**이다. 어색한 문장
하나보다 숫자가 틀린 브리핑이 훨씬 비싸다. 그래서 의심스러우면 원본으로 간다.
"""
import json
import types

import pytest

from pipeline import summarize as sm

BASE = {
    "news_cards": [
        {"body": ["코스피가 5,221.17로 올랐어요.", "외국인이 2조 9,000억 원을 샀어요."],
         "why_for_workers": "계좌를 보셨다면 같이 지켜보자구요!"},
        {"body": ["주담대가 4.98%예요."], "why_for_workers": "변동금리라면 고비예요!"},
    ],
    "insight": "오늘은 돈의 방향이 바뀐 날이에요.",
    "group_note": "오늘 숫자를 같이 짚어봤습니다!",
    "explainer": {"title": "증안펀드란?", "body": "금융권이 모아 사주는 돈이에요."},
}


def _fake_response(payload: dict, stop="end_turn"):
    block = types.SimpleNamespace(type="text", text=json.dumps(payload, ensure_ascii=False))
    return types.SimpleNamespace(content=[block], stop_reason=stop)


@pytest.fixture
def patched(monkeypatch):
    """Anthropic 호출을 가로채서 원하는 응답을 돌려준다."""
    def install(payload, stop="end_turn", boom=None):
        class _Msgs:
            def create(self, **kw):
                if boom:
                    raise boom
                return _fake_response(payload, stop)

        class _Client:
            messages = _Msgs()

        monkeypatch.setattr(sm, "Anthropic", lambda *a, **k: _Client())
    return install


def _rd():
    return json.loads(json.dumps(BASE))


# ── 어느 카드를 보낼지 고르기 ──────────────────────────────

def test_지적이_가리킨_카드만_보낸다():
    assert sm._flagged_cards(["뉴스2.body - x", "뉴스5.why - y"], 5) == [1, 4]


def test_카드를_특정_못하는_지적이_섞이면_전부_보낸다():
    # "같이로 닫은 카드가 4개"는 어느 카드인지 말해주지 않는다.
    assert sm._flagged_cards(['"같이"로 닫은 카드가 4개'], 5) == [0, 1, 2, 3, 4]


def test_기초다지기만_걸리면_카드는_안_보낸다():
    assert sm._flagged_cards(["explainer - 해요체 4문장 연속"], 5) == []


# ── 받은 것을 믿지 않는다 ────────────────────────────────

def test_숫자가_바뀌면_통째로_버린다(patched):
    bad = _rd()
    bad["news_cards"][0]["body"][0] = "코스피가 5,999.99로 올랐어요."
    patched({"news_cards": [{"body": c["body"], "why_for_workers": c["why_for_workers"]}
                            for c in bad["news_cards"]],
             "insight": bad["insight"], "group_note": bad["group_note"],
             "explainer_body": bad["explainer"]["body"]})
    _, why = sm.revise(_rd(), ["뉴스1.body - x", "뉴스2.body - y"])
    assert "숫자가 달라져서" in why


def test_숫자가_같으면_받는다(patched):
    ok = _rd()
    ok["news_cards"][0]["body"][1] = "외국인이 2조 9,000억 원을 사들였습니다."
    patched({"news_cards": [{"body": c["body"], "why_for_workers": c["why_for_workers"]}
                            for c in ok["news_cards"]],
             "insight": ok["insight"], "group_note": ok["group_note"],
             "explainer_body": ok["explainer"]["body"]})
    fixed, why = sm.revise(_rd(), ["뉴스1.body - x", "뉴스2.body - y"])
    assert why == "교열 반영"
    assert "사들였습니다" in fixed["news_cards"][0]["body"][1]


def test_카드_개수가_달라지면_버린다(patched):
    patched({"news_cards": [{"body": ["하나뿐"], "why_for_workers": "x"}],
             "insight": "a", "group_note": "b"})
    _, why = sm.revise(_rd(), ["뉴스1.body - x", "뉴스2.body - y"])
    assert "카드 개수" in why


def test_문단_수가_달라지면_버린다(patched):
    patched({"news_cards": [{"body": ["합쳐버림"], "why_for_workers": "x"},
                            {"body": ["주담대가 4.98%예요."], "why_for_workers": "y"}],
             "insight": "a", "group_note": "b"})
    _, why = sm.revise(_rd(), ["뉴스1.body - x", "뉴스2.body - y"])
    assert "문단 수" in why


def test_응답이_잘리면_버린다(patched):
    patched({"news_cards": [], "insight": "", "group_note": ""}, stop="max_tokens")
    _, why = sm.revise(_rd(), ["뉴스1.body - x"])
    assert "잘려서" in why


def test_호출이_터져도_발행은_계속된다(patched):
    patched({}, boom=RuntimeError("네트워크 끊김"))
    before, why = sm.revise(_rd(), ["뉴스1.body - x"])
    assert "호출 실패" in why
    assert before["news_cards"], "원본을 돌려줘야 한다"


def test_걸린_게_없으면_호출하지_않는다(patched):
    patched({}, boom=AssertionError("호출하면 안 된다"))
    _, why = sm.revise(_rd(), [])
    assert why == "걸린 것 없음"


# ── 되돌려 붙이기 ────────────────────────────────────────

def test_보낸_카드만_덮어쓴다():
    rd = _rd()
    fixed = {
        "news_cards": [{"i": 1, "body": ["고쳐진 2번"], "why_for_workers": "새 why"}],
        "insight": "새 인사이트",
        "group_note": "새 멘트",
        "explainer_body": "새 기초다지기",
    }
    sm.apply_revision(rd, fixed)
    assert rd["news_cards"][0]["body"] == BASE["news_cards"][0]["body"], "안 보낸 카드가 바뀌었다"
    assert rd["news_cards"][1]["body"] == ["고쳐진 2번"]
    assert rd["explainer"]["body"] == "새 기초다지기"


# ── 더 나빠진 항목은 되돌린다 ────────────────────────────

def test_악화된_항목만_되돌린다():
    """교열은 총 건수를 줄이면서 한 항목을 더 나쁘게 만들 수 있다.

    2026-11-30에 실제로 그랬다. 총 7건을 6건으로 줄이면서 그룹톡 멘트의
    "짚어봤습니다!"를 "짚어봤습니다."로 바꿨다. 총합만 보면 통과한다.
    """
    rd = _rd()
    snapshot = sm._writing_surface(rd)

    rd["group_note"] = "같이 짚어봤습니다."          # 악화
    rd["news_cards"][1]["body"] = ["주담대가 4.98%입니다."]  # 개선

    sm.revert_targets(rd, snapshot, ["group_note"])
    assert rd["group_note"] == BASE["group_note"], "멘트를 안 되돌렸다"
    assert rd["news_cards"][1]["body"] == ["주담대가 4.98%입니다."], "멀쩡한 카드까지 되돌렸다"


def test_카드와_기초다지기도_되돌린다():
    rd = _rd()
    snapshot = sm._writing_surface(rd)
    rd["news_cards"][0]["why_for_workers"] = "망친 문장"
    rd["explainer"]["body"] = "망친 설명"
    sm.revert_targets(rd, snapshot, ["card0", "explainer"])
    assert rd["news_cards"][0]["why_for_workers"] == BASE["news_cards"][0]["why_for_workers"]
    assert rd["explainer"]["body"] == BASE["explainer"]["body"]


def test_meta가_교열_뒤_멘트를_쓴다():
    """그룹톡으로 실제 나가는 건 meta.json이다. 여기가 summary를 읽고 있었다."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "pipeline" / "run.py"
    text = src.read_text(encoding="utf-8")
    assert 'group_note = (report_data.get("group_note") or "").strip()' in text
    assert 'group_note = (summary.get("group_note") or "").strip()' not in text
