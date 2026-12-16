"""Tab's navigation bookkeeping, driven by recorded CDP event sequences (no browser)."""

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
