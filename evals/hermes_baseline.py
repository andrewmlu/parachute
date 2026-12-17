"""Baseline: run eval tasks through Hermes Agent's own browser tools and score them like Parachute's runs.

    python evals/hermes_baseline.py --tasks evals/long-tasks.json [--only a,b] [--out evals/results]

Each run is `hermes chat` on the same model with only the browser toolset. Rows go to
<out>/<date>-hermes.jsonl with the same fields `parachute report` reads (mode "hermes").
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

from parachute.evals import check, load_tasks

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
    return (f"Do this task in the agent Chrome, in a new tab of your own (close it when done). Start at {t['start']}. "
            f"{t['goal']} {t.get('hints', '')}{rules} Be as fast as possible. When finished, reply with three lines: "
            "ANSWER: <the answer, or 'done'>, FINAL_URL: <the URL of the page you ended on>, "
            "PAGE: <the first 300 characters of that final page's text>.")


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
        cmd = ["hermes", "chat", "-Q", "--format", "stream-json", "-m", args.model, "--provider", args.provider,
               "--reasoning", "low", "-t", "browser", "-q", prompt(t)]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        wall = time.perf_counter() - t0
        events = [json.loads(line) for line in p.stdout.splitlines() if line.strip().startswith("{")]
        result = next((e for e in events if e.get("type") == "result"), {})
        text = result.get("text", "")
        tok = result.get("tokens", {})
        cached = tok.get("cache_read", 0)
        cost = ((tok.get("input", 0) - cached) * PRICE["input"] + cached * PRICE["cached"]
                + tok.get("output", 0) * PRICE["output"]) / 1e6
        run = SimpleNamespace(answer=field(text, "ANSWER"), final_url=field(text, "FINAL_URL"),
                              final_text=field(text, "PAGE"), gotos=0,
                              error=None if p.returncode == 0 else f"hermes exited {p.returncode}")
        passed, why = check({k: v for k, v in t.get("check", {}).items() if k != "no_goto"}, run)
        row = {"task": t["id"], "mode": "hermes", "model": args.model, "done": p.returncode == 0, "answer": run.answer,
               "final_url": run.final_url, "steps": sum(e.get("type") == "tool_use" for e in events),
               "wall_s": round(wall, 2), "usage": tok, "cost_usd": round(cost, 6), "passed": passed, "why": why,
               "at": datetime.datetime.now().isoformat(), "label": "Hermes browser tools"}
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"{t['id']:16} {'PASS' if passed else 'FAIL'} {wall:6.1f}s {row['steps']:2} tool calls ${cost:.4f} "
              f"{'; '.join(why)[:120]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
