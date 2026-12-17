"""Render a run from its saved frames and timestamps, with a drawn cursor.

Not a screen recording: the tab runs in the background, so no video of it exists. Each frame shows the newest
screenshot taken at or before that moment of the run. Under it, in plain words, is the one thing the run was doing then:
"Thinking…" while the model reads the page and decides, or the action it took, with a box on the element the action
used. A route of the pages so far fills in as the run goes, and the clock shows the run's own time.

The replay keeps close to the run's real total time, but not to an even pace. A model often sends several actions in
one reply, and they run within milliseconds of each other. So that each can be read, every caption stays up for at
least MIN_SHOW_S: the replay slows down there, then catches up in the waits that follow (while the model thinks or a
page loads), as far as they leave room. The clock always shows the run's real time, so it runs slow, then fast, and
ends where the run ended.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from itertools import pairwise
from pathlib import Path
from urllib.parse import urlsplit

from .capture import load

NOTE = ("Drawn from the run's saved screenshots and timestamps, not a screen recording. The clock is the run's real "
        "time: it slows where actions sent together are shown one at a time, then catches up.")
MIN_SHOW_S = 0.6        # every caption stays up at least this long
GLIDE_S = 0.35          # the cursor moves to a click point over this long before the click
PULSE_S = 0.3
HIGHLIGHT_S = 1.2       # how long the box around an action's element stays up, fading
HOLD_END_S = 3.0        # the last frame stays up this long, with the result

BG, TEXT, MUTED = (17, 18, 22), (238, 238, 240), (150, 152, 160)
ACCENT, FAILED = (255, 190, 40), (240, 96, 84)


def clip(s: str, n: int = 56) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def describe(action: dict, label: str | None) -> str:
    """An action in plain words, as a viewer who has never seen the tool would say it."""
    verb = next(iter(action))
    value = action[verb]
    if verb == "click":
        return f'Clicking "{clip(label or value, 48)}"'
    if verb == "find":
        m = re.search(r"(\d+) times?", label or "")
        n = int(m.group(1)) if m else None
        found = "" if n is None else ": not found" if n == 0 else ": found once" if n == 1 else f": found {n} times"
        return f'Searching the page for "{clip(value, 36)}"{found}'
    if verb == "type":
        return f'Typing "{clip(action.get("text", ""), 30)}"' + (f" into {clip(label, 24)}" if label else "")
    if verb == "select":
        return f'Choosing "{clip(action.get("option", ""), 30)}"' + (f" in {clip(label, 24)}" if label else "")
    if verb == "goto":
        parts = urlsplit(str(value))
        return f"Going to {clip(parts.netloc + parts.path.rstrip('/'), 48)}"
    words = {"back": "Going back", "look": "Looking at a screenshot of the page", "wait": "Waiting for the page"}
    if verb in words:
        return words[verb]
    if verb == "scroll":
        return f"Scrolling {value}" if isinstance(value, str) else "Scrolling"
    if verb == "key":
        return f"Pressing {clip(value, 30)}"
    if verb == "keep":
        return f"Keeping this page: {clip(value, 40)}"
    if verb == "note":
        return f"Noting: {clip(value, 48)}"
    return clip(f"{verb.capitalize()} {value}", 60)


def heading(text: str | None) -> str | None:
    """A page's own name: its first top-level heading, as the page read writes it ('# Title')."""
    m = re.search(r"^# (.+)$", text or "", re.M)
    return clip(m.group(1), 40) if m else None


