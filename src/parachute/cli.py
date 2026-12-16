"""parachute: run a Chrome task fast, run the evals, or render a replay."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .agent import MODES, Task, run
from .models import APIS

DEFAULT_CDP = os.environ.get("PARACHUTE_CDP", "http://127.0.0.1:9222")
DEFAULT_SAVE = os.environ.get("PARACHUTE_SAVE_DIR", "~/.parachute/captures")


def add_model_args(p: argparse.ArgumentParser):
    p.add_argument("--mode", default="fast", choices=list(MODES), help="throughput mode (default: fast)")
    p.add_argument("--api", default=os.environ.get("PARACHUTE_API", "codex"), choices=list(APIS),
                   help="decision API (default: codex, your ChatGPT sign-in)")
    p.add_argument("--model", default=os.environ.get("PARACHUTE_MODEL", "gpt-6.1-terra"))
    p.add_argument("--base-url", help="API base URL (required for --api chat)")
    p.add_argument("--auth-file", help="Codex auth.json to read the sign-in from (default: $CODEX_HOME/auth.json)")
    p.add_argument("--effort", help="override the mode's reasoning effort (none, low, medium, ...)")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="override any mode setting, e.g. --set text_budget=4000 --set tier=priority (JSON values)")
    p.add_argument("--cdp", default=DEFAULT_CDP, help=f"Chrome DevTools endpoint (default: {DEFAULT_CDP})")
    p.add_argument("--save-dir", default=DEFAULT_SAVE,
                   help="where frames and page reads are kept; 'none' keeps nothing (default: %(default)s)")
    p.add_argument("--max-steps", type=int, default=25)
    p.add_argument("--viewport", default="1280x800", help="tab size, WxH")


def parse_sets(pairs: list[str]) -> dict:
    out = {}
    for pair in pairs:
        key, _, value = pair.partition("=")
        try:
            out[key] = json.loads(value)
        except ValueError:
            out[key] = value
    return out


def common(args) -> dict:
    w, h = (int(v) for v in args.viewport.lower().split("x"))
    return dict(**parse_sets(args.set), mode=args.mode, api=args.api, model=args.model, base_url=args.base_url, auth_file=args.auth_file,
                cdp_url=args.cdp, save_dir=None if args.save_dir == "none" else args.save_dir,
                max_steps=args.max_steps, width=w, height=h, effort=args.effort)


def cmd_run(args) -> int:
    task = Task(goal=args.goal, start=args.start, hints=args.hints or "", id=args.id, no_goto=args.no_goto)
    log = None if args.json else (lambda m: print(m, file=sys.stderr, flush=True))
    result = asyncio.run(run(task, keep_tab=args.keep_tab, log=log, **common(args)))
    out = asdict(result)
    out.pop("final_text")
    if not args.timeline:
        out.pop("timeline")
    if args.json:
        print(json.dumps(out))
    else:
        cost = f"${result.cost_usd:.4f}" if result.cost_usd is not None else "unpriced"
        print(f"{'done' if result.done else 'not done'} in {result.wall_s:.1f}s, {result.steps} steps, {cost} "
              f"API-equivalent")
        if result.answer:
            print(f"answer: {result.answer}")
        if result.error:
            print(f"error: {result.error}")
        if result.log:
            print(f"log: {result.log}")
    return 0 if result.done and not result.error else 1


def cmd_eval(args) -> int:
    from .evals import run_evals
    return run_evals(args, common)


def cmd_replay(args) -> int:
    from .replay import render
    out = render(args.log, args.out, speed=args.speed, width=args.width, fps=args.fps, title=args.title)
    print(out)
    return 0


def cmd_report(args) -> int:
    from .evals import report
    rows = [json.loads(line) for path in args.results for line in Path(path).read_text().splitlines() if line.strip()]
    if args.label is not None:
        rows = [r for r in rows if r.get("label", "") == args.label]
    baseline = json.loads(Path(args.baseline).read_text()) if args.baseline else None
    print(report(rows, baseline))
    return 0


def cmd_modes(args) -> int:
    for name, m in MODES.items():
        print(f"{name:10} {m['about']}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="parachute", description="Parachute: Skydive for the rest of us. Powerful Agentic "
                                "Retrieval And Capture Harness for Ultra-fast Task "
                                "Execution.")
    p.add_argument("--version", action="version", version=f"parachute {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="do one task in a new background tab")
    r.add_argument("goal", help="what to do, in plain words")
    r.add_argument("--start", help="URL to open first")
    r.add_argument("--hints", help="tips for the model")
    r.add_argument("--id", default="task", help="label for the saved log")
    r.add_argument("--no-goto", action="store_true", help="forbid typing URLs after the start page")
    r.add_argument("--keep-tab", action="store_true", help="leave the tab open at the end")
    r.add_argument("--json", action="store_true", help="print the result as one JSON object")
    r.add_argument("--timeline", action="store_true", help="include the step timeline in the result")
    add_model_args(r)
    r.set_defaults(func=cmd_run)

    e = sub.add_parser("eval", help="run the eval tasks and score success, time and cost")
    e.add_argument("--tasks", default="evals/tasks.json")
    e.add_argument("--only", help="comma-separated task ids")
    e.add_argument("--modes", default="basic,standard,fast,unlimited")
    e.add_argument("--repeat", type=int, default=1)
    e.add_argument("--out", default="evals/results", help="folder for the results JSONL")
    e.add_argument("--label", default="", help="tag for these rows, e.g. the setting under test")
    add_model_args(e)
    e.set_defaults(func=cmd_eval)

    v = sub.add_parser("replay", help="render a run's saved frames at 1x speed with a drawn cursor")
    v.add_argument("log", help="the run's .jsonl")
    v.add_argument("--out", default="replay.gif", help="output .gif or .mp4")
    v.add_argument("--speed", type=float, default=1.0)
    v.add_argument("--width", type=int, default=800)
    v.add_argument("--fps", type=int, default=12)
    v.add_argument("--title", default=None)
    v.set_defaults(func=cmd_replay)

    rp = sub.add_parser("report", help="markdown tables of speed, success and cost from eval results")
    rp.add_argument("results", nargs="+", help="eval results .jsonl files")
    rp.add_argument("--baseline", help="baseline JSON to compare against, e.g. evals/baseline-hermes.json")
    rp.add_argument("--label", default="", help="only rows with this label ('' = unlabelled rows)")
    rp.set_defaults(func=cmd_report)

    m = sub.add_parser("modes", help="list the throughput modes")
    m.set_defaults(func=cmd_modes)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
