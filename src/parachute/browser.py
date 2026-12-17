"""One Chrome tab driven over CDP: read the page, take a frame, act with real input events, wait on page events."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import time
from dataclasses import dataclass, field
from importlib.resources import files

from .cdp import CDP, CDPError

OBSERVE_JS = files("parachute").joinpath("observe.js").read_text()

# Finds the element an action names by any of its names (visible text, label, aria-label, placeholder, value):
# exact match first, then prefix, then substring; among equals, elements in the main content and in view win.
# Returns its index in window.__pc or -1.
FIND_JS = """(q, kinds) => {
  const norm = (s) => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const want = norm(q); const els = window.__pc || [];
  const names = (el) => [el.innerText, el.labels && el.labels[0] && el.labels[0].innerText, el.getAttribute('aria-label'),
    el.placeholder, el.title, el.alt, el.value, el.name].map(norm).filter(Boolean);
  const main = document.querySelector('main, #mw-content-text, article, [role=main]');
  let best = -1, bestScore = -1;
  els.forEach((el, i) => {
    if (!el.isConnected) return;
    if (kinds === 'field' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) && !el.isContentEditable) return;
    let s = 0;
    for (const t of names(el)) s = Math.max(s, t === want ? 3 : t.startsWith(want) ? 2 : t.includes(want) ? 1 : 0);
    if (!s) return;
    if (main && main.contains(el)) s += 0.5;
    const r = el.getBoundingClientRect(); if (r.bottom > 0 && r.top < innerHeight) s += 0.25;
    if (s > bestScore) { best = i; bestScore = s; }
  });
  return best;
}"""

POINT_JS = """(i) => {
  const el = (window.__pc || [])[i]; if (!el || !el.isConnected) return null;
  const link = el.closest('a[target], form[target]'); if (link) link.removeAttribute('target');  // stay in this tab
  let r = el.getBoundingClientRect(), moved = false;
  if (r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) {
    el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'}); r = el.getBoundingClientRect(); moved = true; }
  const x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
  const a = el.closest('a[href]');
  const goes = !!a && a.href.split('#')[0] !== location.href.split('#')[0] && !a.href.startsWith('javascript:');
  return {x, y, w: r.width, h: r.height, moved, hit: !!top && (el === top || el.contains(top) || top.contains(el)), goes,
          tag: el.tagName, type: (el.type || '').toLowerCase(), editable: el.isContentEditable,
          label: String(el.innerText || el.value || el.getAttribute('aria-label') || el.placeholder || '').trim().slice(0, 60)};
}"""

# Resolves after the page's DOM has had no mutations for quiet_ms, or after max_ms.
QUIET_JS = """(quiet_ms, max_ms) => new Promise((done) => {
  let t; const finish = () => { obs.disconnect(); done(true); };
  const obs = new MutationObserver(() => { clearTimeout(t); t = setTimeout(finish, quiet_ms); });
  obs.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  t = setTimeout(finish, quiet_ms); setTimeout(finish, max_ms);
})"""

KEYS = {"Enter": (13, "\r"), "Tab": (9, "\t"), "Escape": (27, ""), "Backspace": (8, ""), "ArrowDown": (40, ""),
        "ArrowUp": (38, ""), "ArrowLeft": (37, ""), "ArrowRight": (39, ""), "PageDown": (34, ""), "PageUp": (33, ""),
        "Space": (32, " ")}


@dataclass
class Observation:
    url: str
    title: str
    text: str
    elements: list[dict]
    scroll: dict
    ts_ns: int
    read_ms: float
    image: bytes | None = None
    extra: dict = field(default_factory=dict)


class ActionError(Exception):
    pass


class Tab:
    """A tab of our own in an existing Chrome. Never activates it, so the browser stays in the background."""

    def __init__(self, cdp: CDP, target_id: str, session: str, width: int, height: int):
        self.cdp, self.target_id, self.session = cdp, target_id, session
        self.width, self.height = width, height
        self.navigating = False
        self.nav_count = 0
        self.fresh = False                   # the element numbers in the page match the last read
        # A screenshot taken between a mouse press and release swallows the click, so input sequences and
        # screenshots take turns on this lock.
        self.input_lock = asyncio.Lock()
        self.loaded = asyncio.Event()        # set by DOMContentLoaded, cleared when a navigation starts
        self.loaded.set()
        self._main_frame: str | None = None
        self.dialogs: list[str] = []         # dialogs answered since the last read, shown at the top of the next one
        self._off = [cdp.on("Page.javascriptDialogOpening", self._on_dialog),
                     cdp.on("Page.frameStartedNavigating", self._on_nav_start),
                     cdp.on("Page.frameRequestedNavigation", self._on_nav_start),
                     cdp.on("Page.frameStartedLoading", self._on_nav_start),
                     cdp.on("Page.domContentEventFired", self._on_loaded),
                     # A page restored from the back/forward cache, or a navigation that was cancelled, never fires
                     # DOMContentLoaded; the main frame stopping is its end.
                     cdp.on("Page.frameStoppedLoading", self._on_stopped)]

    @classmethod
    async def open(cls, cdp: CDP, width: int = 1280, height: int = 800) -> Tab:
        target = await cdp.send("Target.createTarget", {"url": "about:blank", "background": True})
        return await cls.attach(cdp, target["targetId"], width, height)

    @classmethod
    async def attach(cls, cdp: CDP, target_id: str, width: int = 1280, height: int = 800) -> Tab:
        """Drive a tab that is already open, such as one a hand-off left on the page where it stopped."""
        session = (await cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True}))["sessionId"]
        tab = cls(cdp, target_id, session, width, height)
        await tab.send("Page.enable")
        tree = await tab.send("Page.getFrameTree")
        tab._main_frame = tree["frameTree"]["frame"]["id"]
        await tab.send("Emulation.setDeviceMetricsOverride",
                       {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
        await tab.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        return tab

    async def send(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        return await self.cdp.send(method, params, session=self.session, timeout=timeout)

    def _on_nav_start(self, params, sid):
        if params.get("navigationType", "").startswith("same") or params.get("disposition", "currentTab") != "currentTab":
            return
        if sid == self.session and params.get("frameId") == self._main_frame and self.loaded.is_set():
            self.navigating = True
            self.nav_count += 1
            self.loaded.clear()

    def _on_dialog(self, params, sid):
        """An open alert or confirm blocks every script call to the page. Close it at once: confirm and prompt are
        cancelled, so a dialog never approves anything; an alert or a leave-page check is let through."""
        if sid != self.session:
            return
        accept = params.get("type") in ("alert", "beforeunload")
        self.dialogs.append(f'{params.get("type")} "{params.get("message", "")[:200]}" '
                            f'({"closed" if accept else "cancelled"})')
        asyncio.get_running_loop().create_task(self.send("Page.handleJavaScriptDialog", {"accept": accept}))

    def _on_loaded(self, params, sid):
        if sid == self.session:
            self.loaded.set()

    def _on_stopped(self, params, sid):
        if params.get("frameId") == self._main_frame:
            self._on_loaded(params, sid)

    def detach(self):
        """Stop listening to the tab's events, leaving it open."""
        for off in self._off:
            off()

    async def close(self):
        self.detach()
        with contextlib.suppress(CDPError):
            await self.cdp.send("Target.closeTarget", {"targetId": self.target_id})

    # --- reading ------------------------------------------------------------------------------------------------
    async def evaluate(self, expression: str, *args, await_promise: bool = False, timeout: float = 15):
        if args:
            expression = f"({expression})({', '.join(json.dumps(a) for a in args)})"
        r = await self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True,
                                                 "awaitPromise": await_promise}, timeout=timeout)
        if "exceptionDetails" in r:
            raise CDPError(r["exceptionDetails"].get("exception", {}).get("description") or "script error")
        return r["result"].get("value")

    async def observe(self) -> Observation:
        t0 = time.perf_counter()
        r = await self.evaluate(f"({OBSERVE_JS})()")
        self.fresh = True
        shown, self.dialogs = "".join(f"[page dialog: {d}]\n" for d in self.dialogs), []
        return Observation(url=r["url"], title=r["title"], text=shown + r["text"], elements=r["elements"], scroll=r["scroll"],
                           ts_ns=time.time_ns(), read_ms=round((time.perf_counter() - t0) * 1000, 1))

    async def screenshot(self, quality: int = 60, scale: float = 1.0, full_page: bool = False) -> bytes:
        """The viewport as JPEG, or with full_page the whole page down to its end (at most 12,000 px tall), sharper,
        so a total or a confirmation at the bottom is in the picture."""
        params: dict = {"format": "jpeg", "quality": quality}
        if scale != 1.0:
            params["clip"] = {"x": 0, "y": 0, "width": self.width, "height": self.height, "scale": scale}
        if full_page:
            size = (await self.send("Page.getLayoutMetrics"))["cssContentSize"]
            params.update(quality=85, captureBeyondViewport=True,
                          clip={"x": 0, "y": 0, "width": self.width, "scale": 1,
                                "height": min(max(size["height"], self.height), 12000)})
        # A background tab mid-navigation has no frame to give, so capture once the new page has loaded.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.loaded.wait(), 5)
        async with self.input_lock:
            r = await self.send("Page.captureScreenshot", params, timeout=5)
        return base64.b64decode(r["data"])

    # --- waiting ------------------------------------------------------------------------------------------------
    async def settle(self, quiet_ms: int = 150, max_ms: int = 3000, nav_grace_ms: int = 60):
        """Wait until the page is ready to read again: a navigation's DOMContentLoaded, then a quiet DOM."""
        deadline = time.perf_counter() + max_ms / 1000
        await asyncio.sleep(nav_grace_ms / 1000)          # a click's navigation starts within a few ms
        if self.navigating:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.loaded.wait(), timeout=max(0.1, deadline - time.perf_counter()))
            self.navigating = False
        remaining = int((deadline - time.perf_counter()) * 1000)
        if remaining > 0:
            wait = min(remaining, 1500)
            try:   # some pages never run their timers (a raw text file, say); the wait gives up at its own limit
                await self.evaluate(QUIET_JS, quiet_ms, wait, await_promise=True, timeout=wait / 1000 + 0.5)
            except TimeoutError:
                pass
            except CDPError:                               # navigated during the wait: the new page's load counts
                if self.navigating:
                    await self.settle(quiet_ms, max(200, remaining), 0)

    async def ready(self, timeout: float = 10):
        """Wait out a navigation in progress: input sent before the new page has loaded is dropped."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.loaded.wait(), timeout)
        self.navigating = False

    async def goto(self, url: str, timeout: float = 20):
        self.fresh = False
        self.nav_count += 1
        self.loaded.clear()
        await self.send("Page.navigate", {"url": url})
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.loaded.wait(), timeout)
        self.navigating = False

    # --- acting -------------------------------------------------------------------------------------------------
    async def resolve(self, target, fields_only: bool = False) -> int:
        """An action's target is an element number from the last read, or the element's visible text or label."""
        if isinstance(target, int) or (isinstance(target, str) and target.isdigit()):
            return int(target)
        if not self.fresh:                   # the page changed since the last read: number its elements again
            await self.observe()
        i = await self.evaluate(FIND_JS, str(target), "field" if fields_only else "any")
        if i is None or i < 0:
            raise ActionError(f"no element matching {target!r}")
        return i

    async def point(self, i: int) -> dict:
        p = await self.evaluate(POINT_JS, i)
        if not p:
            raise ActionError(f"element {i} is gone; read the page again")
        return p

    async def history_index(self) -> int:
        """Where the tab is in its back/forward list."""
        return (await self.send("Page.getNavigationHistory"))["currentIndex"]

    async def label_at(self, x: float, y: float) -> str:
        """The text of the control under a point, for checking a click by pixel before it is sent."""
        return await self.evaluate("""(x, y) => { const el = document.elementFromPoint(x, y);
          const c = el && (el.closest('a, button, input, select, [role=button], [role=link], [onclick]') || el);
          return c ? String(c.innerText || c.value || c.getAttribute('aria-label') || c.title || '').trim().slice(0, 60) : ''; }""",
                                   x, y) or ""

    async def mouse_click(self, x: float, y: float):
        self.fresh = False
        async with self.input_lock:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                await self.send("Input.dispatchMouseEvent",
                                {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})

    async def dom_click(self, i: int):
        self.fresh = False
        # A page that swapped its content in place (a single-page app) has detached the element: leave it be.
        await self.evaluate("(i) => { const el = (window.__pc || [])[i]; if (el && el.isConnected) el.click(); }", i)

    async def type_text(self, text: str):
        await self.send("Input.insertText", {"text": text})

    async def key(self, name: str):
        self.fresh = False
        code, text = KEYS.get(name, (0, name if len(name) == 1 else ""))
        base = {"key": name if name != "Space" else " ", "windowsVirtualKeyCode": code, "code": name}
        async with self.input_lock:
            await self.send("Input.dispatchKeyEvent", {"type": "keyDown", "text": text, **base} if text else
                            {"type": "rawKeyDown", **base})
            await self.send("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    async def scroll(self, direction: str):
        self.fresh = False
        dy = {"down": 0.8, "up": -0.8}.get(direction, 0.8) * self.height
        await self.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": self.width / 2,
                                                     "y": self.height / 2, "deltaX": 0, "deltaY": dy})

    async def select(self, i: int, option: str):
        ok = await self.evaluate("""(i, opt) => { const el = window.__pc[i]; if (!el || !el.options) return false;
            const o = Array.from(el.options).find((o) => o.text.trim().toLowerCase() === opt.toLowerCase() ||
              o.value.toLowerCase() === opt.toLowerCase()) ||
              Array.from(el.options).find((o) => o.text.toLowerCase().includes(opt.toLowerCase()));
            if (!o) return false; el.value = o.value;
            el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true}));
            return true; }""", i, option)
        if not ok:
            raise ActionError(f"no option {option!r} in element {i}")

    async def focus_clear(self, i: int):
        await self.evaluate("(i) => { const el = window.__pc[i]; el.focus(); if (el.select) el.select(); }", i)
