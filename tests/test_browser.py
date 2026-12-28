"""Tab's navigation bookkeeping, driven by recorded CDP event sequences (no browser)."""

import asyncio
import time

from parachute.browser import SAME_TAB_JS, Tab


class EventBus:
    """Stands in for the CDP connection: keeps the handlers Tab registers so a test can fire events."""

    def __init__(self):
        self.handlers: dict[str, list] = {}

    def on(self, method, fn):
        self.handlers.setdefault(method, []).append(fn)
        return lambda: None

    def fire(self, method, sid="S", **params):
        for fn in self.handlers.get(method, []):
            fn(params, sid)


def tab_on(bus):
    tab = Tab(bus, "T", "S", 1280, 800)
    tab._main_frame = "F"
    return tab


def test_a_new_document_counts_as_loaded_at_dom_content_loaded():
    bus = EventBus()
    tab = tab_on(bus)
    bus.fire("Page.frameStartedNavigating", frameId="F", navigationType="differentDocument")
    assert not tab.loaded.is_set() and tab.nav_count == 1
    bus.fire("Page.domContentEventFired")
    assert tab.loaded.is_set()


def test_a_page_restored_from_the_back_forward_cache_counts_as_loaded():
    # Recorded from Chrome going back to a single-page game: no DOMContentLoaded follows, only a stop.
    bus = EventBus()
    tab = tab_on(bus)
    bus.fire("Page.frameStartedNavigating", frameId="F", navigationType="historyDifferentDocument")
    bus.fire("Page.frameStartedLoading", frameId="F")
    assert not tab.loaded.is_set()
    bus.fire("Page.frameStoppedLoading", frameId="F")
    assert tab.loaded.is_set()


def test_a_subframe_that_stops_loading_does_not_end_the_wait():
    bus = EventBus()
    tab = tab_on(bus)
    bus.fire("Page.frameStartedNavigating", frameId="F", navigationType="differentDocument")
    bus.fire("Page.frameStoppedLoading", frameId="ad-frame")
    assert not tab.loaded.is_set()


def test_a_page_whose_timers_never_fire_still_settles():
    # Recorded on a raw JSON file served as text/plain: Chrome never ran the page's setTimeout, so the quiet-DOM
    # wait never answered and the run ended with an error.
    class Silent(EventBus):
        async def send(self, method, params=None, session=None, timeout=30):
            await asyncio.sleep(timeout)
            raise TimeoutError
    tab = tab_on(Silent())
    t = time.perf_counter()
    asyncio.run(tab.settle(max_ms=300, nav_grace_ms=0))
    assert time.perf_counter() - t < 1.5


def test_a_page_dialog_is_answered_safely_and_shown_in_the_next_read():
    # An alert left open blocks every script call to the page, so the next read timed out and the run ended.
    class Bus(EventBus):
        def __init__(self):
            super().__init__()
            self.sent = []

        async def send(self, method, params=None, session=None, timeout=30):
            self.sent.append((method, params))
            return {}

    async def go():
        bus = Bus()
        tab = tab_on(bus)
        bus.fire("Page.javascriptDialogOpening", type="confirm", message="Delete this list?")
        bus.fire("Page.javascriptDialogOpening", type="alert", message="Saved")
        bus.fire("Page.javascriptDialogOpening", sid="other", type="alert", message="not ours")
        await asyncio.sleep(0)
        return bus.sent, tab.dialogs
    sent, dialogs = asyncio.run(go())
    assert sent == [("Page.handleJavaScriptDialog", {"accept": False}), ("Page.handleJavaScriptDialog", {"accept": True})]
    assert dialogs == ['confirm "Delete this list?" (cancelled)', 'alert "Saved" (closed)']


class RecordingCDP(EventBus):
    """Stands in for the browser connection and keeps every command a tab sends."""

    def __init__(self):
        super().__init__()
        self.sent = []

    async def send(self, method, params=None, session=None, timeout=30):
        self.sent.append((method, params or {}))
        self.by_session = getattr(self, "by_session", [])
        self.by_session.append((session, method))
        return {"Target.createTarget": {"targetId": "T"}, "Target.attachToTarget": {"sessionId": "S"},
                "Page.getFrameTree": {"frameTree": {"frame": {"id": "F"}}},
                "Page.getLayoutMetrics": {"cssContentSize": {"height": 900}},
                "Page.captureScreenshot": {"data": ""}, "Page.getNavigationHistory": {"currentIndex": 0},
                "Runtime.evaluate": {"result": {"value": {"x": 5, "y": 5, "label": "a", "hit": True}}}}.get(method, {})


