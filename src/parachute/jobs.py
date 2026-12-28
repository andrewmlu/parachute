"""Runs in the background, for agents: start one and get a handle, then ask its status, steer or stop it, wait for it,
see its page or resume it.

Each run has a folder under runs_dir(): job.json (what to run), progress.json (where it is, rewritten at every
page read), steer.jsonl (messages for the run, read at its next step), result.json (what happened) and output.log. The run's process holds an exclusive lock on the folder's
`lock` file for as long as it lives, so waiting is blocking on that lock (no polling), and a run whose lock is free
but has no result died without finishing.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from .agent import Result, Task, cost_usd, run
from .locks import LOCK_EX, LOCK_NB, LOCK_SH, flock
from .models import Usage

TASK_FIELDS = ("goal", "start", "hints", "id", "no_goto", "read_only", "approve", "gate", "files", "out")
# Exit codes, for run, wait and the job process alike.
EXIT = {"done": 0, "failed": 1, "max_steps": 1, "timeout": 3, "over_budget": 3, "stopped": 3, "error": 4, "running": 5,
        "died": 4, "handoff": 6}


def runs_dir() -> Path:
    return Path(os.environ.get("PARACHUTE_RUNS", "~/.parachute/runs")).expanduser()


def task_from(obj: dict) -> Task:
    if not obj.get("goal"):
        raise ValueError("a task needs a goal")
    obj = {**obj, **{k: [obj[k]] for k in ("approve", "files") if isinstance(obj.get(k), str)}}   # one, as a list
    return Task(**{k: obj[k] for k in TASK_FIELDS if k in obj})


def result_dict(result: Result, timeline: bool = False) -> dict:
    out = asdict(result)
    out.pop("final_text")
    if not timeline:
        out.pop("timeline")
    return out


def write_json(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)                 # readers never see half a file


def record(task: dict, options: dict, resumed_from: str | None = None) -> tuple[str, Path, int]:
    """A run's folder, with its job written and its lock held (the descriptor is returned): what start makes for a
    run in another process, and run for one in this process, so either can be resumed, waited for or looked at."""
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = runs_dir() / run_id
    d.mkdir(parents=True)
    write_json(d / "job.json", {"id": run_id, "task": task, "options": options, "resumed_from": resumed_from,
                                "started": time.time()})
    lock = os.open(d / "lock", os.O_CREAT | os.O_RDWR)
    flock(lock, LOCK_EX)
    return run_id, d, lock


def start(task: dict, options: dict, resumed_from: str | None = None) -> dict:
    """Start a run in its own process and return its handle at once."""
    # Keep the lock held while the child starts: POSIX inherits this descriptor; Windows opens it after the handshake.
    run_id, d, lock = record(task, options, resumed_from)
    lock_arg = str(lock)
    is_windows = os.name == "nt"
    with open(d / "output.log", "w") as log:
        popen_kwargs = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": log}
        if is_windows:
            lock_arg = "windows"
            popen_kwargs["close_fds"] = True
        else:
            popen_kwargs["pass_fds"] = (lock,)
            popen_kwargs["start_new_session"] = True
        p = subprocess.Popen([sys.executable, "-m", "parachute.jobs", str(d), lock_arg], **popen_kwargs)
    if is_windows:
        opened = d / ".lock-opened"
        ready = d / ".lock-ready"
        deadline = time.monotonic() + 5
        while not opened.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        os.close(lock)
        while not ready.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        opened.unlink(missing_ok=True)
        ready.unlink(missing_ok=True)
    else:
        os.close(lock)
    return {"id": run_id, "dir": str(d), "pid": p.pid, "status": "running"}


def folder(run_id: str) -> Path:
    d = runs_dir() / run_id
    if not (d / "job.json").exists():
        raise FileNotFoundError(f"no run {run_id!r} in {runs_dir()}")
    return d


def lock_free(d: Path) -> bool:
    fd = os.open(d / "lock", os.O_RDWR)
    try:
        flock(fd, LOCK_SH | LOCK_NB)   # shared: a waiter never looks like a live run
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def status(run_id: str) -> dict:
    d = folder(run_id)
    job = json.loads((d / "job.json").read_text())
    if (d / "result.json").exists():
        return {"id": run_id, "goal": job["task"]["goal"], **json.loads((d / "result.json").read_text())}
    progress = json.loads((d / "progress.json").read_text()) if (d / "progress.json").exists() else {}
    state = "died" if lock_free(d) else "running"
    out = {"id": run_id, "status": state, "goal": job["task"]["goal"], "progress": progress,
           "elapsed_s": round(time.time() - job["started"], 1) if job.get("started") else None,
           "cost_usd": cost_usd(job["options"].get("model", "gpt-6.1-terra"), Usage(**progress.get("usage", {})),
                                job["options"].get("tier"))}
    if state == "died":
        out["reason"] = f"the run's process ended without a result; see {d / 'output.log'}"
    return out


def wait(run_id: str, timeout: float | None = None) -> dict:
    """Block until the run ends (or timeout seconds pass) and return its status."""
    d = folder(run_id)
    if not (d / "result.json").exists():
        def hold():
            fd = os.open(d / "lock", os.O_RDWR)
            flock(fd, LOCK_SH)    # a waiter that timed out may get this later; shared, it blocks no one
            os.close(fd)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        t.join(timeout)
    return status(run_id)


def resume(run_id: str, options: dict | None = None, approve: list[str] | None = None) -> dict:
    """Start a new run that carries on from where this one got to: its steps so far, in the tab it left open (after a
    hand-off) or else from its last page in a new tab. approve gives the new run the caller's approvals; those the
    first run had are not carried over, used or not."""
    d = folder(run_id)
    job = json.loads((d / "job.json").read_text())
    progress = json.loads((d / "progress.json").read_text()) if (d / "progress.json").exists() else {}
    left_open = status(run_id).get("tab")
    task = {**job["task"], "start": None if left_open else progress.get("url") or job["task"].get("start")}
    task.pop("approve", None)
    if approve:
        task["approve"] = list(approve)
    opts = {**job["options"], **(options or {}), "history": progress.get("history", []),
            "notes": progress.get("notes", []), **({"tab": left_open} if left_open else {})}
    return start(task, opts, resumed_from=run_id)


def steer(run_id: str, say: str | None = None, stop: str | None = None):
    """Give a running run a correction or hint, read at its next step, or tell it to stop there."""
    d = folder(run_id)
    if status(run_id)["status"] != "running":
        raise ValueError(f"run {run_id} is not running")
    with (d / "steer.jsonl").open("a") as f:
        f.write(json.dumps({"stop": stop or "stopped by request"} if stop is not None else {"say": say}) + "\n")


def inbox(d: Path):
    """For the run's own process: each call returns the messages steer() wrote since the last call."""
    seen = 0

    def read() -> list[dict]:
        nonlocal seen
        path = d / "steer.jsonl"
        if not path.exists():
            return []
        lines = path.read_text().splitlines()
        new, seen = lines[seen:], len(lines)
        return [json.loads(line) for line in new if line.strip()]
    return read


