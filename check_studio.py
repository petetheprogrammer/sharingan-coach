"""Run on the installed PC with python -B check_studio.py. Never sends touches."""
from studio import *
import io
import json
import os
import tempfile
import time
from unittest.mock import patch
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint

directory = Path(os.environ["TESTDIR"]) if os.environ.get("TESTDIR") else None
failures = []


def fail(*args):
    traceback.print_exception(*args)
    failures.append(args[1])


def wait(fn, seconds=5):
    deadline = time.monotonic()+seconds
    while not fn() and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.015)
    assert fn(), "timed out"


def grab(name):
    for _ in range(4):
        app.processEvents()
    shot = window.grab()
    if directory:
        assert shot.save(str(directory / (name+".png")))


def check_lock(window):
    """Run the actual button and worker with synthetic video and a fake phone."""
    live = window.live
    off = dict(video={"live": True}, bluetooth={"ready": True},
               input_enabled=False, agents_paused=True, agent_active=False)
    on = {**off, "input_enabled": True}

    def frames(stop):
        pic = io.BytesIO()
        e.Image.new("RGB", (160, 340), "black").save(pic, "JPEG")
        yield pic.getvalue(), ""
        stop.wait()

    def click():
        QTest.mouseClick(live.unlock, Qt.LeftButton)

    with patch.object(e, "phone_frames", frames), patch.object(e, "phone_config", return_value=(1, "fake")), \
            patch.object(e, "request_json") as api, patch.object(e, "PhoneTouch") as touch:
        live.start()
        session = live.session
        session.update_phone_status(off)
        wait(lambda: live.unlock.isEnabled())
        api.side_effect = [off, on]
        click()
        wait(lambda: live.await_status_until)
        assert not live.unlock.isChecked() and not live.unlock.isEnabled()
        assert api.call_count == 2 and api.call_args.kwargs["body"] == {"operation":"enable"}
        session.update_phone_status(on)
        wait(lambda: live.unlock.isChecked())
        assert live.unlock.text().strip() == "Touch on"
        click()
        assert not live.unlock.isChecked()
        click()
        assert live.unlock.isChecked() and api.call_count == 2
        session.update_phone_status(off)
        wait(lambda: not live.unlock.isChecked())
        api.side_effect = [e.LocalServiceError("Mock input unavailable")]
        click()
        wait(lambda: live.unlock.isEnabled())
        assert not live.unlock.isChecked() and "Mock input unavailable" in live.feedback.text()
        api.side_effect = [off, on]
        click()
        wait(lambda: live.await_status_until)
        window.go(1)
        session.update_phone_status(on)
        window.go(0)
        assert not live.unlock.isChecked()
        session.update_phone_status({**off, "video":{"live": True, "device_locked":True}})
        click()
        assert not live.unlock.isChecked() and "Unlock" in live.feedback.text()
        assert not touch.called and api.call_count == 5
        live.stop()
        assert not live.unlock.isEnabled()
        print("Lock passed: enable, status confirmation, off, connection loss, error, cancellation, locked phone.")


def check_preview(window):
    """Exercise the zoom and tap transform offscreen, with no phone connected."""
    live, preview = window.live, window.live.preview
    window.resize(1920, 1009)
    image = io.BytesIO()
    e.Image.new("RGB", (960, 2080), "green").save(image, "JPEG")
    data = image.getvalue()
    preview.present(data, table=True)
    grab("table_zoom")
    assert preview.height() == window.height()
    assert 510 <= preview.width() <= 514 and preview.zoom == 110
    assert live.bigger.isEnabled() and live.fit.isEnabled()
    assert preview.bounds.top() < 0 and preview.bounds.bottom() > preview.height()
    with patch.object(live, "press") as press:
        def check_point(x, y):
            r = preview.bounds
            point = QPoint(round(r.left()+r.width()*x), round(r.top()+r.height()*y))
            assert preview.rect().contains(point)
            QTest.mouseClick(preview, Qt.LeftButton, pos=point)
            actual = press.call_args.args[0]
            assert abs(x-actual[0]) < .002 and abs(y-actual[1]) < .002
            press.reset_mock()
        check_point(.11, .78)
        check_point(.86, .92)
        live.bigger.click()
        grab("zoom_in")
        assert preview.zoom == 120
        preview.set_zoom(200)
        grab("double")
        assert 930 <= preview.width() <= 932 and not live.bigger.isEnabled()
        check_point(.75, .44)
        QTest.mousePress(preview, Qt.RightButton, pos=QPoint(280, 700))
        QTest.mouseMove(preview, QPoint(280, 100))
        QTest.mouseRelease(preview, Qt.RightButton, pos=QPoint(280, 100))
        grab("panned")
        assert preview.fy == 1 and not press.called
        check_point(.10, .91)
        preview.present(data, table=False)
        grab("phone")
        assert preview.zoom == 100
        preview.present(data, table=True)
        grab("remember_zoom")
        assert preview.zoom == 200
        live.fit.click()
        grab("fit")
        assert preview.zoom == 100 and preview.bounds.top() == 0
        check_point(.11, .01)
        check_point(.76, .99)
    live.full.click()
    app.processEvents()
    assert window.isFullScreen()
    live.full.click()
    app.processEvents()
    assert not window.isFullScreen()
    window.go(1)
    assert not preview.isVisible()
    window.go(0)
    assert preview.isVisible()
    preview.reset()
    print("Preview passed: full height, zoom, pan, touch mapping, fit, saved zoom, full screen.")


