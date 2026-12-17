"""Run Parachute on BU Bench V2 tasks and score each run with the benchmark's own findings judge.

BU Bench V2 (https://github.com/browser-use/benchmark) keeps its tasks encrypted so their text stays out of crawlers
and training data, and asks that decrypted tasks and rubrics are never published. This script decrypts them in memory
from your own clone, and writes only task ids, scores, times and costs to its output; the judge's findings, which
quote the rubric, stay in the local --evidence folder.

    git clone https://github.com/browser-use/benchmark ~/bu-bench    # then install its dependencies (uv sync)
    <that venv>/bin/python evals/bubench.py --bench ~/bu-bench --ids evals/bubench-split.json:tuned --out evals/results/bubench

The judge is the benchmark's (evaluation.judge_trace with findings_judge.py), called here through the Codex sign-in:
the same prompt, rubric, screenshot selection and scoring code, with only the transport changed (a JSON schema on
the Responses API instead of the SDK's structured output).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import datetime
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx

from parachute.agent import Task, run
from parachute.capture import load
from parachute.models import Decider, Reply, Usage


class CodexJudge:
    """The judge model behind the benchmark's `llm.ainvoke(messages, output_format=schema)` call."""

    def __init__(self, model: str, effort: str):
        self.model, self.reasoning_effort, self.max_completion_tokens = model, effort, 32768
        self.base_url = "https://chatgpt.com/backend-api/codex"
        self.decider = Decider(api="codex", model=model, json_mode=False)
        self.decider.client = httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10))
        self.usage = Usage()

    async def ainvoke(self, messages, output_format):
        instructions = "\n\n".join(m.content if isinstance(m.content, str) else
                                   "\n".join(p.text for p in m.content if hasattr(p, "text"))
                                   for m in messages if m.role == "system")
        content = []
        for m in messages:
            if m.role == "system":
                continue
            for p in ([m.content] if isinstance(m.content, str) else m.content):
                if isinstance(p, str):
                    content.append({"type": "input_text", "text": p})
                elif hasattr(p, "image_url"):
                    content.append({"type": "input_image", "image_url": p.image_url.url})
                else:
                    content.append({"type": "input_text", "text": p.text})
        body = {"model": self.model, "instructions": instructions, "stream": True, "store": False,
                "input": [{"role": "user", "content": content}], "reasoning": {"effort": self.reasoning_effort},
                "text": {"format": {"type": "json_schema", "name": "judgement", "strict": False,
                                    "schema": output_format.model_json_schema()}}}
        reply = Reply()
        for attempt in (1, 2, 3):
            try:
                async for _ in self.decider._attempt("/responses", body, reply, time.perf_counter()):
                    pass
                break
            except Exception:
                if attempt == 3:
                    raise
                reply = Reply()
                await asyncio.sleep(10 * attempt)
        self.usage.add(reply.usage)
        return SimpleNamespace(completion=output_format.model_validate_json(reply.text), stop_reason="stop")


def trace_from_log(log: str, answer: str | None) -> dict:
    """What the judge sees: the final answer, each step (the page text the agent was shown, its reply and its
    actions), and the frames in order, each mapped to its step."""
    rows = load(log)
    folder = Path(log).parent
    steps: dict[int, list[str]] = {}
    shots, shot_steps = [], []
    for r in rows:
        n = int(r.get("step") or 0)
        if r["trigger"] == "observe":
            steps.setdefault(n, []).append(f"Observed {r.get('title')} — {r.get('url')}\n"
                                           f"Shown to the agent:\n{r.get('read_text') or r.get('text') or ''}")
        elif r["trigger"] == "decision":
            steps.setdefault(n, []).append(f"Agent reply: {r.get('text') or r.get('reply') or ''}")
        elif r["trigger"] == "action" and r.get("action"):
            line = f"Action: {json.dumps(r['action'], ensure_ascii=False)}"
            if r.get("label"):
                line += f" -> {r['label']}"
            if r.get("error"):
                line += f" (failed: {r['error']})"
            steps.setdefault(n, []).append(line)
        if r.get("image"):
            shots.append(base64.b64encode((folder / r["image"]).read_bytes()).decode())
            shot_steps.append(max(n, 1))
    ordered = [steps[k] for k in sorted(steps)]
    return {"final_result": answer or "", "agent_steps": ["\n".join(s) for s in ordered],
            "screenshots_b64": shots, "screenshot_steps": shot_steps, "screenshot_timing": "before",
            "output_files_text": "", "evidence_notes": []}


