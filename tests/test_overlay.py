"""화면을 덮은 공지 팝업 치우기.

2026-12-14 10:07, publ이 "새 publ 콘솔이 열렸어요" 팝업을 띄웠다. 그 레이어가
채팅 입력창 위를 덮어 클릭이 30초 막히다 죽었고, 그룹톡이 통째로 안 나갔다.
아티클 게시는 그룹톡 성공을 받아 돌게 돼 있어서 같이 멈췄다. 유료 구독자가
그날 치를 못 받았다.

닫기 버튼은 허용 목록으로만 누른다. 그 팝업에는 "새 콘솔로 가기"가 같이
있었는데, 그걸 누르면 다른 화면으로 가버린다. 모르는 버튼은 안 누른다.
"""
import pipeline.notify_publ as np


class FakeBtn:
    def __init__(self, label, present, clicks):
        self.label, self.present, self.clicks = label, present, clicks

    @property
    def first(self): return self
    def count(self): return 1 if self.present else 0
    def is_visible(self): return self.present
    def click(self, **kw): self.clicks.append(self.label)


class FakeBox:
    def __init__(self, labels, clicks, text="새 publ 콘솔이 열렸어요"):
        self.labels, self.clicks, self.text = labels, clicks, text
        self.gone = False

    @property
    def first(self): return self
    def count(self): return 0 if self.gone else 1
    def is_visible(self): return not self.gone
    def inner_text(self): return self.text

    def locator(self, sel):
        for lb in self.labels:
            if f'"{lb}"' in sel:
                def _click(**kw):
                    self.clicks.append(lb)
                    self.gone = True     # 눌렀으니 팝업이 사라진다
                b = FakeBtn(lb, True, self.clicks)
                b.click = _click
                return b
        return FakeBtn("(없음)", False, self.clicks)


class FakePage:
    def __init__(self, box): self.box = box
    def locator(self, sel): return self.box
    def wait_for_timeout(self, ms): pass


def test_아는_닫기_버튼을_누른다():
    clicks = []
    page = FakePage(FakeBox(["지금 콘솔 계속 쓰기", "새 콘솔로 가기"], clicks))
    np._dismiss_overlays(page)
    assert clicks == ["지금 콘솔 계속 쓰기"]


def test_모르는_버튼은_안_누른다():
    """12/14 팝업의 '새 콘솔로 가기'가 이 자리다. 누르면 화면이 바뀐다."""
    clicks = []
    page = FakePage(FakeBox(["새 콘솔로 가기", "자세히 보기"], clicks))
    np._dismiss_overlays(page)
    assert clicks == []


def test_팝업이_없으면_아무것도_안_한다():
    clicks = []
    box = FakeBox(["닫기"], clicks)
    box.gone = True
    np._dismiss_overlays(FakePage(box))
    assert clicks == []


def test_터져도_발행을_막지_않는다():
    """거드는 장치다. 여기서 난 예외로 그날 치를 못 보내면 안 된다."""
    class Boom:
        def locator(self, sel): raise RuntimeError("publ이 또 바뀌었다")
    np._dismiss_overlays(Boom())   # 예외가 밖으로 나오면 실패


def test_입력창_클릭이_막히면_강제로_누른다():
    """팝업을 못 치운 날의 마지막 수단. 12/14에는 이게 없어서 죽었다."""
    import inspect
    src = inspect.getsource(np._send_message)
    assert "_dismiss_overlays(page)" in src
    assert "force=True" in src


def test_아티클_쪽도_같이_치운다():
    """그룹톡만 고치면 아티클이 같은 팝업에 걸린다. 같은 콘솔이다."""
    import inspect
    from pipeline import notify_publ_article as na
    assert "_dismiss_overlays" in inspect.getsource(na)