def test_a_tab_never_takes_the_focus_of_the_screen():
    # Chrome came to the front of a person's screen while runs worked in the background: a run must never ask for
    # focus, open a tab in front, or let a page open a window or the native file picker.
    async def go():
        cdp = RecordingCDP()
        tab = await Tab.open(cdp)
        await tab.mouse_click(5, 5)
        await tab.key("Enter")
        await tab.scroll("down")
        await tab.screenshot(full_page=True)
        await tab.point(0)
        await tab.close()
        return cdp.sent
    sent = asyncio.run(go())
    methods = [m for m, _ in sent]
    assert "Target.activateTarget" not in methods and "Page.bringToFront" not in methods
    assert all(p.get("background") is True and not p.get("newWindow") for m, p in sent if m == "Target.createTarget")
    assert ("Page.setInterceptFileChooserDialog", {"enabled": True}) in sent
    [script] = [p for m, p in sent if m == "Page.addScriptToEvaluateOnNewDocument"]
    assert "window.open" in script["source"] and script["runImmediately"] is True
    assert ("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}) in sent


def test_no_code_asks_chrome_for_focus():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "src" / "parachute"
    for path in [*src.rglob("*.py"), *src.rglob("*.js")]:
        text = path.read_text(encoding="utf-8")
        assert "activateTarget" not in text and "bringToFront" not in text, path
        assert text.count("Target.createTarget") == text.count('"background": True'), path


def test_a_file_chooser_the_page_opens_is_never_shown_and_is_reported():
    bus = RecordingCDP()
    tab = tab_on(bus)
    bus.fire("Page.fileChooserOpened", frameId="F", mode="selectSingle", backendNodeId=7)
    bus.fire("Page.fileChooserOpened", sid="other", frameId="X", mode="selectSingle", backendNodeId=8)
    assert tab.dialogs == ["file chooser (not shown: the native file picker would take the screen)"]


def test_one_confirm_is_accepted_after_an_approved_click_and_any_in_a_run_that_may_act():
    async def go(*kinds, **state):
        bus = RecordingCDP()
        tab = tab_on(bus)
        for k, v in state.items():
            setattr(tab, k, v)
        for kind in kinds:
            bus.fire("Page.javascriptDialogOpening", type=kind, message=f"{kind}?", defaultPrompt="draft")
        await asyncio.sleep(0)
        return [p["accept"] for _, p in bus.sent], tab.dialogs, tab.accept_next
    accepted, dialogs, _ = asyncio.run(go("confirm"))
    assert accepted == [False] and dialogs == ['confirm "confirm?" (cancelled)']
    accepted, dialogs, armed = asyncio.run(go("confirm", "confirm", accept_next=True))   # armed for one dialog
    assert accepted == [True, False] and dialogs[0] == 'confirm "confirm?" (accepted)' and not armed
    accepted, _, _ = asyncio.run(go("confirm", "confirm", accept_dialogs=True))
    assert accepted == [True, True]
    accepted, dialogs, _ = asyncio.run(go("prompt", accept_next=True, accept_dialogs=True))   # a prompt never is
    assert accepted == [False] and dialogs == ['prompt "prompt?" (cancelled)']


def test_a_cross_origin_frame_gets_the_same_guards_and_is_let_run():
    # A frame from another site (a payment or sign-in widget) runs in its own process, out of reach of the tab's own
    # interception: its file input or window.open would still bring Chrome to the front.
    async def go():
        bus = RecordingCDP()
        tab = tab_on(bus)
        bus.fire("Target.attachedToTarget", sessionId="C", targetInfo={"type": "iframe", "targetId": "I"},
                 waitingForDebugger=True)
        bus.fire("Target.attachedToTarget", sessionId="W", targetInfo={"type": "worker", "targetId": "K"},
                 waitingForDebugger=True)
        bus.fire("Target.attachedToTarget", sid="other", sessionId="X", targetInfo={"type": "iframe"})
        await asyncio.sleep(0.01)
        bus.fire("Page.fileChooserOpened", sid="C", frameId="I", mode="selectSingle", backendNodeId=3)
        return bus.by_session, tab.dialogs
    sent, dialogs = asyncio.run(go())
    frame = [m for s, m in sent if s == "C"]
    assert frame == ["Page.enable", "Page.setInterceptFileChooserDialog", "Page.addScriptToEvaluateOnNewDocument",
                     "Target.setAutoAttach", "Runtime.runIfWaitingForDebugger"]
    assert [m for s, m in sent if s == "W"] == ["Runtime.runIfWaitingForDebugger"]
    assert not any(s == "X" for s, _ in sent) and len(dialogs) == 1


def test_an_upload_sets_the_file_input_or_takes_the_file_chooser_a_button_opens():
    class Bus(RecordingCDP):
        def __init__(self, object_id):
            super().__init__()
            self.object_id = object_id

        async def send(self, method, params=None, session=None, timeout=30):
            await super().send(method, params, session, timeout)
            if method == "Runtime.evaluate" and "returnByValue" not in (params or {}):
                return {"result": {"objectId": self.object_id} if self.object_id else {"type": "object"}}
            if method == "Input.dispatchMouseEvent" and params["type"] == "mouseReleased":
                self.fire("Page.fileChooserOpened", frameId="F", mode="selectSingle", backendNodeId=42)
            return {"Runtime.evaluate": {"result": {"value": {"x": 5, "y": 5, "label": "Upload"}}}}.get(method, {})

    async def go(object_id):
        bus = Bus(object_id)
        tab = tab_on(bus)
        await tab.upload(3, "/files/cv.pdf")
        return [(m, p) for m, p in bus.sent if m == "DOM.setFileInputFiles"], tab.dialogs
    assert asyncio.run(go("obj-1")) == ([("DOM.setFileInputFiles", {"files": ["/files/cv.pdf"], "objectId": "obj-1"})], [])
    sent, dialogs = asyncio.run(go(None))
    assert sent == [("DOM.setFileInputFiles", {"files": ["/files/cv.pdf"], "backendNodeId": 42})] and dialogs == []


def test_downloads_are_tracked_from_the_tabs_own_events_and_found_in_the_download_folder(tmp_path, monkeypatch):
    # Chrome's download folder is never changed (other agents share this Chrome): the tab's own events say what was
    # downloaded, and the file is looked up by name, Chrome's "name (1).ext" for a second copy included.
    import os

    from parachute import browser
    monkeypatch.setattr(browser, "DOWNLOADS", tmp_path)

    async def go():
        bus = RecordingCDP()
        tab = tab_on(bus)
        bus.fire("Page.downloadWillBegin", guid="g1", url="https://a.test/r.pdf", suggestedFilename="r.pdf")
        bus.fire("Page.downloadWillBegin", guid="g2", url="https://a.test/x.zip", suggestedFilename="x.zip")
        bus.fire("Page.downloadWillBegin", sid="other", guid="g3", url="https://b.test/y", suggestedFilename="y")
        (tmp_path / "r.pdf").write_text("old")
        os.utime(tmp_path / "r.pdf", (1, 1))                 # an older file of the same name is not this download
        (tmp_path / "r (1).pdf").write_text("new")
        bus.fire("Page.downloadProgress", guid="g1", state="completed")
        bus.fire("Page.downloadProgress", guid="g2", state="canceled")
        return await tab.finish_downloads(wait=0.1), tab.download_news
    downloads, news = asyncio.run(go())
    assert downloads == [
        {"url": "https://a.test/r.pdf", "name": "r.pdf", "state": "completed", "path": str(tmp_path / "r (1).pdf"),
         "folder": str(tmp_path)},
        {"url": "https://a.test/x.zip", "name": "x.zip", "state": "canceled", "path": None, "folder": str(tmp_path)}]
    assert news == ['"r.pdf" started', '"x.zip" started', '"r.pdf" completed', '"x.zip" canceled']


def test_a_run_waits_briefly_for_a_download_still_going():
    async def go():
        bus = RecordingCDP()
        tab = tab_on(bus)
        bus.fire("Page.downloadWillBegin", guid="g", url="https://a.test/big.iso", suggestedFilename="big.iso")
        asyncio.get_running_loop().call_later(0.05, lambda: bus.fire("Page.downloadProgress", guid="g",
                                                                      state="completed"))
        t = time.perf_counter()
        done = await tab.finish_downloads(wait=3)
        return done[0]["state"], time.perf_counter() - t
    state, waited = asyncio.run(go())
    assert state == "completed" and waited < 1


def test_a_page_that_closes_itself_like_a_finished_sign_in_popup_is_reported():
    # A popup loads in the run's own tab, so when a sign-in page that was meant to be a popup finishes and closes its
    # window, the tab stays on that page: the next read must say so, or the run sits on "you may close this window".
    class Bus(RecordingCDP):
        async def send(self, method, params=None, session=None, timeout=30):
            await super().send(method, params, session, timeout)
            return {"result": {"value": {"url": "https://id.test/done", "title": "Signed in", "text": "You may close this "
                                         "window.", "elements": [], "scroll": {}, "asked": ["close", "print"]}}}
    tab = tab_on(Bus())
    lines = asyncio.run(tab.observe()).text.splitlines()
    assert lines[0].startswith("[page asked to close its window, as a sign-in popup does when it is finished") \
        and "back" in lines[0]
    # A print sheet would take the screen, so window.print does nothing in a run and the page read says so.
    assert lines[1].startswith("[page asked to print: no print dialog opens in a run")
    assert "window.close" in SAME_TAB_JS and "window.print" in SAME_TAB_JS


def test_waiting_for_text_starts_again_on_the_new_page_after_a_navigation():
    from parachute.cdp import CDPError

    class Bus(RecordingCDP):
        calls = 0

        async def send(self, method, params=None, session=None, timeout=30):
            await super().send(method, params, session, timeout)
            if method == "Runtime.evaluate" and "includes(want)" in params["expression"]:
                Bus.calls += 1
                assert timeout > 15 or Bus.calls > 1          # the page's own 15 s limit ends the wait, not CDP's
                if Bus.calls == 1:
                    raise CDPError("Execution context was destroyed.")
                return {"result": {"value": True}}
            return {}
    tab = tab_on(Bus())
    assert asyncio.run(tab.wait_text("Order placed", timeout=15)) is True and Bus.calls == 2


def test_key_combos_carry_modifiers_and_real_key_codes_and_hover_only_moves_the_mouse():
    async def go(*keys):
        bus = RecordingCDP()
        tab = tab_on(bus)
        for k in keys:
            await tab.key(k)
        await tab.hover(40, 60)
        return [p for m, p in bus.sent if m.startswith("Input.")]
    sent = asyncio.run(go("Control+A", "Shift+Tab", "Meta+Enter", "Enter", "x"))
    assert sent[0] == {"type": "rawKeyDown", "key": "a", "code": "KeyA", "windowsVirtualKeyCode": 65, "modifiers": 2,
                       "commands": ["selectAll"]}
    assert sent[2] == {"type": "keyDown", "text": "\t", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9,
                       "modifiers": 8}
    assert sent[4]["modifiers"] == 4 and "text" not in sent[4] and sent[4]["code"] == "Enter"     # Meta+Enter types nothing
    assert sent[6] == {"type": "keyDown", "text": "\r", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
                       "modifiers": 0}
    assert sent[8] == {"type": "keyDown", "text": "x", "key": "x", "code": "KeyX", "windowsVirtualKeyCode": 88,
                       "modifiers": 0}
    assert sent[-1] == {"type": "mouseMoved", "x": 40, "y": 60}


def test_a_download_with_no_name_or_an_older_file_of_its_name_gets_no_path(tmp_path, monkeypatch):
    import os

    from parachute import browser
    monkeypatch.setattr(browser, "DOWNLOADS", tmp_path)

    async def go():
        bus = RecordingCDP()
        tab = tab_on(bus)
        bus.fire("Page.downloadWillBegin", guid="g1", url="https://a.test/x", suggestedFilename="")
        bus.fire("Page.downloadWillBegin", guid="g2", url="https://a.test/r.pdf", suggestedFilename="r.pdf")
        (tmp_path / " (1)").write_text("someone else's")
        (tmp_path / "r.pdf").write_text("another agent's, a second earlier")
        os.utime(tmp_path / "r.pdf", (time.time() - 1.5,) * 2)
        bus.fire("Page.downloadProgress", guid="g1", state="completed")
        bus.fire("Page.downloadProgress", guid="g2", state="completed")
        return await tab.finish_downloads(wait=0.1)
    assert [d["path"] for d in asyncio.run(go())] == [None, None]


def test_a_number_written_as_text_names_a_page_link_before_an_element_number():
    # A plan clicked "2" for the second page of an order list and pressed element 2, the cart.
    tab = tab_on(EventBus())
    tab.fresh = True
    calls = []

    async def evaluate(expression, *args, **kw):
        calls.append(args)
        return 7 if args == ("2", "exact") else -1
    tab.evaluate = evaluate
    assert asyncio.run(tab.resolve("2")) == 7
    assert asyncio.run(tab.resolve("3")) == 3 and asyncio.run(tab.resolve(4)) == 4
    assert asyncio.run(tab.resolve("2", fields_only=True)) == 2       # typing into "2" means field 2, not a link