def ids_from(spec: str) -> list[str]:
    path, _, part = spec.partition(":")
    data = json.loads(Path(path).read_text())
    return data[part] if part else data


def parse() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Run Parachute on BU Bench V2 tasks and score them with its judge.")
    ap.add_argument("--bench", required=True, help="your clone of browser-use/benchmark")
    ap.add_argument("--ids", required=True, help="JSON list of task ids, or FILE:KEY for one list in a JSON object")
    ap.add_argument("--out", default="evals/results/bubench")
    ap.add_argument("--evidence", default=None, help="local folder for the judge's findings (never commit it)")
    ap.add_argument("--label", default="")
    ap.add_argument("--mode", default="fast")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--save-dir", default="~/.parachute/captures")
    ap.add_argument("--max-steps", type=int, default=50)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--pause", type=float, default=5, help="seconds between tasks, to go easy on live sites")
    ap.add_argument("--parallel", type=int, default=1, help="tasks run at once, each in its own tab")
    ap.add_argument("--judge-model", default="gpt-5.6-luna")
    ap.add_argument("--judge-effort", default="xhigh")
    args = ap.parse_args()
    args.save_dir = str(Path(args.save_dir).expanduser())
    sys.path.insert(0, str(Path(args.bench).expanduser().resolve()))
    return args


async def main(args: argparse.Namespace) -> int:
    from evaluation import judge_config, judge_trace, load_tasks  # the benchmark's own code, from your clone

    tasks = {t["task_id"]: t for t in load_tasks()}
    judge = CodexJudge(args.judge_model, args.judge_effort)
    out = Path(args.out) / f"{datetime.date.today().isoformat()}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    config = judge_config("BU_Bench_V2", judge)
    gate = asyncio.Semaphore(args.parallel)

    async def one(k: int, task_id: str):
        task = tasks[task_id]
        async with gate:      # runs share the gate; judging the last run overlaps the next one
            await asyncio.sleep(k % args.parallel * args.pause)
            result = await run(Task(goal=task["confirmed_task"], id=task_id.replace("-", "_")), mode=args.mode,
                               cdp_url=args.cdp, save_dir=args.save_dir, max_steps=args.max_steps,
                               timeout_s=args.timeout)
            await asyncio.sleep(args.pause)
        row = {"task_id": task_id, "label": args.label, "mode": args.mode, "status": result.status,
               "wall_s": result.wall_s, "steps": result.steps, "cost_usd": result.cost_usd,
               "log": "/".join(Path(result.log).parts[-2:]) if result.log else None,
               "at": datetime.datetime.now().isoformat(timespec="seconds"), "judge": config["model"],
               "judge_effort": args.judge_effort}
        try:
            trace = trace_from_log(result.log or "", result.answer or result.reason)
            evidence = Path(args.evidence) / task_id / args.label if args.evidence else None
            scoring = await judge_trace(task, trace, judge, artifact_dir=evidence)
            row.update(score=scoring.get("score"), raw_score=scoring.get("raw_score"),
                       reward_hacking=scoring.get("reward_hacking_suspected"), canary_leak=scoring.get("canary_leak"))
        except Exception as e:  # a judge failure is recorded, not scored as zero
            row.update(score=None, judge_error=f"{type(e).__name__}: {str(e)[:200]}")
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"[{k + 1}] {task_id} {result.status:9} {result.wall_s:6.1f}s {result.steps:2} steps "
              f"${result.cost_usd or 0:.4f} score {row.get('score')}", flush=True)
    await asyncio.gather(*(one(k, t) for k, t in enumerate(ids_from(args.ids))))
    await judge.decider.aclose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(parse())))
