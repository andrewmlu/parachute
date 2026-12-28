"""One Chrome tab driven over CDP: read the page, take a frame, act with real input events, wait on page events."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import glob
import json
import os
import time
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from .cdp import CDP, CDPError

OBSERVE_JS = files("parachute").joinpath("observe.js").read_text(encoding="utf-8")
# Where Chrome saves downloads unless its settings say otherwise. Parachute never changes it: the setting is the whole
# browser's, and other agents' tabs share this Chrome.
DOWNLOADS = Path.home() / "Downloads"

# Helpers for the scripts below. Elements of same-origin frames are numbered like the page's own; an element's point on
# the page is its place in its frame plus each frame's place. live() is false for an element of a frame that has since
# loaded another page (it can still say it is connected). deepAt() is the element under a page point, through frames
# and open shadow roots, for checking what a click would land on.
GEOMETRY_JS = """
  const live = (el) => !!el && el.isConnected && !!el.ownerDocument.defaultView;
  const offset = (el) => { let ox = 0, oy = 0;
    for (let w = el.ownerDocument.defaultView; w && w !== window && w.frameElement; w = w.parent) {
      const f = w.frameElement, fr = f.getBoundingClientRect(); ox += fr.x + f.clientLeft; oy += fr.y + f.clientTop; }
    return [ox, oy]; };
  const focused = () => { let el = document.activeElement;     // through shadow roots and same-origin frames
    for (;;) {
      if (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
      else if (el && /^I?FRAME$/.test(el.tagName) && el.contentDocument && el.contentDocument.activeElement)
        el = el.contentDocument.activeElement;
      else return el; } };
  const deepAt = (x, y) => { let el = document.elementFromPoint(x, y);
    for (;;) {
      if (el && /^I?FRAME$/.test(el.tagName) && el.contentDocument) {
        const r = el.getBoundingClientRect(); x -= r.x + el.clientLeft; y -= r.y + el.clientTop;
        el = el.contentDocument.elementFromPoint(x, y);
      } else if (el && el.shadowRoot) {
        const inner = el.shadowRoot.elementFromPoint(x, y); if (!inner || inner === el) return el; el = inner;
      } else return el; } };
"""

# Finds the element an action names by any of its names (visible text, label, aria-label, placeholder, value):
# exact match first, then prefix, then substring (kinds 'exact': only an exact match); among equals, elements in the
# main content and in view win.
# Returns its index in window.__pc or -1.
FIND_JS = """(q, kinds) => {""" + GEOMETRY_JS + """
  const norm = (s) => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const want = norm(q); const els = window.__pc || [];
  const names = (el) => [el.innerText, el.labels && el.labels[0] && el.labels[0].innerText, el.getAttribute('aria-label'),
    el.placeholder, el.title, el.alt, el.value, el.name].map(norm).filter(Boolean);
  const main = document.querySelector('main, #mw-content-text, article, [role=main]');
  let best = -1, bestScore = -Infinity;
  els.forEach((el, i) => {
    if (!live(el)) return;
    if (kinds === 'field' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) && !el.isContentEditable) return;
    let s = 0;
    for (const t of names(el)) s = Math.max(s, t === want ? 3 : t.startsWith(want) ? 2 : t.includes(want) ? 1 : 0);
    if (!s || (kinds === 'exact' && s < 3)) return;
    if (main && main.contains(el)) s += 0.5;
    const r = el.getBoundingClientRect(), [, oy] = offset(el); if (oy + r.bottom > 0 && oy + r.top < innerHeight) s += 0.25;
    if (el.tagName === 'IMG') s -= 10;      // a picture only when nothing else has the name: a link beside it wins
    if (s > bestScore) { best = i; bestScore = s; }
  });
  return best;
}"""

# For a hover or a scroll by name at something the page read does not number, such as a picture or a message: the
# visible element whose alt text, title, aria-label or own text best matches, in the page, its open shadow roots and its
# same-origin frames, added to window.__pc. Returns its index or -1.
FIND_ANY_JS = """(q) => {
  const norm = (s) => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const want = norm(q); let best = null, bestScore = 0;
  const roots = [document.body || document.documentElement];        // and every open shadow root and same-origin frame
  for (let k = 0; k < roots.length; k++) for (const el of roots[k].querySelectorAll('*')) {
    if (el.shadowRoot) roots.push(el.shadowRoot);
    if (/^I?FRAME$/.test(el.tagName)) try { if (el.contentDocument && el.contentDocument.body) roots.push(el.contentDocument.body); } catch (e) {}
    const names = [el.getAttribute('alt'), el.getAttribute('title'), el.getAttribute('aria-label'),
      el.children.length ? '' : el.textContent].map(norm).filter(Boolean);
    let s = 0;
    for (const t of names) s = Math.max(s, t === want ? 3 : t.startsWith(want) ? 2 : t.includes(want) ? 1 : 0);
    if (s > bestScore && (!el.checkVisibility || el.checkVisibility())) { best = el; bestScore = s; if (s === 3) break; }
  }
  if (!best) return -1;
  (window.__pc = window.__pc || []).push(best); return window.__pc.length - 1;
}"""

# What Enter would press in element i (null: the focused element, through frames and shadow roots): the element itself
# when it is a button or link, else its form's submit button (form.elements includes one outside the form tied to it
# by form=). Also whether the element is a field one types in, and whether it has a form.
PRESSED_JS = """(i) => {""" + GEOMETRY_JS + """
  const el = i === null ? focused() : (window.__pc || [])[i];
  const out = {label: '', editable: false, form: false};
  if (!el || !el.matches) return out;
  const name = (b) => String(b.innerText || b.value || (b.getAttribute && b.getAttribute('aria-label')) || b.title ||
    b.alt || '').trim().slice(0, 60);
  if (el.matches('button, a[href], summary, input[type=submit], input[type=button], input[type=image], ' +
                 '[role=button], [role=link]')) return {label: name(el), editable: false, form: !!el.form};
  out.editable = !!el.isContentEditable || el.tagName === 'TEXTAREA' || el.tagName === 'INPUT';
  if (el.form) {
    out.form = true;
    const b = Array.from(el.form.elements).find((b) => b.matches(
      'button[type=submit], button:not([type]), input[type=submit], input[type=image]'));
    if (b) out.label = name(b);
  }
  return out;
}"""

# Where to click element i on the page, whether it is the topmost thing there, and what it is. An element out of view is
# scrolled to first, its frames outermost first.
POINT_JS = """(i) => {""" + GEOMETRY_JS + """
  const el = (window.__pc || [])[i]; if (!live(el)) return null;
  const view = el.ownerDocument.defaultView, center = {block: 'center', inline: 'center', behavior: 'instant'};
  const out = (r, ox, oy) => r.top < 0 || r.bottom > view.innerHeight || r.left < 0 || r.right > view.innerWidth ||
    oy + r.top < 0 || oy + r.bottom > innerHeight || ox + r.left < 0 || ox + r.right > innerWidth;
  let r = el.getBoundingClientRect(), [ox, oy] = offset(el), moved = false;
  if (out(r, ox, oy)) {
    const frames = []; for (let w = view; w !== window && w.frameElement; w = w.parent) frames.unshift(w.frameElement);
    for (const f of frames) f.scrollIntoView(center);
    el.scrollIntoView(center);
    r = el.getBoundingClientRect(); [ox, oy] = offset(el); moved = true; }
  const lx = r.x + r.width / 2, ly = r.y + r.height / 2, top = deepAt(ox + lx, oy + ly);
  const a = el.closest('a[href]');   // a link in a frame loads the frame, not the page: no page load to wait for
  const goes = view === window && !!a && a.href.split('#')[0] !== location.href.split('#')[0] &&
    !a.href.startsWith('javascript:');
  return {x: ox + lx, y: oy + ly, w: r.width, h: r.height, moved,
          hit: !!top && (el === top || el.contains(top) || top.contains(el)), goes,
          tag: el.tagName, type: (el.type || '').toLowerCase(), editable: el.isContentEditable,
          secret: window.__pcSecret ? window.__pcSecret(el) : '',
          label: String(el.innerText || el.value || el.getAttribute('aria-label') || el.alt || el.placeholder || '')
            .trim().slice(0, 60)};
}"""

# Which secret a field holds, if any: a password, a card number, CVC or expiry, or a one-time code, by its type, its
# autocomplete (which names a card or code whatever its label says), or words in its name, id or label. A promo,
# coupon, gift, zip or postal code is not one. Defined in every document from its start (in SAME_TAB_JS), for the page
# read, the type guard and the masking of screenshots alike.
SECRET_JS = """
  window.__pcSecret = (el) => {
    if (!el || el.tagName !== 'INPUT') return '';
    const t = (el.type || 'text').toLowerCase();
    if (t === 'password') return 'password';
    if (['checkbox', 'radio', 'submit', 'button', 'hidden', 'file', 'image', 'reset', 'range', 'color'].includes(t))
      return '';
    const ac = String(el.getAttribute('autocomplete') || '').toLowerCase();
    if (ac.includes('cc-number')) return 'card-number';
    if (ac.includes('cc-csc')) return 'card-cvc';
    if (ac.includes('cc-exp')) return 'card-expiry';
    if (ac.includes('one-time-code')) return 'one-time-code';
    const w = [el.name, el.id, el.getAttribute('aria-label'), el.placeholder,
      el.labels && el.labels[0] && el.labels[0].innerText].join(' ').toLowerCase();
    if (/promo|coupon|discount|voucher|gift|zip|postal|post.?code|referral/.test(w)) return '';   // anyone may type
    if (/card.?(num|no\\b)|(^|[^a-z])cc.?num/.test(w)) return 'card-number';
    if (/(^|[^a-z])(cvv|cvc|csc|cvn)|security.?code|card.?(code|verification)/.test(w)) return 'card-cvc';
    if (/card.?exp|exp(iry|iration)?.?(date|month|year)|(^|[^a-z])mm ?\\/ ?yy/.test(w)) return 'card-expiry';
    if (/(^|[^a-z])otp([^a-z]|$)|one.?time.?(pass)?code|verification.?code|2fa|two.?factor/.test(w))
      return 'one-time-code';
    return '';
  };
