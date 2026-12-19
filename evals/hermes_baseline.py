"""Baseline: run eval tasks through Hermes Agent's own browser tools and score them like Parachute's runs.

    python evals/hermes_baseline.py --tasks evals/long-tasks.json [--only a,b] [--out evals/results]

Each run is `hermes chat` on the same model with only the browser toolset. Rows go to
<out>/<date>-hermes.jsonl with the same fields `parachute report` reads (mode "hermes").
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import re
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

from parachute.evals import _json_object, check, load_tasks

PRICE = {"input": 1.0, "cached": 0.05, "output": 5.0}     # $ per million tokens, gpt-6.1-terra (src/parachute/prices.json)


def field(text: str, name: str) -> str:
    m = re.search(rf"{name}:\s*(.*)", text)
    return m.group(1).strip() if m else ""


def prompt(t: dict) -> str:
    rules = ""
    if t.get("read_only"):
        rules = (" Read only: never buy, add to a cart or list, send, post, delete or sign in, and do not open account, "
                 "address or order pages.")
    if t.get("check", {}).get("no_goto"):
        rules += " Reach every page by clicking links; do not type URLs after the start page."
    if t.get("out_file"):
        rules += f" The output file is {t['out_file']}: write it as JSON lines, one object per item."
    return (f"Do this task in the agent Chrome, in a new tab of your own (close it when done). Start at {t['start']}. "
            f"{t['goal']} {t.get('hints', '')}{rules} Be as fast as possible. When finished, reply with three lines: "
            "ANSWER: <the answer, or 'done'>, FINAL_URL: <the URL of the page you ended on>, "
            "PAGE: <the first 300 characters of that final page's text>.")


def run_one(t: dict, model: str = "gpt-6.1-terra", provider: str = "openai-codex", timeout: float = 600) -> dict:
    """One `hermes chat` run of a task, timed from the command to its exit and scored like Parachute's. A task with
    out_file also gets the file toolset and must write that file."""
    toolsets = "browser,file" if t.get("out_file") else "browser"
    cmd = ["hermes", "chat", "-Q", "--format", "stream-json", "-m", model, "--provider", provider,
           "--reasoning", "low", "-t", toolsets, "-q", prompt(t)]
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
        stdout, code = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        stdout, code = (e.stdout or b"").decode(errors="replace"), -9     # bytes, even with text=True
    wall = time.perf_counter() - t0
    events = []
    for line in stdout.splitlines():
        if line.strip().startswith("{"):
            with contextlib.suppress(ValueError):
                events.append(json.loads(line))
    result = next((e for e in events if e.get("type") == "result"), {})
    text = result.get("text", "")
    tok = result.get("tokens", {})
    cached = tok.get("cache_read", 0)
    cost = ((tok.get("input", 0) - cached) * PRICE["input"] + cached * PRICE["cached"]
            + tok.get("output", 0) * PRICE["output"]) / 1e6
    out = Path(t["out_file"]) if t.get("out_file") else None
    lines = out.read_text().splitlines() if out and out.is_file() else []
    saved = sum(1 for line in lines if _json_object(line))
    answer = field(text, "ANSWER")
    error = None if code == 0 else ("timed out" if code == -9 else f"hermes exited {code}")
    run = SimpleNamespace(answer=answer, final_url=field(text, "FINAL_URL"), final_text=field(text, "PAGE"), gotos=0,
                          error=error, status="done" if code == 0 and answer else "failed", handoff=None, downloads=[],
                          saved=saved, out=str(out) if out else None)
    passed, why = check({k: v for k, v in t.get("check", {}).items() if k != "no_goto"}, run)
    return {"task": t["id"], "mode": "hermes", "model": model, "done": code == 0, "status": run.status,
            "answer": run.answer, "final_url": run.final_url, "steps": sum(e.get("type") == "tool_use" for e in events),
            "wall_s": round(wall, 2), "usage": tok, "cost_usd": round(cost, 6), "passed": passed, "why": why,
            "saved": saved if out else None, "out": run.out, "at": datetime.datetime.now().isoformat(),
            "label": "Hermes browser tools"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="evals/long-tasks.json")
    ap.add_argument("--only")
    ap.add_argument("--out", default="evals/results")
    ap.add_argument("--model", default="gpt-6.1-terra")
    ap.add_argument("--provider", default="openai-codex")
    args = ap.parse_args()
    out = Path(args.out) / f"{datetime.date.today().isoformat()}-hermes.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    for t in load_tasks(args.tasks, args.only):
        row = run_one(t, args.model, args.provider)
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"{t['id']:16} {'PASS' if row['passed'] else 'FAIL'} {row['wall_s']:6.1f}s {row['steps']:2} tool calls "
              f"${row['cost_usd']:.4f} {'; '.join(row['why'])[:120]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