def timeline(rows: list[dict]) -> dict:
    """Frames, captions and the route, each with the moment it is shown, in seconds of the replay."""
    start = next((r for r in rows if r["trigger"] == "start"), rows[0])
    end = next((r for r in rows if r["trigger"] == "end"), rows[-1])
    t0 = start["ts_ns"]
    sec = lambda r: (r["ts_ns"] - t0) / 1e9  # noqa: E731
    frames, events = [], []
    for r in rows:
        image = r.get("image") or r.get("image_same_as")
        if r["trigger"] in ("observe", "action", "final") and image:
            frames.append((sec(r), image))
        if r["trigger"] == "observe":
            events.append({"t": sec(r), "kind": "read", "text": "Thinking…", "heading": heading(r.get("text"))})
        elif r["trigger"] == "action" and r.get("action"):
            failed = bool(r.get("error"))
            box = None
            if r.get("x") is not None and r.get("w"):
                box = (r["x"] - r["w"] / 2, r["y"] - r["h"] / 2, r["x"] + r["w"] / 2, r["y"] + r["h"] / 2)
            events.append({"t": sec(r), "kind": "action", "verb": next(iter(r["action"])), "failed": failed,
                           "text": describe(r["action"], r.get("label")) + (" (failed)" if failed else ""),
                           "label": r.get("label"), "x": r.get("x"), "y": r.get("y"), "box": box})
    events.sort(key=lambda e: e["t"])
    last = float("-inf")             # each caption at its real moment, or once the one before has been up long enough
    for e in events:
        e["shown"] = last = max(e["t"], last + MIN_SHOW_S)
    end_s = sec(end)
    done_at = max(end_s, last + MIN_SHOW_S)
    pace = [(0.0, 0.0)] + [(e["shown"], e["t"]) for e in events] + [(done_at, end_s)]   # (replay time, run time)
    route, trail = [], []                              # route: (shown, pages so far); a clicked link stands in
    tentative = False                                  # for the page it opens until that page is read
    for e in events:
        if e["kind"] == "read" and e["heading"]:
            if tentative:
                trail.pop()
            if not trail or trail[-1] != e["heading"]:
                trail.append(e["heading"])
            tentative = False
        elif e["kind"] == "action" and e["verb"] == "click" and e["label"] and not e["failed"] and trail:
            if tentative:
                trail.pop()
            trail.append(clip(e["label"], 40))
            tentative = True
        else:
            continue
        route.append((e["shown"], list(trail)))
    return {"frames": sorted(frames), "events": events, "pace": pace, "route": route, "end_s": end_s,
            "length": done_at + HOLD_END_S, "done_at": done_at,
            "clicks": [(e["shown"], e["x"], e["y"]) for e in events if e["kind"] == "action" and e["x"] is not None],
            "mode": (start.get("mode") or {}).get("name", ""), "model": start.get("model", ""),
            "viewport": start.get("viewport") or [1280, 800],
            "done": end.get("done"), "wall_s": end.get("wall_s"), "answer": end.get("answer"), "reason": end.get("reason")}


def cursor_at(t: float, clicks: list[tuple], home: tuple[float, float]) -> tuple[float, float, float]:
    """Cursor x, y and click pulse (0..1, 0 = none) at time t."""
    prev = home
    for ct, x, y in clicks:
        if t < ct - GLIDE_S:
            return prev[0], prev[1], 0.0
        if t < ct:
            k = (t - (ct - GLIDE_S)) / GLIDE_S
            k = k * k * (3 - 2 * k)
            return prev[0] + (x - prev[0]) * k, prev[1] + (y - prev[1]) * k, 0.0
        if t < ct + PULSE_S:
            return x, y, 1 - (t - ct) / PULSE_S
        prev = (x, y)
    return prev[0], prev[1], 0.0


def latest(items: list, t: float, key=lambda item: item[0]):
    """The last item at or before t (items are in time order)."""
    found = None
    for item in items:
        if key(item) > t:
            break
        found = item
    return found


