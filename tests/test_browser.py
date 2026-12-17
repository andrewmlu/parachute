"""Tab's navigation bookkeeping, driven by recorded CDP event sequences (no browser)."""

import asyncio
import time

from parachute.browser import Tab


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
