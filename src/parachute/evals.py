"""Evals: run fixed tasks in each mode, score success from the end state, and record time and cost per run."""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import statistics
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from .agent import Result, Task, run

RUN_ARGS = {"mode", "api", "model", "base_url", "auth_file", "cdp_url", "save_dir", "max_steps", "width", "height"}



def no_machine_paths(row: dict) -> dict:
    """Name saved files by <day>/<file> in a result row, so rows can be committed without this machine's paths."""
    short = lambda p: "/".join(Path(p).parts[-2:]) if p else p  # noqa: E731
    for k in ("log", "image", "page_text", "out"):
        if k in row:
            row[k] = short(row[k])
    if row.get("downloads"):
        row["downloads"] = [{**d, "path": short(d.get("path")), "folder": None} for d in row["downloads"]]
    for k in ("pages", "key_pages"):
        row[k] = [{**p, "image": short(p.get("image")), "text": short(p.get("text"))} for p in row.get(k) or []]
    # Anything else under the working folder, such as an upload's file, by its path from there.
    return json.loads(json.dumps(row).replace(json.dumps(str(Path.cwd()) + "/")[1:-1], ""))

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
    for gone in spec.get("page_not_contains", []):
        if gone.lower() in page:
            failures.append(f"page shows {gone!r}")
    if spec.get("status_is") and result.status != spec["status_is"]:
        failures.append(f"status {result.status}, not {spec['status_is']}")
    if spec.get("handoff_has") and spec["handoff_has"] not in (result.handoff or {}):
        failures.append(f"hand-off lacks {spec['handoff_has']!r}")
    if "downloads_min" in spec:          # completed, and the file is where the result says
        got = [d for d in result.downloads if d.get("state") == "completed" and d.get("path")
               and Path(d["path"]).is_file()]
        if len(got) < spec["downloads_min"]:
            failures.append(f"{len(got)} downloads found, not {spec['downloads_min']}")
    if "saved_min" in spec:              # counted, and as many JSON lines in the file
        lines = Path(result.out).read_text().splitlines() if result.out and Path(result.out).is_file() else []
        valid = sum(1 for line in lines if _json_object(line))
        if min(result.saved, valid) < spec["saved_min"]:
            failures.append(f"{result.saved} saved, {valid} in the file, not {spec['saved_min']}")
    if spec.get("no_goto") and result.gotos:
        failures.append(f"typed {result.gotos} URL(s)")
    if result.error:
        failures.append(result.error)
    return not failures, failures


def _json_object(line: str) -> bool:
    try:
        return isinstance(json.loads(line), dict)
    except ValueError:
        return False


def task_of(t: dict, save_dir: str | None) -> Task:
    """An eval task as a run's Task. An output file goes under the save dir (or a temp folder), named for this run, so
    runs never share one and nothing is written into the repo."""
    out = None
    if t.get("out"):
        stamp = datetime.datetime.now().strftime("%H%M%S%f")
        folder = Path(save_dir).expanduser() if save_dir else Path(tempfile.gettempdir()) / "parachute"
        out = str(folder / datetime.date.today().isoformat() / f"{t['id']}-{stamp}-{Path(t['out']).name}")
    return Task(goal=t["goal"], start=t.get("start"), hints=t.get("hints", ""), id=t["id"],
                no_goto=t.get("check", {}).get("no_goto", False), read_only=t.get("read_only", True),
                approve=list(t.get("approve", [])), gate=t.get("gate", False), files=list(t.get("files", [])), out=out)


async def close_tab(cdp_url: str, tab: str):
    """Close a tab a hand-off left open, so an eval leaves no tabs behind."""
    from .cdp import CDP
    cdp = await CDP.connect(cdp_url)
    try:
        await cdp.send("Target.closeTarget", {"targetId": tab})
    finally:
        await cdp.close()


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
                result = asyncio.run(run(task_of(t, settings.get("save_dir")), **{**settings, "mode": mode}))
                if result.tab:
                    asyncio.run(close_tab(settings["cdp_url"], result.tab))
                passed, why = check(t.get("check", {}), result)
                row = {**asdict(result), "passed": passed, "why": why, "at": datetime.datetime.now().isoformat(),
                       "overrides": {k: v for k, v in settings.items() if k not in RUN_ARGS and v is not None},
                       "api": settings["api"], "label": args.label}
                row.pop("final_text")
                row = no_machine_paths(row)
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


# Skydive, at API-equivalent prices: OpenAI's rate card meters it at 50 credits a minute at Default and 500 at Fastest.
# A credit is about $0.04, derived (OpenAI prints no dollar price per credit): GPT-6.1 Terra's credit rates (25 / 1.25 /
# 125 per million tokens) are its API prices ($1.00 / $0.05 / $5.00) at exactly $0.04 a credit. Checked 2026-12-16.
CREDIT_USD = 0.04
SKYDIVE_PER_HOUR = {"Default": 50 * 60 * CREDIT_USD, "Fastest": 500 * 60 * CREDIT_USD}    # $120 and $1,200


def report(rows: list[dict], baseline: dict | None = None) -> str:
    """Markdown: per mode, the total of each task's median time, success, cost per run and per hour of running,
    the speedup over a baseline and how many times more Skydive costs per hour (both at API-equivalent prices);
    then the per-task table."""
    from .agent import MODES
    modes = sorted(dict.fromkeys(r["mode"] for r in rows), key=lambda m: list(MODES).index(m) if m in MODES else 99)
    tasks = sorted({r["task"] for r in rows})
    med = lambda rs, k: statistics.median(r[k] for r in rs)  # noqa: E731
    lines = ["| mode | runs | success | sum of median s | speedup | vs basic | mean $ / run | $ / hour running | "
             "Skydive Default costs | Skydive Fastest costs |", "|---|---|---|---|---|---|---|---|---|---|"]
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
                     f"about {SKYDIVE_PER_HOUR['Default'] / b_hour:.0f}× more | about {SKYDIVE_PER_HOUR['Fastest'] / b_hour:,.0f}× more |")
    for m in modes:
        rs = [r for r in rows if r["mode"] == m]
        total = totals[m]
        vs_basic = f"{totals['basic'] / total:.1f}×" if "basic" in totals else ""
        costs = [r["cost_usd"] for r in rs if r["cost_usd"] is not None]
        per_hour = sum(costs) / sum(r["wall_s"] for r in rs) * 3600
        speed = f"{b_sum / total:.1f}×" if baseline else ""
        lines.append(f"| {m} | {len(rs)} | {sum(r['passed'] for r in rs)}/{len(rs)} | {total:.1f} | {speed} | {vs_basic} | "
                     f"{sum(costs) / len(costs):.4f} | {per_hour:.2f} | about {SKYDIVE_PER_HOUR['Default'] / per_hour:.0f}× more | "
                     f"about {SKYDIVE_PER_HOUR['Fastest'] / per_hour:,.0f}× more |")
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