async def page(run_id: str, save_dir: str, step: int | None = None) -> dict:
    """The page a run is on or stopped on: read it now and take a full-page screenshot, if its tab is open; else
    what was saved when it ended. With step, the page the run read at that step, as saved then (or fresh, if the tab
    is still on it)."""
    from .browser import Tab
    from .capture import Recorder
    from .cdp import CDP
    out = status(run_id)
    job = json.loads((folder(run_id) / "job.json").read_text())
    target = out.get("tab") or ((out.get("progress") or {}).get("tab") if out["status"] == "running" else None)
    saved = None
    if step is not None:
        pages = out.get("pages") or (out.get("progress") or {}).get("pages") or []
        saved = next((p for p in reversed(pages) if p["step"] <= step), None)   # the page it was on at that step
        if saved is None:
            raise ValueError(f"run {run_id} saved no page at step {step}")
    if not target:
        return {"id": run_id, "status": out["status"], **saved} if saved else \
            {k: out.get(k) for k in ("id", "status", "final_url", "image", "page_text")}
    cdp = await CDP.connect(job["options"].get("cdp_url", "http://127.0.0.1:9222"))
    try:
        tab = await Tab.attach(cdp, target, job["options"].get("width", 1280), job["options"].get("height", 800))
        obs = await tab.observe()
        if saved and obs.url != saved["url"]:      # the tab has moved on: what was saved at that step
            tab.detach()
            await cdp.send("Target.detachFromTarget", {"sessionId": tab.session})
            return {"id": run_id, "status": out["status"], **saved}
        rec = Recorder(save_dir, f"page_{run_id}", run_id)
        row = rec.frame(await tab.screenshot(full_page=True), tab=target, url=obs.url, title=obs.title,
                        trigger="page", step=0, text=obs.text, text_file=True)
        rec.close()
        tab.detach()
        await cdp.send("Target.detachFromTarget", {"sessionId": tab.session})
    finally:
        await cdp.close()
    return {"id": run_id, "status": out["status"], "tab": target, "url": obs.url, "title": obs.title,
            "image": str(rec.dir / (row["image"] or row["image_same_as"])), "page_text": str(rec.dir / row["text_file"])}


def listing(limit: int = 20) -> list[dict]:
    dirs = sorted((p for p in runs_dir().glob("*/job.json")), reverse=True)[:limit]
    return [{k: v for k, v in status(p.parent.name).items() if k in ("id", "status", "goal", "task", "answer",
                                                                      "reason", "wall_s", "elapsed_s", "cost_usd")}
            for p in dirs]


def main(d: str, lock_arg: str) -> int:
    """The run's own process: run the job, keep progress.json current, write result.json, then let the lock go."""
    folder_ = Path(d)
    if os.name == "nt":
        lock_fd = os.open(folder_ / "lock", os.O_RDWR)
        (folder_ / ".lock-opened").touch()
        flock(lock_fd, LOCK_EX)
        (folder_ / ".lock-ready").touch()
    else:
        lock_fd = int(lock_arg)
    job = json.loads((folder_ / "job.json").read_text())
    opts = dict(job["options"])
    timeline = opts.pop("timeline", False)
    try:
        result = asyncio.run(run(task_from(job["task"]), progress=lambda p: write_json(folder_ / "progress.json", p),
                                 log=lambda m: print(m, flush=True), inbox=inbox(folder_), **opts))
        out = result_dict(result, timeline)
    except Exception as e:  # a run that can't even start still leaves a result to read
        out = {"status": "error", "reason": f"{type(e).__name__}: {e}"[:500], "done": False}
    write_json(folder_ / "result.json", {**out, "resumed_from": job.get("resumed_from")})
    os.close(lock_fd)
    return EXIT.get(out["status"], 4)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
