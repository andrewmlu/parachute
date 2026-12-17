"""Keeps every frame and page read a run makes, plus each action and decision, as JPEGs and one JSONL file.

Layout (the same as Hermes Agent's browser captures, so the same tools read both):
    <root>/<YYYY-MM-DD>/<HHMMSS>_<task>.jsonl            one row per capture, action or decision, flushed as written
    <root>/<YYYY-MM-DD>/<HHMMSS>.<mmm>_<host>_<tab8>.jpg frame; an identical frame is not written twice
                                                         (the row's image is null and image_same_as names the earlier)
Rows carry ns timestamps; the replay renders from them. Fields are only ever added, never dropped."""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = 1


def _safe(text: str, limit: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:limit] or "task"


def _iso(ns: int) -> str:
    return datetime.datetime.fromtimestamp(ns / 1e9).astimezone().isoformat(timespec="microseconds")


class Recorder:
    def __init__(self, root: str | Path, task: str, run: str, clock=time.time_ns):
        self.clock = clock
        now = clock()
        day = datetime.datetime.fromtimestamp(now / 1e9)
        self.dir = Path(root).expanduser() / day.strftime("%Y-%m-%d")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / f"{day.strftime('%H%M%S')}_{_safe(task)}.jsonl"
        self.run, self.task, self.seq = run, task, 0
        self.seen: dict[str, str] = {}
        self.seen_text: dict[str, str] = {}
        self.bytes_written = 0
        self._f = self.path.open("a")

    def _write(self, row: dict) -> dict:
        self.seq += 1
        ts = row.pop("ts_ns", None) or self.clock()
        row = {"v": SCHEMA, "ts_ns": ts, "iso": _iso(ts), "run": self.run, "seq": self.seq, "task": self.task,
               "tool": "parachute", **row}
        line = json.dumps(row, ensure_ascii=False) + "\n"
        self._f.write(line)
        self._f.flush()
        self.bytes_written += len(line)
        return row

    def frame(self, jpeg: bytes | None, *, tab: str, url: str, title: str, trigger: str, step: int,
              text: str | None = None, read_text: str | None = None, ts_ns: int | None = None,
              shot_error: str | None = None, text_file: bool = False, **extra) -> dict:
        """Save one frame (once per distinct image) and its page read. With text_file, the page text is also
        written to a .txt file beside it, for a caller that wants the page without reading the log."""
        ts = ts_ns or self.clock()
        image = same = None
        stamp = datetime.datetime.fromtimestamp(ts / 1e9)
        name = f"{stamp.strftime('%H%M%S')}.{stamp.microsecond // 1000:03d}_{_safe(urlparse(url).hostname or 'page', 30)}_{tab[:8]}"
        base, n = name, 1
        while (self.dir / f"{name}.jpg").exists() or (self.dir / f"{name}.txt").exists():   # two in one millisecond
            n += 1
            name = f"{base}-{n}"
        if jpeg:
            digest = hashlib.sha1(jpeg).hexdigest()
            if digest in self.seen:
                same = self.seen[digest]
            else:
                image = name + ".jpg"
                (self.dir / image).write_bytes(jpeg)
                self.bytes_written += len(jpeg)
                self.seen[digest] = image
        row = {"ts_ns": ts, "trigger": trigger, "tab": tab, "url": url, "title": title, "step": step,
               "image": image, "image_same_as": same, "image_bytes": len(jpeg) if jpeg else None,
               "shot_error": shot_error,
               "text_chars": len(text) if text is not None else None, "text": text,
               "text_hash": hashlib.sha1(text.encode()).hexdigest()[:16] if text is not None else None,
               "read_text_chars": len(read_text) if read_text is not None else None, "read_text": read_text,
               "read_ts_ns": ts, "read_iso": _iso(ts), **extra}
        if text_file and text is not None:      # once per distinct page, like the images
            body = f"{title}\n{url}\n\n{text}"
            key = hashlib.sha1(body.encode()).hexdigest()
            if key not in self.seen_text:
                self.seen_text[key] = name + ".txt"
                (self.dir / self.seen_text[key]).write_text(body)
            row["text_file"] = self.seen_text[key]
        return self._write(row)

    def event(self, trigger: str, **fields) -> dict:
        return self._write({"trigger": trigger, **fields})

    def close(self):
        self._f.close()


def load(path: str | Path) -> list[dict]:
    """A run's rows, in order."""
    rows = []
    with Path(path).open() as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows
