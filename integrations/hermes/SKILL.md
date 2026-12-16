---
name: parachute
description: "Use for a Chrome task that should finish fast and unattended. Runs Parachute."
---

# Parachute: fast Chrome tasks

Parachute does one browser task in a background tab of the Chrome you already drive over CDP, and returns when the task is done. Use it instead of step-by-step browser tools when the task is clear and you only need the result.

## Run

```bash
parachute run "GOAL IN PLAIN WORDS" --start https://example.com --json
```

- It prints one JSON object: `done`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, and `log` (the run's saved frames and page reads).
- `--mode basic|standard|fast|unlimited` trades cost for speed; `fast` is the default. `parachute modes` lists them.
- `--api codex` (default) uses the ChatGPT sign-in Codex already holds. `--api openrouter` needs `OPENROUTER_API_KEY`; `--api chat --base-url URL` reaches any Chat Completions server.
- `--cdp URL` points at Chrome (default `http://127.0.0.1:9222`, or `PARACHUTE_CDP`).
- `--save-dir DIR` (or `PARACHUTE_SAVE_DIR`) is where every frame and page read is kept, in `<DIR>/<YYYY-MM-DD>/`: one `.jsonl` row per read, action and decision, and `.jpg` frames. Point it at the folder your harness keeps browser captures in, in a subfolder of its own.

## Rules

- Give the start URL and say what "done" looks like, e.g. "reply with the price".
- `--no-goto` stops it typing URLs after the start page (games, or sites you want walked by links).
- A run that ends `done: false` or with `error` did not finish: read `log` before retrying.
- Parachute has no pause before paying, sending or deleting: give it only goals you would run unattended, and never put a password in the goal.

## Replay

```bash
parachute replay LOG.jsonl --out run.gif
```

renders the run at 1x speed from its frames and timestamps, with a drawn cursor. It is a rendition, not a screen recording.
