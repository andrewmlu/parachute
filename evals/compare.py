"""Parachute fast against Hermes's browser tools on the tasks in evals/compare.json, and the table of the two.

    python evals/compare.py [--only a,b] [--repeat 3] [--sides parachute,hermes] [--label after] [--checks FILE]
    python evals/compare.py --report evals/results/compare/2026-12-18.jsonl [--label after]

Each run is a command, timed from its start to its exit on both sides: `parachute run --json` in fast mode, and
`hermes chat` with the browser toolset (and the file toolset when the task writes a file). The sides take turns, task
by task, so both meet the same sites at the same time of day. Both are scored by the same check on their end state.

Rows go to evals/results/compare/<date>.jsonl. A signed_in task reads the caller's accounts: its public row keeps only
the time, pass, steps and cost, and the whole row, with addresses and order numbers scrubbed, goes to
evals/results/private/compare-<date>.jsonl (a private path).
--checks overlays extra checks by task id (for a signed-in task, what the answer must hold), from a private file.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hermes_baseline import run_one as hermes_run

from parachute.evals import _json_object, check, close_tab, load_tasks, no_machine_paths

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ("task", "side", "label", "at", "wall_s", "run_wall_s", "passed", "status", "steps", "cost_usd", "usage",
          "saved", "signed_in")


def parachute_run(t: dict, save_dir: str, cdp: str, timeout: float) -> dict:
    """One `parachute run` of a task in fast mode, timed from the command to its exit."""
    task = {k: t[k] for k in ("id", "goal", "start", "approve", "gate", "out") if k in t}
    if t.get("out_file"):
        task["out"] = t["out_file"]
    cmd = [sys.executable, "-m", "parachute.cli", "run", "--task", "-", "--json", "--mode", "fast", "--save-dir",
           save_dir, "--cdp", cdp, "--timeout", str(timeout)]
    t0 = time.perf_counter()
    p = subprocess.run(cmd, input=json.dumps(task), capture_output=True, text=True, timeout=timeout + 60)
    wall = time.perf_counter() - t0
    lines = [line for line in p.stdout.splitlines() if line.startswith("{")]
    r = json.loads(lines[-1]) if lines else {"status": "error", "reason": p.stderr[-300:]}
    if r.get("tab"):                      # a hand-off leaves its tab open; the comparison closes what it opened
        asyncio.run(close_tab(cdp, r["tab"]))
    page = Path(r["page_text"]).read_text() if r.get("page_text") and Path(r["page_text"]).is_file() else ""
    out = Path(r["out"]) if r.get("out") else None
    valid = sum(1 for line in out.read_text().splitlines() if _json_object(line)) if out and out.is_file() else 0
    run = SimpleNamespace(answer=r.get("answer"), final_url=r.get("final_url", ""), final_text=page, gotos=r.get("gotos", 0),
                          error=r.get("error") or (None if lines else f"no result: {p.stderr[-200:]}"),
                          status=r.get("status"), handoff=r.get("handoff"), downloads=r.get("downloads") or [],
                          saved=min(r.get("saved") or 0, valid), out=r.get("out"))
    passed, why = check(t.get("check", {}), run)
    return {**r, "wall_s": round(wall, 2), "run_wall_s": r.get("wall_s"), "passed": passed, "why": why,
            "saved": run.saved if out else None, "at": datetime.datetime.now().isoformat()}


def scrub(row: dict) -> dict:
    """A signed-in row without account details: addresses lose their query (session, customer and order ids ride
    there) and order numbers are masked, in every field."""
    text = re.sub(r"(https?://[^\s\"\\?#]*)[?#][^\s\"\\]*", r"\1", json.dumps(row, ensure_ascii=False))
    return json.loads(re.sub(r"\b\d{3}-\d{7}-\d{7}\b", "###-#######-#######", text))


def write(row: dict, t: dict, label: str, day: str):
    row = {**row, "task": t["id"], "side": row.get("side"), "label": label, "signed_in": bool(t.get("signed_in"))}
    pub = ROOT / "evals/results/compare" / f"{day}.jsonl"
    pub.parent.mkdir(parents=True, exist_ok=True)
    if t.get("signed_in"):
        private = ROOT / "evals/results/private" / f"compare-{day}.jsonl"
        private.parent.mkdir(parents=True, exist_ok=True)
        with private.open("a") as f:
            f.write(json.dumps(scrub(no_machine_paths(dict(row))), ensure_ascii=False) + "\n")
        row = {k: row.get(k) for k in PUBLIC}
    else:
        row.pop("final_text", None)
        row = no_machine_paths(row)
    with pub.open("a") as f:
        f.write(json.dumps(row) + "\n")


def run(args) -> int:
    tasks = load_tasks(args.tasks, args.only)
    overlay = json.loads(Path(args.checks).read_text()) if args.checks else {}
    sides = args.sides.split(",")
    day = datetime.date.today().isoformat()
    plan = [(t, side) for _ in range(args.repeat) for t in tasks for side in sides
            if not (side == "hermes" and (t.get("parachute_only") or t.get("hermes_fixed")))]
    t_start = time.time()
    for k, (t, side) in enumerate(plan, 1):
        t = {**t, "check": {**t.get("check", {}), **overlay.get(t["id"], {})}}
        if t.get("out"):
            stamp = datetime.datetime.now().strftime("%H%M%S%f")
            folder = Path(args.save_dir).expanduser() / day / "compare"
            folder.mkdir(parents=True, exist_ok=True)
            t["out_file"] = str(folder / f"{t['id']}-{side}-{stamp}-{t['out']}")
        if side == "parachute":
            row = {**parachute_run(t, args.save_dir, args.cdp, args.timeout), "side": "parachute"}
        else:
            row = {**hermes_run(t, args.model, timeout=args.timeout), "side": "hermes"}
        write(row, t, args.label, day)
        eta = (time.time() - t_start) / k * (len(plan) - k)
        print(f"[{k}/{len(plan)} {k * 100 // len(plan)}% eta {eta:.0f}s] {t['id']:15} {side:9} "
              f"{'PASS' if row['passed'] else 'FAIL'} {row['wall_s']:6.1f}s {row.get('steps', 0):3} steps "
              f"${row.get('cost_usd') or 0:.4f} {'; '.join(row['why'])[:100]}", file=sys.stderr, flush=True)
    print(report([json.loads(line) for line in (ROOT / "evals/results/compare" / f"{day}.jsonl").read_text().splitlines()],
                 load_tasks(args.tasks), args.label))
    print(f"\n{len(plan)} runs in {time.time() - t_start:.0f}s", file=sys.stderr)
    return 0


def report(rows: list[dict], tasks: list[dict], label: str | None = None) -> str:
    """Markdown: per task, each side's median command time, its spread, passes, median steps and mean cost, and
    whether Parachute's median is at or under Hermes's with at least as many passes. With a label, Parachute's rows
    are that label's only; Hermes's rows are all of the same day's."""
    med = lambda rs, k: statistics.median(r[k] for r in rs)  # noqa: E731
    lines = ["| task | Parachute fast s (min–max) | pass | steps | $ | Hermes s (min–max) | pass | tool calls | $ | "
             "verdict |", "|---|---|---|---|---|---|---|---|---|---|"]
    wins = 0
    timed = 0
    for t in tasks:
        p = [r for r in rows if r["task"] == t["id"] and r["side"] == "parachute" and (label is None or r["label"] == label)]
        h = [r for r in rows if r["task"] == t["id"] and r["side"] == "hermes"]
        if not p:
            continue
        cell = lambda rs: (f"{med(rs, 'wall_s'):.1f} ({min(r['wall_s'] for r in rs):.1f}–"  # noqa: E731
                           f"{max(r['wall_s'] for r in rs):.1f})", f"{sum(r['passed'] for r in rs)}/{len(rs)}",
                           f"{med(rs, 'steps'):g}", f"{statistics.mean(r['cost_usd'] or 0 for r in rs):.4f}")
        pc = cell(p)
        if t.get("parachute_only"):
            lines.append(f"| {t['id']} | {' | '.join(pc)} | – | – | – | – | capability only, not timed against Hermes |")
            continue
        if h:
            hc, h_med, h_rate, fixed = cell(h), med(h, "wall_s"), sum(r["passed"] for r in h) / len(h), ""
        elif t.get("hermes_fixed"):
            f = t["hermes_fixed"]
            hc = (f"{f['wall_s']:.1f}", "1/1", f"{f['steps']}", f"{f['cost_usd']:.4f}")
            h_med, h_rate, fixed = f["wall_s"], float(f["passed"]), f" (Hermes {f['why']})"
        else:
            lines.append(f"| {t['id']} | {' | '.join(pc)} | – | – | – | – | no Hermes runs |")
            continue
        ok = med(p, "wall_s") <= h_med and sum(r["passed"] for r in p) / len(p) >= h_rate   # pass counts, as rates
        timed += 1
        wins += ok
        verdict = "at least as fast" if ok else (f"{med(p, 'wall_s') - h_med:+.1f} s slower" if med(p, "wall_s") > h_med
                                                 else "fewer passes")
        lines.append(f"| {t['id']} | {' | '.join(pc)} | {' | '.join(hc)} | {verdict}{fixed} |")
    lines.append(f"\nParachute at or under Hermes's median with as many passes on {wins} of {timed} timed tasks. Times run "
                 "from the command to its exit, start-up included, on both sides.")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tasks", default=str(ROOT / "evals/compare.json"))
    ap.add_argument("--only", help="comma-separated task ids")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--sides", default="parachute,hermes")
    ap.add_argument("--label", default="")
    ap.add_argument("--checks", help="JSON of extra checks by task id, e.g. a private file for signed-in answers")
    ap.add_argument("--model", default="gpt-6.1-terra")
    ap.add_argument("--timeout", type=float, default=300, help="seconds a run may take")
    ap.add_argument("--save-dir", default=os.environ.get("PARACHUTE_SAVE_DIR", "~/.parachute/captures"))
    ap.add_argument("--cdp", default=os.environ.get("PARACHUTE_CDP", "http://127.0.0.1:9222"))
    ap.add_argument("--report", nargs="+", metavar="ROWS", help="only render the table from these rows files")
    args = ap.parse_args()
    if args.report:
        rows = [json.loads(line) for f in args.report for line in Path(f).read_text().splitlines() if line.strip()]
        print(report(rows, load_tasks(args.tasks, args.only), args.label if args.label else None))
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
