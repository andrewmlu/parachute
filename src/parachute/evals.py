"""Evals: run fixed tasks in each mode, score success from the end state, and record time and cost per run."""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import statistics
import sys
import time
from dataclasses import asdict
from pathlib import Path

from .agent import Result, Task, run

RUN_ARGS = {"mode", "api", "model", "base_url", "auth_file", "cdp_url", "save_dir", "max_steps", "width", "height"}


def check(spec: dict, result: Result) -> tuple[bool, list[str]]:
    """Apply a task's check to a run's end state. Returns (passed, reasons it failed)."""
    failures = []
    answer = (result.answer or "").lower()
    for want in spec.get("answer_contains", []):
        if want.lower() not in answer:
            failures.append(f"answer lacks {want!r}")
    if spec.get("url_matches") and not re.search(spec["url_matches"], result.final_url):
        failures.append(f"final URL {result.final_url} doesn't match {spec['url_matches']}")
    page = result.final_text.lower()
    for want in spec.get("page_contains", []):
        if want.lower() not in page:
            failures.append(f"page lacks {want!r}")
    if spec.get("no_goto") and result.gotos:
        failures.append(f"typed {result.gotos} URL(s)")
    if result.error:
        failures.append(result.error)
    return not failures, failures


def load_tasks(path: str, only: str | None = None) -> list[dict]:
    tasks = json.loads(Path(path).read_text())["tasks"]
    if only:
        keep = set(only.split(","))
        tasks = [t for t in tasks if t["id"] in keep]
    return tasks


