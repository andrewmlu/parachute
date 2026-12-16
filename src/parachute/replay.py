"""Render a run at 1x speed from its saved frames and timestamps, with a drawn cursor.

Not a screen recording: the tab runs in the background, so there is no video of it. Each frame on screen is the
newest screenshot taken at or before that moment of the run; the cursor glides to each recorded click point and
pulses when it clicks. The disclaimer is drawn on every frame."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from .capture import load

DISCLAIMER = "Rendition at 1x speed rebuilt from the run's timestamps and screenshots; the cursor is drawn."
GLIDE_S = 0.35          # the cursor moves to a click point over this long before the click
PULSE_S = 0.3
HOLD_END_S = 2.5        # the last frame stays up this long, with the result


def timeline(rows: list[dict]) -> dict:
    """Frames, clicks and status captions as (seconds from start, ...) from a run's rows."""
    start = next((r for r in rows if r["trigger"] == "start"), rows[0])
    t0 = start["ts_ns"]
    sec = lambda r: (r["ts_ns"] - t0) / 1e9  # noqa: E731
    frames, clicks, captions = [], [], []
    last_image = None
    for r in rows:
        if r["trigger"] in ("observe", "action", "final") and (r.get("image") or r.get("image_same_as")):
            last_image = r.get("image") or r.get("image_same_as")
            frames.append((sec(r), last_image))
        if r["trigger"] == "observe":
            captions.append((sec(r), "reading the page, deciding"))
        if r["trigger"] == "action":
            if r.get("x") is not None:
                clicks.append((sec(r), r["x"], r["y"]))
            if r.get("action"):
                captions.append((sec(r), describe(r["action"])))
    end = next((r for r in rows if r["trigger"] == "end"), rows[-1])
    return {"frames": sorted(frames), "clicks": clicks, "captions": sorted(captions), "end_s": sec(end),
            "goal": start.get("goal", ""), "mode": (start.get("mode") or {}).get("name", ""),
            "model": start.get("model", ""), "viewport": start.get("viewport") or [1280, 800],
            "done": end.get("done"), "wall_s": end.get("wall_s")}


def describe(action: dict) -> str:
    verb = next(iter(action))
    value = action[verb]
    if verb == "type":
        return f'type "{action.get("text", "")}"'
    return f"{verb} {value!r}" if not isinstance(value, bool) else verb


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


def latest(items: list[tuple], t: float):
    found = None
    for item in items:
        if item[0] <= t:
            found = item
        else:
            break
    return found


def render(log: str, out: str, speed: float = 1.0, width: int = 800, fps: int = 12, title: str | None = None) -> str:
    from PIL import Image, ImageDraw, ImageFont

    rows = load(log)
    tl = timeline(rows)
    folder = Path(log).parent
    vw, vh = tl["viewport"]
    scale = width / vw
    page_h = int(vh * scale)
    bar = 34
    height = page_h + 2 * bar
    height += height % 2
    font = _font(ImageFont, 15)
    small = _font(ImageFont, 12)
    images: dict[str, Image.Image] = {}

    def frame_image(name):
        if name not in images:
            images[name] = Image.open(folder / name).convert("RGB").resize((width, page_h))
        return images[name]

    head = title or f"Parachute · {tl['mode']} mode · {tl['model']}"
    total = tl["end_s"] + HOLD_END_S
    n = int(total * fps / speed) + 1
    frames = []
    for i in range(n):
        t = i * speed / fps
        canvas = Image.new("RGB", (width, height), (18, 18, 20))
        current = latest(tl["frames"], t) or (tl["frames"][0] if tl["frames"] else None)
        if current:
            canvas.paste(frame_image(current[1]), (0, bar))
        d = ImageDraw.Draw(canvas)
        d.text((10, 9), head, font=font, fill=(235, 235, 235))
        clock = min(t, tl["end_s"])
        d.text((width - 80, 9), f"{clock:5.1f} s", font=font, fill=(255, 210, 90))
        cap = latest(tl["captions"], t)
        if t >= tl["end_s"]:
            status = f"done in {tl['wall_s']:.1f} s" if tl.get("done") and tl.get("wall_s") else "finished"
        else:
            status = cap[1] if cap else "starting"
        d.text((10, bar + page_h + 4), status[:90], font=small, fill=(255, 210, 90))
        d.text((10, bar + page_h + 19), DISCLAIMER, font=small, fill=(170, 170, 170))
        x, y, pulse = cursor_at(t, tl["clicks"], (vw * 0.5, vh * 0.6))
        _cursor(d, x * scale, bar + y * scale, pulse)
        frames.append(canvas)
    return _encode(frames, out, fps)


def _font(ImageFont, size):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _cursor(d, x, y, pulse):
    if pulse > 0:
        r = 8 + 18 * (1 - pulse)
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 210, 90), width=3)
    pts = [(x, y), (x, y + 18), (x + 4.5, y + 14), (x + 8, y + 21), (x + 11, y + 20), (x + 7.5, y + 13), (x + 13, y + 13)]
    d.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0))


def _encode(frames, out: str, fps: int) -> str:
    out_path = Path(out).resolve()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        if out_path.suffix != ".gif":
            raise RuntimeError("ffmpeg is needed for video output; use a .gif path or install ffmpeg")
        frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0,
                       optimize=True)
        return str(out_path)
    with tempfile.TemporaryDirectory() as tmp:
        raw = io.BytesIO()
        for f in frames:
            raw.write(f.tobytes())
        w, h = frames[0].size
        src = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
        if out_path.suffix == ".gif":
            vf = "split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"
            args = [ffmpeg, "-y", "-loglevel", "error", *src, "-vf", vf, "-loop", "0", str(out_path)]
        else:
            args = [ffmpeg, "-y", "-loglevel", "error", *src, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "28",
                    "-movflags", "+faststart", str(out_path)]
        subprocess.run(args, input=raw.getvalue(), check=True, cwd=tmp)
    return str(out_path)