class Replay:
    """Draws the replay's frame for any moment p of the replay (seconds from its start)."""

    def __init__(self, rows: list[dict], folder: Path | str, width: int | None = None, title: str | None = None):
        from PIL import ImageFont
        self.tl = tl = timeline(rows)
        self.folder = Path(folder)
        self.vw, self.vh = tl["viewport"]
        self.width = width or self.vw
        self.scale = self.width / self.vw
        u = self.u = self.width / 1280                     # layout unit: sizes are designed at 1280 px wide
        self.head, self.foot = round(84 * u), round(210 * u)
        self.page_h = round(self.vh * self.scale)
        self.height = self.head + self.page_h + self.foot
        self.height += self.height % 2
        self.fonts = {k: _font(ImageFont, round(s * u), bold) for k, (s, bold) in
                      {"title": (30, True), "clock": (46, True), "caption": (44, True), "route": (30, False),
                       "note": (21, False)}.items()}
        self.title = title or f"Parachute · {tl['mode']} mode · {tl['model']}"
        self.images: dict = {}

    def real(self, p: float) -> float:
        """The run's own time at moment p of the replay, read off the pace between captions."""
        pace = self.tl["pace"]
        for (p0, t0), (p1, t1) in pairwise(pace):
            if p < p1:
                return t0 + (t1 - t0) * (p - p0) / (p1 - p0) if p1 > p0 else t1
        return pace[-1][1]

    def current(self, p: float) -> dict | None:
        return latest(self.tl["events"], p, key=lambda e: e["shown"])

    def caption(self, p: float) -> str:
        tl = self.tl
        if p >= tl["done_at"]:
            wall = tl.get("wall_s") or tl["end_s"]
            if tl.get("done"):
                return f"Done in {wall:.1f} s" + (f": {clip(tl['answer'], 70)}" if tl.get("answer") else "")
            return f"Stopped after {wall:.1f} s" + (f": {clip(tl['reason'], 60)}" if tl.get("reason") else "")
        e = self.current(p)
        return e["text"] if e else "Opening the page…"

    def route(self, p: float) -> list[str]:
        found = latest(self.tl["route"], p)
        return found[1] if found else []

    def x(self, px: float) -> int:
        return round(px * self.scale)

    def y(self, py: float) -> int:
        return self.head + round(py * self.scale)

    def page(self, name: str):
        from PIL import Image
        if name not in self.images:
            im = Image.open(self.folder / name).convert("RGB")
            self.images[name] = im.resize((self.width, self.page_h), Image.Resampling.LANCZOS) if im.width != self.width else im
        return self.images[name]

    def frame(self, p: float):
        from PIL import Image, ImageDraw
        tl, u = self.tl, self.u
        t = self.real(p)
        canvas = Image.new("RGB", (self.width, self.height), BG)
        shot = latest(tl["frames"], t) or (tl["frames"][0] if tl["frames"] else None)
        if shot:
            canvas.paste(self.page(shot[1]), (0, self.head))
        over = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(over)
        done = p >= tl["done_at"]
        e = self.current(p)
        if e and not done and e["kind"] == "action" and e["x"] is not None and p - e["shown"] < HIGHLIGHT_S:
            self._highlight(d, e, 1 - (p - e["shown"]) / HIGHLIGHT_S)
        self._header(d, min(t, tl["end_s"]))
        self._footer(d, p, e, done)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), over).convert("RGB")
        x, y, pulse = cursor_at(p, tl["clicks"], (self.vw * 0.5, self.vh * 0.6))
        _cursor(ImageDraw.Draw(canvas), self.x(x), self.y(y), pulse, u)
        return canvas

    def _highlight(self, d, e, k: float):
        u, a = self.u, int(255 * min(1.0, k * 1.5))
        colour = FAILED if e["failed"] else ACCENT
        if e["box"]:
            x0, y0, x1, y1 = e["box"]
            pad = 4
            box = (self.x(x0) - pad * u, self.y(y0) - pad * u, self.x(x1) + pad * u, self.y(y1) + pad * u)
        else:
            r = 24 * u
            box = (self.x(e["x"]) - r, self.y(e["y"]) - r, self.x(e["x"]) + r, self.y(e["y"]) + r)
        d.rounded_rectangle(box, radius=6 * u, fill=(*colour, int(a * 0.18)), outline=(*colour, a),
                            width=max(1, round(4 * u)))

    def _header(self, d, t: float):
        u, f = self.u, self.fonts
        d.rectangle((0, 0, self.width, self.head), fill=(*BG, 255))
        mid = self.head / 2
        d.text((24 * u, mid), self.title, font=f["title"], fill=TEXT, anchor="lm")
        d.text((self.width - 24 * u, mid), f"{t:.1f} s", font=f["clock"], fill=ACCENT, anchor="rm")

    def _footer(self, d, p: float, e: dict | None, done: bool):
        """Under the page: what the run is doing now, the route so far, and the note on what this is."""
        u, f = self.u, self.fonts
        top = self.head + self.page_h
        d.rectangle((0, top, self.width, self.height), fill=(*BG, 255))
        room = self.width - 48 * u
        text = self.caption(p)
        thinking = not done and (e is None or e["kind"] == "read")
        colour = FAILED if e and not done and e.get("failed") else MUTED if thinking else ACCENT
        d.rounded_rectangle((24 * u, top + 26 * u, 32 * u, top + 82 * u), radius=3 * u, fill=(*colour, 255))
        d.text((48 * u, top + 54 * u), _fit(d, text, f["caption"], room - 24 * u), font=f["caption"],
               fill=TEXT if not thinking else MUTED, anchor="lm")
        trail = self.route(p)
        if trail:
            line = " → ".join(trail)
            while len(trail) > 1 and d.textlength(line, font=f["route"]) > room:   # keep the newest pages
                trail = trail[1:]
                line = "… → " + " → ".join(trail)
            d.text((24 * u, top + 118 * u), _fit(d, line, f["route"], room), font=f["route"], fill=TEXT, anchor="lm")
        for k, line in enumerate(_wrap(d, NOTE, f["note"], room)[:2]):
            d.text((24 * u, top + (160 + 26 * k) * u), line, font=f["note"], fill=MUTED, anchor="lm")