def summarize(rows: list[dict]) -> str:
    """A table of median wall time, success rate and mean cost by task and mode."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        mode = r["mode"] + (f" [{r['label']}]" if r.get("label") else "")
        groups.setdefault((r["task"], mode), []).append(r)
    lines = ["| task | mode | runs | success | median wall s | median steps | mean cost $ |",
             "|---|---|---|---|---|---|---|"]
    for (task, mode), rs in sorted(groups.items()):
        ok = sum(r["passed"] for r in rs)
        costs = [r["cost_usd"] for r in rs if r["cost_usd"] is not None]
        lines.append(f"| {task} | {mode} | {len(rs)} | {ok}/{len(rs)} | {statistics.median(r['wall_s'] for r in rs):.1f} "
                     f"| {statistics.median(r['steps'] for r in rs):g} | "
                     f"{(sum(costs) / len(costs)) if costs else float('nan'):.4f} |")
    return "\n".join(lines)


def run_evals(args, common) -> int:
    tasks = load_tasks(args.tasks, args.only)
    modes = args.modes.split(",")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{datetime.date.today().isoformat()}.jsonl"
    total = len(tasks) * len(modes) * args.repeat
    rows, done, t_start = [], 0, time.time()
    settings = common(args)
    for _ in range(args.repeat):
        for t in tasks:
            for mode in modes:
                task = Task(goal=t["goal"], start=t.get("start"), hints=t.get("hints", ""), id=t["id"],
                            no_goto=t.get("check", {}).get("no_goto", False))
                result = asyncio.run(run(task, **{**settings, "mode": mode}))
                passed, why = check(t.get("check", {}), result)
                row = {**asdict(result), "passed": passed, "why": why, "at": datetime.datetime.now().isoformat(),
                       "overrides": {k: v for k, v in settings.items() if k not in RUN_ARGS and v is not None},
                       "api": settings["api"], "label": args.label}
                row.pop("final_text")
                if row.get("log"):                 # the capture log by its <day>/<file> name, no machine paths
                    row["log"] = "/".join(Path(row["log"]).parts[-2:])
                with out.open("a") as f:
                    f.write(json.dumps(row) + "\n")
                rows.append(row)
                done += 1
                eta = (time.time() - t_start) / done * (total - done)
                print(f"[{done}/{total} {done * 100 // total}% eta {eta:.0f}s] {t['id']:12} {mode:9} "
                      f"{'PASS' if passed else 'FAIL'} {result.wall_s:6.1f}s {result.steps:2} steps "
                      f"${result.cost_usd or 0:.4f} {'; '.join(why)[:120]}", file=sys.stderr, flush=True)
    print(summarize(rows))
    print(f"\n{len(rows)} runs, {sum(r['passed'] for r in rows)} passed, {time.time() - t_start:.0f}s; rows in {out}")
    return 0 if all(r["passed"] for r in rows) else 1


# Skydive has no per-token price: it draws on a ChatGPT plan's allowance. Per hour of agent time that comes to about
# $4.62 at Default speed and $42.74 at Fastest (plan price / weekly hours OpenAI publishes; checked 2026-12-16).
SKYDIVE_PER_HOUR = {"Default": 4.62, "Fastest": 42.74}


def report(rows: list[dict], baseline: dict | None = None) -> str:
    """Markdown: per mode, the total of each task's median time, success, cost per run and per hour of running,
    the speedup over a baseline and the cost ratio to Skydive; then the per-task table."""
    from .agent import MODES
    modes = sorted(dict.fromkeys(r["mode"] for r in rows), key=lambda m: list(MODES).index(m) if m in MODES else 99)
    tasks = sorted({r["task"] for r in rows})
    med = lambda rs, k: statistics.median(r[k] for r in rs)  # noqa: E731
    lines = ["| mode | runs | success | sum of median s | speedup | vs basic | mean $ / run | $ / hour running | "
             "vs Skydive Default | vs Skydive Fastest |", "|---|---|---|---|---|---|---|---|---|---|"]
    totals = {m: sum(med([r for r in rows if r["mode"] == m and r["task"] == t], "wall_s") for t in tasks
                     if any(r["mode"] == m and r["task"] == t for r in rows)) for m in modes}
    if baseline:
        baseline = {k: v for k, v in baseline.items() if isinstance(v, dict)}
        b_sum = sum(baseline[t]["wall_s"] for t in tasks if t in baseline)
        b_cost = [baseline[t]["cost_usd"] for t in tasks if t in baseline]
        b_hour = sum(b_cost) / b_sum * 3600
        checked = [baseline[t].get("passed", True) for t in tasks if t in baseline]
        b_ok = f"{sum(v is True for v in checked)}/{sum(v is not None for v in checked)}"
        b_vs_basic = f"{totals['basic'] / b_sum:.1f}×" if "basic" in totals else ""
        if None in checked:
            b_ok += f" (+{checked.count(None)} unchecked)"
        lines.append(f"| Hermes browser tools (baseline) | {len(b_cost)} | {b_ok} "
                     f"| {b_sum:.1f} | 1.0× | {b_vs_basic} | {sum(b_cost) / len(b_cost):.4f} | {b_hour:.2f} | "
                     f"{SKYDIVE_PER_HOUR['Default'] / b_hour:.1f}× cheaper | {SKYDIVE_PER_HOUR['Fastest'] / b_hour:.0f}× cheaper |")
    for m in modes:
        rs = [r for r in rows if r["mode"] == m]
        total = totals[m]
        vs_basic = f"{totals['basic'] / total:.1f}×" if "basic" in totals else ""
        costs = [r["cost_usd"] for r in rs if r["cost_usd"] is not None]
        per_hour = sum(costs) / sum(r["wall_s"] for r in rs) * 3600
        speed = f"{b_sum / total:.1f}×" if baseline else ""
        lines.append(f"| {m} | {len(rs)} | {sum(r['passed'] for r in rs)}/{len(rs)} | {total:.1f} | {speed} | {vs_basic} | "
                     f"{sum(costs) / len(costs):.4f} | {per_hour:.2f} | {SKYDIVE_PER_HOUR['Default'] / per_hour:.1f}× cheaper | "
                     f"{SKYDIVE_PER_HOUR['Fastest'] / per_hour:.0f}× cheaper |")
    lines += ["", "| task | mode | runs | success | median s | min–max s | median steps | mean $ |", "|---|---|---|---|---|---|---|---|"]
    for t in tasks:
        if baseline and t in baseline:
            b = baseline[t]
            ok = {True: "1/1", False: "0/1", None: "unchecked"}[b.get("passed", True)]
            lines.append(f"| {t} | Hermes baseline | 1 | {ok} | {b['wall_s']:.1f} | – | {b['turns']} turns | {b['cost_usd']:.4f} |")
        for m in modes:
            rs = [r for r in rows if r["mode"] == m and r["task"] == t]
            if not rs:
                continue
            costs = [r["cost_usd"] for r in rs if r["cost_usd"] is not None]
            walls = [r["wall_s"] for r in rs]
            lines.append(f"| {t} | {m} | {len(rs)} | {sum(r['passed'] for r in rs)}/{len(rs)} | {med(rs, 'wall_s'):.1f} | "
                         f"{min(walls):.1f}–{max(walls):.1f} | {med(rs, 'steps'):g} | {sum(costs) / len(costs):.4f} |")
    return "\n".join(lines)
