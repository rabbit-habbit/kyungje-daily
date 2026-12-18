"""10:15 점검 도구가 사고를 가리는 자리들.

두 번 틀렸고 방향이 반대였다.
- 2026-12-14: 그룹톡이 죽고 아티클이 아예 안 돌았는데 "정상"이라고 했다.
- 2026-12-18: 대표님 카톡 단계 하나가 접속 타임아웃으로 죽었을 뿐인데
  "구독자에게 안 닿았을 수 있다"고 외쳤고, 실패한 실행이라는 이유로
  **서명 링크 검사를 통째로 건너뛰었다.**

둘 다 사람이 로그를 읽고서야 알았다. 그래서 여기에 박아둔다.
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import check_today as C  # noqa: E402


# ── 카톡이 왜 죽었나 ──────────────────────────────────────────────
#
# 워크플로는 실패할 때마다 이 안내를 찍는다. 실제 오류가 아니다.
_안내 = (
    "카카오톡 '나에게 보내기' 알림이 실패했습니다.\n"
    "브리핑 생성·그룹톡·아티클은 정상 발송됐습니다.\n"
    "KOE322(expired_or_invalid_refresh_token)이면 "
    "KAKAO_REFRESH_TOKEN 재발급이 필요합니다.\n"
)


def test_안내_문구의_KOE322에_속지_않는다():
    """2026-12-18에 이걸로 멀쩡한 토큰을 만료됐다고 했다."""
    lg = _안내 + (
        "⚠️  카카오톡 알림 실패 (보고서 자체는 정상): "
        "HTTPSConnectionPool(host='kauth.kakao.com', port=443): "
        "Connection to kauth.kakao.com timed out. (connect timeout=15)\n")
    why = C.kakao_why(lg)
    assert "타임아웃" in why
    assert "재발급" not in why


def test_진짜_토큰_만료는_재발급이라_말한다():
    lg = _안내 + ("⚠️  카카오톡 알림 실패 (보고서 자체는 정상): "
                 "KOE322 expired_or_invalid_refresh_token\n")
    assert "재발급" in C.kakao_why(lg)


def test_모르는_사유는_그_줄을_그대로_보여준다():
    lg = _안내 + "⚠️  카카오톡 알림 실패 (보고서 자체는 정상): 500 서버 오류\n"
    assert "500" in C.kakao_why(lg)


def test_실패_줄이_없으면_빈_문자열():
    assert C.kakao_why("아무 일도 없었다") == ""


# ── 카톡 단계만 죽었는가 ──────────────────────────────────────────
def test_카톡_단계만_죽으면_발행은_정상(monkeypatch):
    monkeypatch.setattr(C, "failed_steps", lambda rid: ["카톡 알림 실패 시 job 실패 처리"])
    assert C.kakao_only(1) is True


def test_파이프라인이_죽으면_사고다(monkeypatch):
    """브리핑 생성이 죽은 것은 구독자에게 닿지 않는다는 뜻이다."""
    monkeypatch.setattr(C, "failed_steps", lambda rid: ["Run pipeline"])
    assert C.kakao_only(1) is False


def test_카톡과_다른_단계가_같이_죽으면_사고다(monkeypatch):
    monkeypatch.setattr(C, "failed_steps", lambda rid: ["카톡 알림", "Run pipeline"])
    assert C.kakao_only(1) is False


def test_단계를_못_읽으면_봐주지_않는다(monkeypatch):
    """판단 보류는 통과가 아니다. 못 읽었으면 사고로 보고 사람이 본다."""
    monkeypatch.setattr(C, "failed_steps", lambda rid: [])
    assert C.kakao_only(1) is False