"""

# Draws every secret field but a password (which Chrome masks itself) masked like a password, in the page and its
# same-origin frames, just before a screenshot, so no picture of the page shows a card number or a code.
MASK_JS = """(() => { const kind = window.__pcSecret; if (!kind) return;
  const docs = [document];
  for (let k = 0; k < docs.length; k++) for (const f of docs[k].querySelectorAll('iframe, frame')) {
    try { if (f.contentDocument) docs.push(f.contentDocument); } catch (e) {} }
  for (const d of docs) for (const el of d.querySelectorAll('input')) {
    const s = kind(el); if (s && s !== 'password') el.style.setProperty('-webkit-text-security', 'disc', 'important'); }
})()"""

# Runs in every document of a run's tab before the page's own scripts. A new window or tab would come to the front of
# the screen, so links, forms and window.open stay in this tab: a window.open after a click loads its page here, and
# one without a click returns null, as Chrome's popup blocker does.
SAME_TAB_JS = """(() => {""" + SECRET_JS + """
  if (window.__pcSameTab) return; window.__pcSameTab = true;
  const here = (e) => { const el = e.target && e.target.closest && e.target.closest('a[href], area[href], form');
    if (el) el.target = '_self'; };
  addEventListener('click', here, true); addEventListener('submit', here, true);
  const submit = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { this.target = '_self'; return submit.call(this); };
  const open = window.open;
  window.open = function (url, name, ...rest) {
    if (['_self', '_parent', '_top'].includes(name)) return open.call(this, url, name, ...rest);
    if (!url || !(navigator.userActivation && navigator.userActivation.isActive)) return null;
    try { top.location.href = new URL(url, location.href).href; } catch (e) {}
    return null;
  };
  // A page meant as a popup (a sign-in, say) closes itself when it is done; here it is the run's tab, so it stays
  // open. A print sheet would bring Chrome to the front, so printing does nothing. The next page read says so.
  const asked = (what) => { (window.__pcAsked = window.__pcAsked || []).push(what); };
  window.close = () => asked('close');
  window.print = () => asked('print');
})()"""

# Resolves after the page's DOM has had no mutations for quiet_ms, or after max_ms.
QUIET_JS = """(quiet_ms, max_ms) => new Promise((done) => {
  let t; const finish = () => { obs.disconnect(); done(true); };
  const obs = new MutationObserver(() => { clearTimeout(t); t = setTimeout(finish, quiet_ms); });
  obs.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  t = setTimeout(finish, quiet_ms); setTimeout(finish, max_ms);
})"""

# The height of the box that scrolls under a page point: up from the element there, out of shadow roots and frames,
# each element's style read from its own document.
SCROLL_BOX_JS = """(x, y) => {""" + GEOMETRY_JS + """
  for (let el = deepAt(x, y); el && el !== document.documentElement;) {
    const view = el.ownerDocument.defaultView || window;
    const o = view.getComputedStyle(el).overflowY;
    if (el.scrollHeight > el.clientHeight + 1 && (o === 'auto' || o === 'scroll')) return el.clientHeight;
    el = el.parentElement || (el.getRootNode && el.getRootNode().host) || view.frameElement;
  }
  return innerHeight;
}"""

# What the page read says when the page asked for something a run does not do (SAME_TAB_JS stubs them).
ASKED = {"close": "[page asked to close its window, as a sign-in popup does when it is finished; popups open in this tab, "
                  "so go back to the page that opened it]\n",
         "print": "[page asked to print: no print dialog opens in a run; read the page or keep it instead]\n"}

# Key combos: CDP's modifier bits, and the editing commands Chrome does not run by itself for a key sent over CDP.
ALT, CONTROL, META, SHIFT = 1, 2, 4, 8
MODIFIERS = {"alt": ALT, "option": ALT, "control": CONTROL, "ctrl": CONTROL, "meta": META, "cmd": META,
             "command": META, "shift": SHIFT}
EDIT_COMMANDS = {"a": "selectAll", "c": "copy", "x": "cut", "v": "paste", "z": "undo"}

# Resolves true once the visible text of the page or a same-origin frame in it holds want (lower case), checked now
# and then on each DOM change in any of them; false after ms.
WAIT_TEXT_JS = """(want, ms) => new Promise((done) => {
  const docs = () => { const out = [document];
    for (let k = 0; k < out.length; k++) for (const f of out[k].querySelectorAll('iframe, frame')) {
      try { if (f.contentDocument) out.push(f.contentDocument); } catch (e) {} }
    return out; };
  const has = () => docs().some((d) => !!d.body && d.body.innerText.toLowerCase().includes(want));
  if (has()) return done(true);
  const watched = new Set();
  const watch = () => { for (const d of docs()) if (!watched.has(d)) {
    watched.add(d); obs.observe(d, {subtree: true, childList: true, attributes: true, characterData: true}); } };
  const obs = new MutationObserver(() => { watch(); if (has()) { obs.disconnect(); clearTimeout(t); done(true); } });
  watch();
  const t = setTimeout(() => { obs.disconnect(); done(false); }, ms);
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
        self.sessions = {session}            # the tab's own session and those of its cross-origin frames
        self.file_inputs = False             # list hidden file inputs in the page read (a task with files to upload)
        self.chooser: asyncio.Future | None = None   # an upload waiting for the file chooser its click opens
        self.downloads: dict[str, dict] = {}  # by guid: what this tab downloaded (url, name, state, when it began)
        self.download_news: list[str] = []    # downloads begun or ended since the last read, shown at its top
        self.download_moved = asyncio.Event()
        self.accept_dialogs = False          # a run that may act (--no-read-only) says OK to a confirm
        self.accept_next = False             # and so does any run to the one dialog an approved click raises
        self._off = [cdp.on("Page.javascriptDialogOpening", self._on_dialog),
                     cdp.on("Page.fileChooserOpened", self._on_file_chooser),
                     cdp.on("Target.attachedToTarget", self._on_attached),
                     cdp.on("Page.downloadWillBegin", self._on_download),
                     cdp.on("Page.downloadProgress", self._on_download_progress),
                     cdp.on("Page.frameStartedNavigating", self._on_nav_start),
                     cdp.on("Page.frameRequestedNavigation", self._on_nav_start),
                     cdp.on("Page.frameStartedLoading", self._on_nav_start),
                     cdp.on("Page.domContentEventFired", self._on_loaded),
                     # A page restored from the back/forward cache, or a navigation that was cancelled, never fires
                     # DOMContentLoaded; the main frame stopping is its end.
                     cdp.on("Page.frameStoppedLoading", self._on_stopped)]

    @classmethod
    async def open(cls, cdp: CDP, width: int = 1280, height: int = 800) -> Tab:
        # Never in front: a run's tab opens behind the person's own tabs, and nothing here ever activates it.
        target = await cdp.send("Target.createTarget", {"url": "about:blank", "background": True})
        return await cls.attach(cdp, target["targetId"], width, height)

    @classmethod
    async def attach(cls, cdp: CDP, target_id: str, width: int = 1280, height: int = 800) -> Tab:
        """Drive a tab that is already open, such as one a hand-off left on the page where it stopped."""
        session = (await cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True}))["sessionId"]
        tab = cls(cdp, target_id, session, width, height)
        await tab.guard(session)
        tree = await tab.send("Page.getFrameTree")
        tab._main_frame = tree["frameTree"]["frame"]["id"]
        await tab.send("Emulation.setDeviceMetricsOverride",
                       {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
        await tab.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        return tab

    async def send(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        return await self.cdp.send(method, params, session=self.session, timeout=timeout)

    async def guard(self, session: str):
        """Keep a document from taking the screen: the native file picker and new windows would bring Chrome to the
        front, so intercept the one and keep the other in this tab. Frames from other sites run in processes of their
        own, out of reach of the tab's session, so each is attached as it appears and guarded the same way."""
        for method, params in (("Page.enable", None), ("Page.setInterceptFileChooserDialog", {"enabled": True}),
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": SAME_TAB_JS, "runImmediately": True}),
                               ("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True,
                                                         "flatten": True})):
            await self.cdp.send(method, params, session=session)

    def _on_attached(self, params, sid):
        if sid in self.sessions:
            asyncio.get_running_loop().create_task(self._guard_attached(params))

    async def _guard_attached(self, params):
        """A frame from another site (or a worker) attached paused: guard a frame, then let it run either way."""
        child = params.get("sessionId")
        try:
            if params.get("targetInfo", {}).get("type") == "iframe":
                self.sessions.add(child)
                await self.guard(child)
        except CDPError:            # the frame went away while it was being guarded
            pass
        finally:
            with contextlib.suppress(CDPError):
                await self.cdp.send("Runtime.runIfWaitingForDebugger", session=child)

    def _on_nav_start(self, params, sid):
        if params.get("navigationType", "").startswith("same") or params.get("disposition", "currentTab") != "currentTab":
            return
        if sid == self.session and params.get("frameId") == self._main_frame and self.loaded.is_set():
            self.navigating = True
            self.nav_count += 1
            self.loaded.clear()

    def _on_dialog(self, params, sid):
        """An open alert or confirm blocks every script call to the page. Close it at once. An alert or a leave-page
        check is let through. A confirm is cancelled, so a dialog never approves anything, unless the run may act or
        it is the one dialog raised by a click the caller approved. A prompt is always cancelled."""
        if sid not in self.sessions:
            return
        kind = params.get("type")
        closed = kind in ("alert", "beforeunload")
        accept = closed or (kind == "confirm" and (self.accept_dialogs or self.accept_next))
        self.accept_next = False
        self.dialogs.append(f'{kind} "{params.get("message", "")[:200]}" '
                            f'({"closed" if closed else "accepted" if accept else "cancelled"})')
        asyncio.get_running_loop().create_task(self.cdp.send("Page.handleJavaScriptDialog", {"accept": accept},
                                                             session=sid))

    def _on_file_chooser(self, params, sid):
        """With interception on, Chrome shows no file picker and tells us instead: an upload waiting for it takes it,
        else nothing is chosen."""
        if sid in self.sessions and self.chooser and not self.chooser.done():
            self.chooser.set_result((params, sid))
        elif sid in self.sessions:
            self.dialogs.append("file chooser (not shown: the native file picker would take the screen)")

    def _on_download(self, params, sid):
        if sid in self.sessions:
            name = params.get("suggestedFilename") or ""
            self.downloads[params.get("guid")] = {"url": params.get("url"), "name": name, "state": "inProgress",
                                                  "began": time.time()}
            self.download_news.append(f'"{name}" started')

    def _on_download_progress(self, params, sid):
        d = self.downloads.get(params.get("guid"))
        if d and params.get("state") in ("completed", "canceled") and d["state"] != params["state"]:
            d["state"] = params["state"]
            self.download_news.append(f'"{d["name"]}" {d["state"]}')
            self.download_moved.set()

    async def finish_downloads(self, wait: float = 5) -> list[dict]:
        """What this tab downloaded, after giving any still going up to wait seconds. Chrome reports no file path, so
        each file is looked up by name in the download folder; a second copy is Chrome's "name (1).ext"."""
        deadline = time.perf_counter() + wait
        while any(d["state"] == "inProgress" for d in self.downloads.values()) and time.perf_counter() < deadline:
            self.download_moved.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.download_moved.wait(), deadline - time.perf_counter())
        out = []
        for d in self.downloads.values():
            stem, ext = os.path.splitext(d["name"])
            # Only a file written since this download began (a moment's slack for the clock): another tab's
            # download of the same name, or an older copy, is not it. With no name there is nothing to look up.
            found = [p for p in (DOWNLOADS / d["name"], *DOWNLOADS.glob(f"{glob.escape(stem)} (*){glob.escape(ext)}"))
                     if p.is_file() and p.stat().st_mtime >= d["began"] - 0.5] \
                if d["state"] == "completed" and d["name"] else []
            out.append({"url": d["url"], "name": d["name"], "state": d["state"],
                        "path": str(max(found, key=lambda p: p.stat().st_mtime)) if found else None,
                        "folder": str(DOWNLOADS)})
        return out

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
        r = await self.evaluate(f"({OBSERVE_JS})({json.dumps({'files': self.file_inputs})})")
        self.fresh = True
        shown, self.dialogs = "".join(f"[page dialog: {d}]\n" for d in self.dialogs), []
        shown, self.download_news = shown + "".join(f"[download: {d}]\n" for d in self.download_news), []
        for what in dict.fromkeys(r.get("asked") or []):
            shown += ASKED.get(what, "")
        return Observation(url=r["url"], title=r["title"], text=shown + r["text"], elements=r["elements"], scroll=r["scroll"],
                           ts_ns=time.time_ns(), read_ms=round((time.perf_counter() - t0) * 1000, 1))

    async def screenshot(self, quality: int = 60, scale: float = 1.0, full_page: bool = False,
                         timeout: float = 5) -> bytes:
        """The viewport as JPEG, or with full_page the whole page down to its end (at most 12,000 px tall), sharper,
        so a total or a confirmation at the bottom is in the picture. A background tab of a window out of sight can
        take seconds to draw a frame, and input waits while a capture is going: timeout bounds that wait."""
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
        with contextlib.suppress(CDPError, TimeoutError):   # a page between documents has nothing to mask yet
            await self.evaluate(MASK_JS, timeout=1)
        async with self.input_lock:
            r = await self.send("Page.captureScreenshot", params, timeout=timeout)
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

    async def wait_text(self, text: str, timeout: float = 15) -> bool:
        """Wait until the page shows text (any case), at most timeout seconds; a page loaded meanwhile is watched
        from its start."""
        deadline = time.perf_counter() + timeout
        while (left := deadline - time.perf_counter()) > 0:
            try:
                return bool(await self.evaluate(WAIT_TEXT_JS, text.lower(), int(left * 1000), await_promise=True,
                                                timeout=left + 3))
            except CDPError:                 # the page navigated during the wait: watch the new one
                await asyncio.sleep(0.05)
                await self.ready(timeout=max(0.1, deadline - time.perf_counter()))
        return False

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
    async def resolve(self, target, fields_only: bool = False, anywhere: bool = False) -> int:
        """An action's target is an element number from the last read, or the element's visible text or label; with
        anywhere, also any visible element by its alt text, title or text."""
        if isinstance(target, int):
            return target
        if isinstance(target, str) and target.isdigit():     # "2" names a page link more often than element 2
            i = -1 if fields_only else await self.evaluate(FIND_JS, target, "exact")
            return i if isinstance(i, int) and i >= 0 else int(target)
        if not self.fresh:                   # the page changed since the last read: number its elements again
            await self.observe()
        i = await self.evaluate(FIND_JS, str(target), "field" if fields_only else "any")
        if anywhere and (i is None or i < 0):
            i = await self.evaluate(FIND_ANY_JS, str(target))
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
        return await self.evaluate("""(x, y) => {""" + GEOMETRY_JS + """ const el = deepAt(x, y);
          const c = el && (el.closest('a, button, input, select, [role=button], [role=link], [onclick]') || el);
          return c ? String(c.innerText || c.value || c.getAttribute('aria-label') || c.title || c.alt || '').trim().slice(0, 60) : ''; }""",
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
        await self.evaluate("(i) => {" + GEOMETRY_JS + " const el = (window.__pc || [])[i]; if (live(el)) el.click(); }", i)

    async def pressed(self, i: int | None = None) -> dict:
        """What Enter would press in element i, or in the focused element: see PRESSED_JS."""
        return await self.evaluate(PRESSED_JS, i) or {}

    async def focused_secret(self) -> str:
        """The secret kind of the focused field ('' for none), for typing into whatever has the focus."""
        return await self.evaluate("(() => {" + GEOMETRY_JS + " const el = focused(); "
                                   "return el && window.__pcSecret ? window.__pcSecret(el) : ''; })()") or ""

    async def upload(self, i: int, path: str):
        """Give element i a file: a file input (or a label or box holding one) gets it directly; any other control,
        such as a styled button that opens the picker by script, is clicked, and the file chooser it opens (never
        shown) gets it."""
        r = await self.send("Runtime.evaluate", {"expression": f"""(() => {{ const el = (window.__pc || [])[{i}];
          if (!el) return null; if (el.matches('input[type=file]')) return el;
          const c = el.control || (el.querySelector && el.querySelector('input[type=file]'));
          return c && c.matches('input[type=file]') ? c : null; }})()"""})
        if oid := r.get("result", {}).get("objectId"):
            await self.send("DOM.setFileInputFiles", {"files": [path], "objectId": oid})
            return
        self.chooser = asyncio.get_running_loop().create_future()
        try:
            p = await self.point(i)
            await self.mouse_click(p["x"], p["y"])
            opened, sid = await asyncio.wait_for(self.chooser, 3)
        except TimeoutError:
            raise ActionError(f"element {i} is no file input and opened no file chooser") from None
        finally:
            self.chooser = None
        await self.cdp.send("DOM.setFileInputFiles", {"files": [path], "backendNodeId": opened["backendNodeId"]},
                            session=sid)

    async def type_text(self, text: str):
        await self.send("Input.insertText", {"text": text})

    async def key(self, name: str):
        """Press a key, or a combo such as Control+A, Meta+Enter or Shift+Tab."""
        self.fresh = False
        mods, _, key = name.rpartition("+") if len(name) > 1 else ("", "", name)
        if not key:                                       # "Control++": the plus key itself
            mods, key = mods[:-1], "+"
        bits = sum(MODIFIERS.get(m.strip().lower(), 0) for m in mods.split("+") if m)
        if key in KEYS:
            vk, text = KEYS[key]
            code = key
        else:
            vk = ord(key.upper()) if len(key) == 1 and key.isalnum() else 0
            text = key if len(key) == 1 else ""
            code = f"Key{key.upper()}" if len(key) == 1 and key.isalpha() else f"Digit{key}" if key.isdigit() else key
        if bits & ~SHIFT:                                 # with Control, Alt or Meta a key types nothing
            text = ""
        elif bits and len(text) == 1:
            text = text.upper()
        base = {"key": " " if key == "Space" else key.lower() if bits & ~SHIFT and len(key) == 1 else key,
                "code": code, "windowsVirtualKeyCode": vk, "modifiers": bits}
        # Chrome runs no editing command for a key sent this way, so the usual ones are named (Control+A or Meta+A
        # selects all, on any system).
        command = EDIT_COMMANDS.get(key.lower()) if bits & (CONTROL | META) and len(key) == 1 else None
        async with self.input_lock:
            await self.send("Input.dispatchKeyEvent", {"type": "keyDown", "text": text, **base} if text else
                            {"type": "rawKeyDown", **base, **({"commands": [command]} if command else {})})
            await self.send("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    async def hover(self, x: float, y: float):
        """Move the mouse over a point, for menus that open on hover."""
        self.fresh = False
        async with self.input_lock:
            await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    async def scroll(self, direction: str, x: float | None = None, y: float | None = None):
        """Scroll the page, or with a point the box under it that scrolls (a chat pane, a drawer), by most of its
        height, so nothing in it is skipped."""
        self.fresh = False
        height = self.height
        if x is not None:
            height = await self.evaluate(SCROLL_BOX_JS, x, y) or self.height
        dy = {"down": 0.8, "up": -0.8}.get(direction, 0.8) * height
        await self.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": self.width / 2 if x is None else x,
                                                     "y": self.height / 2 if y is None else y, "deltaX": 0,
                                                     "deltaY": dy})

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
        # Select what the field holds, so typing replaces it; an editable area (a rich-text editor) has no select().
        await self.evaluate("""(i) => { const el = window.__pc[i]; el.focus(); if (el.select) el.select();
          else if (el.isContentEditable) el.ownerDocument.getSelection().selectAllChildren(el); }""", i)