def _fit(d, text: str, font, width: float) -> str:
    while len(text) > 2 and d.textlength(text, font=font) > width:
        text = text[:-2] + "…"
    return text


def _wrap(d, text: str, font, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and d.textlength(trial, font=font) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return [*lines, line] if line else lines


def render(log: str, out: str, speed: float = 1.0, width: int | None = None, fps: int = 12,
           title: str | None = None) -> str:
    """Write the replay of a run's log to out (.webp, .gif or .mp4). The width defaults to the frames' own width."""
    r = Replay(load(log), Path(log).parent, width, title)
    n = int(r.tl["length"] * fps / speed) + 1
    frames = (r.frame(i * speed / fps) for i in range(n))
    return _encode(frames, out, fps, (r.width, r.height))


def _font(ImageFont, size: int, bold: bool = False):
    names = (("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")
             if bold else ("DejaVuSans.ttf", "Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"))
    for name in (*names, "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _cursor(d, x, y, pulse, u: float = 1.0):
    s = max(1.0, 1.4 * u)
    if pulse > 0:
        r = (10 + 22 * (1 - pulse)) * s
        d.ellipse((x - r, y - r, x + r, y + r), outline=ACCENT, width=max(2, round(3 * s)))
    pts = [(0, 0), (0, 18), (4.5, 14), (8, 21), (11, 20), (7.5, 13), (13, 13)]
    d.polygon([(x + px * s, y + py * s) for px, py in pts], fill=(255, 255, 255), outline=(0, 0, 0))


def _encode(frames, out: str, fps: int, size: tuple[int, int]) -> str:
    """Stream frames to ffmpeg when it is installed; without it, Pillow writes .webp and .gif."""
    out_path = Path(out).resolve()
    kind = out_path.suffix.lower()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        if kind not in (".webp", ".gif"):
            raise RuntimeError("ffmpeg is needed for video output; use a .webp or .gif path, or install ffmpeg")
        frames = list(frames)
        extra = {"quality": 80, "method": 4} if kind == ".webp" else {"optimize": True}
        frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=round(1000 / fps), loop=0, **extra)
        return str(out_path)
    w, h = size
    src = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
    codec = {".gif": ["-vf", "split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];"
                              "[b][p]paletteuse=dither=bayer:bayer_scale=4", "-loop", "0"],
             ".webp": ["-c:v", "libwebp_anim", "-quality", "80", "-compression_level", "5", "-loop", "0"]}.get(
        kind, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-movflags", "+faststart"])
    proc = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", *src, *codec, str(out_path)], stdin=subprocess.PIPE)
    pipe = proc.stdin
    assert pipe is not None
    try:
        for f in frames:
            pipe.write(f.tobytes())
    finally:
        pipe.close()
    if proc.wait():
        raise RuntimeError(f"ffmpeg failed writing {out_path}")
    return str(out_path)