def seed_history():
    hand = json.loads((e.ROOT / "example-hand.json").read_text(encoding="utf8"))
    entry = {"request": hand, "result": e.live_decision(hand)}
    assert entry["result"]["street"] == "preflop"
    def sample(t):
        return {"table": "Test", "started_at": t, "decisions": [entry], "padding": "x" * 12000}
    e.activity_archive.save_hands([sample(i) for i in range(211)])
    assert len(e.activity_archive.list_hands()) == 211
    return sample


def check_history(window, sample):
    live, archive = window.live, window.archive
    assert window.pages.count() == 2 and not hasattr(window, "lab")
    assert [b.text().strip() for b in window.buttons.buttons()] == ["Live table", "History"]
    assert len(archive.items) == len(e.activity_archive.list_hands()) == 10
    assert [r["id"] for r in archive.items] == list(range(211, 201, -1))
    window.search()
    assert window.page() == 1
    archive.open_id(202)
    grab("history")
    archive.star.click()
    assert archive.current["star"]
    archive.change("note", "temporary_test_note")
    archive.query.setText("temporary_test_note")
    assert archive.list.count() == 1
    archive.query.clear()
    archive.favorites.setChecked(True)
    assert archive.list.count() == 1
    # Same timestamp as the last hand. Newer id wins.
    live.pending.append(sample(210))
    live.save(force=True)
    assert not live.pending
    assert not archive.list.count() and archive.current is None and archive.record is None
    assert not any(k in archive.settings.allKeys() for k in ("star/202", "note/202"))
    archive.favorites.setChecked(False)
    assert archive.items[0]["id"] == 212 and archive.items[-1]["id"] == 203
    assert len(archive.items) == archive.list.count() == live.hands.count() == 10
    # Independent saves exercise the database trigger, including out-of-order rows.
    e.activity_archive.save_hands([sample(1), sample(215), sample(214), sample(213)])
    e.prepare_history()
    archive.refresh()
    raw = e.activity_archive.list_hands()
    assert len(raw) == len(archive.items) == 10
    assert [it[2] for it in raw] == [215,214,213,210,210,209,208,207,206,205]
    assert [it[0] for it in raw] == [item["id"] for item in archive.items]
    window.go(0)
    live.open_hand(live.hands.item(2))
    assert window.page() == 1 and archive.current["id"] == raw[2][0]
    e.activity_archive.save_hands([{"table": "Test", "started_at": 220, "decisions": []}])
    archive.refresh()
    latest = archive.items[0]["id"]
    assert archive.list.count() == 10 and archive.list.item(0).data(Qt.UserRole)["decisions"]
    archive.open_id(latest)
    assert archive.current["id"] == latest and not archive.current["decisions"]
    archive.order.setCurrentIndex(1)
    assert archive.list.item(0).data(Qt.UserRole)["id"] == latest
    archive.order.setCurrentIndex(0)
    assert archive.list.item(9).data(Qt.UserRole)["id"] == latest
    assert archive.current["id"] == latest
    grab("decisions_first")
    print("History passed: initial trim, new saves, shared writer, timestamps, expired notes and stars.")


if __name__ == "__main__":
    app = QApplication([])
    app.setStyle("Fusion")
    sys.excepthook = fail
    with tempfile.TemporaryDirectory() as temp, patch.object(
            e.activity_archive, "ARCHIVE_PATH", Path(temp)/"test.sqlite3"):
        sample = seed_history()
        before = e.activity_archive.ARCHIVE_PATH.stat().st_size
        window = Studio(Path(temp)/"check.ini", watch=False)
        assert e.activity_archive.ARCHIVE_PATH.stat().st_size < before // 2
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(1380, 890)
        window.show()
        live, archive = window.live, window.archive
        grab("start")
        check_history(window, sample)
        window.go(0)
        check_lock(window)
        check_preview(window)
        quiz = Practice(window, archive.items)
        quiz.setAttribute(Qt.WA_DontShowOnScreen)
        quiz.show()
        app.processEvents()
        if directory:
            quiz.grab().save(str(directory / "quiz.png"))
        assert not quiz.hero.result
        quiz.answer(quiz.res["action"]["type"])
        assert quiz.hero.result and quiz.matches == 1
        quiz.close()
        window.go(0)
        live.start(True)
        wait(lambda: bool(live.hero.result), 20)
        assert live.preview.demo and not live.unlock.isEnabled()
        grab("practice")
        wait(lambda: live.hero.stage=="Turn" and bool(live.hero.result), 18)
        assert live.hero.board==["7c","8d","2s","Jh"]
        grab("turn")
        window.resize(994, 680)
        grab("practice_sm")
        window.go(1)
        grab("history_sm")
        window.go(0)
        window.switch_theme()
        window.resize(1600, 945)
        grab("light")
        live.stop()
        window.switch_theme()
        window.resize(1920, 1000)
        grab("large")
        window.close()
    assert not failures, failures
    print("Checks passed")
