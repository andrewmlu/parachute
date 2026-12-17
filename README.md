# Parachute 🪂

**Skydive for the rest of us.**

[![ci](https://github.com/andrewmlu/parachute/actions/workflows/ci.yml/badge.svg)](https://github.com/andrewmlu/parachute/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Powerful agentic retrieval and capture harness for ultra-fast task execution. Parachute does a browser task in a background Chrome tab: it reads the page as text, asks a model for a plan, and acts on each step as the plan streams in. An agent calls it as one command and gets the answer back as JSON. It is inspired by [OpenAI Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and [Freefall](https://github.com/walidboulanouar/freefall).

![Parachute playing a real Wikispeedruns round, Kamehameha I to Mahjong, in 16.8 seconds from the start click to the finish](docs/demo.gif)

*A real [Wikispeedruns](https://wikispeedruns.com) round with GPT-6.1 Terra: 16.8 s from the click that starts the round to the finish page, drawn from the run's saved screenshots. The video plays at the run's real speed and the clock is the run's real time. The bottom line shows each step as it happens ("Thinking…" while the model reads the page).*

## What it is for

Parachute is for tasks an agent would otherwise do by clicking through a browser one tool call at a time: look something up across a few pages, read a value off a site, fill in a multi-step form, check what a page says now. You give it a goal and a start page, it works in a tab of a Chrome you already have running, and it returns the answer, the page it ended on and a picture of that page. It is built to run unattended, from a terminal or from another agent, and several runs can go at once.

It is not a scraper for thousands of pages, it does not get past bot checks or sign-in walls, and it drives Chrome and Chromium only.

## Install

You need Python 3.11 or later and Chrome or Chromium.

```bash
uv tool install git+https://github.com/andrewmlu/parachute
# or
pip install git+https://github.com/andrewmlu/parachute
```

## First run

Parachute drives a Chrome that listens on a debugging port. Start one with a profile of its own, so it never touches your everyday browser, and sign that profile in only where you want Parachute to act:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"   # macOS
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"                                                 # Linux
```

`parachute doctor` checks Chrome and the model sign-in without calling the model:

```
$ parachute doctor
ok    Chrome at http://127.0.0.1:9222: Chrome/160.0.8195.19
ok    codex sign-in found for gpt-6.1-terra (not called: doctor spends nothing)
```

If either is missing, it says what to run instead. Then a first task:

```
$ parachute run "Open the Mystery category and find the price of 'Sharp Objects'." --start https://books.toscrape.com/
[task] step 1: click "Mystery" [first token 1.1s]
[task] done in 2.2s, 1 steps, $0.0019 API-equivalent
  answer: Sharp Objects costs £47.82.
```

The cost is what the tokens would cost at the model's API prices, whichever way you pay for them.

## Commands

Examples below are from real runs, with long paths shortened to `…` and long JSON trimmed.

### run

`run` does a task now and prints the answer. Add `--json` for one result object a program can read:

```
$ parachute run "What is the population of Lisbon, according to its Wikipedia article?" --start https://en.wikipedia.org/wiki/Lisbon --json
{"status": "done", "answer": "According to [Wikipedia](https://en.wikipedia.org/wiki/Lisbon), Lisbon’s estimated population was **658,236 in 2025**, within its administrative limits.",
 "final_url": "https://en.wikipedia.org/wiki/Lisbon", "steps": 2, "wall_s": 4.991, "cost_usd": 0.004643,
 "image": "…/2026-12-16/181650.562_en.wikipedia.org_8CF419F7.jpg", "page_text": "…/181647.534_en.wikipedia.org_8CF419F7.txt",
 "key_pages": [{"step": 1, "title": "Lisbon - Wikipedia", "why": "Lisbon Wikipedia article, including its 2025 population figures", …}], …}
```

Useful options: `--mode` (below), `--timeout 120` and `--max-cost 0.10` to bound a run, `--max-steps`, `--keep-tab` to leave the tab open, and `--task FILE` (or `--task -` for stdin) to run several tasks given as JSON lines, each in its own tab.

### start, status, steer, wait, stop, resume, runs

`start` runs a task in the background and prints its id at once:

```
$ parachute start "List the title and price of every book on the first page of the Travel category, one per line." --start https://books.toscrape.com/
{"id": "20261216-181652-88efdc", "dir": "…/runs/20261216-181652-88efdc", "pid": 32075, "status": "running"}

$ parachute status 20261216-181652-88efdc
20261216-181652-88efdc  running  4s  $0.0018  List the title and price of every book on the first page of the Travel category, one per line.
  page: Travel | Books to Scrape - Sandbox (https://books.toscrape.com/catalogue/category/books/travel_2/index.html)
  1. click "Travel" → Travel | Books to Scrape - Sandbox (https://books.toscrape.com/catalogue/category/books/travel_2/index.html)
```

`steer` changes the task while it runs; the run reads it at its next step. `wait` blocks until the run ends, without polling, and prints the result:

```
$ parachute steer 20261216-181652-88efdc "Only the three cheapest books, with their prices."
$ parachute wait 20261216-181652-88efdc
{"status": "done", "wall_s": 15.275, "answer": "The Road to Little Dribbling: Adventures of an American in Britain (Notes From a Small Island #2) — £23.21\n1,000 Places to See Before You Die — £26.08\nThe Great Railway Bazaar — £30.54", …}
```

The rest:

```bash
parachute status ID --follow     # print again each time the run moves, until it ends; --json for a program
parachute stop ID                # end the run at its next step (status stopped)
parachute resume ID              # carry on from its steps so far, in the tab a hand-off left open
parachute runs                   # recent runs, newest first, and which are still running
```

### Pages and key pages

Every page a run reads is saved, as a screenshot and as text. The result lists them under `pages`. The model can mark the pages that hold what was asked for, and those come back as `key_pages`, each with a full-page screenshot and a line saying why. `image` is a full-page screenshot of where the run ended, so a total at the bottom of the page is in it.

`page` gets any of them:

```
$ parachute page 20261216-181652-88efdc --step 1
id: 20261216-181652-88efdc
status: done
step: 1
title: All products | Books to Scrape - Sandbox
url: https://books.toscrape.com/
image: …/2026-12-16/181652.435_books.toscrape.com_B79E2D86.jpg
text: …/2026-12-16/181652.435_books.toscrape.com_B79E2D86.txt
```

Without `--step`, `page ID` takes a fresh full-page screenshot of the page the run is on, if its tab is still open.

### replay

`replay` turns a run's saved screenshots and timestamps into a GIF, WebP or MP4 like the one above. It needs Pillow, which the `replay` extra installs (`uv tool install "parachute-cli[replay] @ git+https://github.com/andrewmlu/parachute"`), and ffmpeg for MP4.

```bash
parachute replay …/2026-12-16/134730_wikispeedruns.jsonl --start-at click --end-at /finish --out demo.gif
```

The replay plays at the run's real speed, ten frames a second, and its clock ticks from 0.0 to the run's final time like a stopwatch. Actions the model sent together share one caption.

`--start-at` begins the replay at the first action it names, with the clock at 0.0 there (a verb such as `click`, or part of the action's label), and `--end-at` ends it at the first later action or page it names (part of a URL works too). For a game round, `--start-at click --end-at /finish` shows only the time from the start click to the finish page.

Each run's log is the `log` field of its result.

## Modes

Each mode trades cost for speed. Times are the sum of the median times over four short tasks (a Wikipedia route, a form, a shop lookup and a Wikipedia search), three runs of each task per mode, all 12 passed in every mode. The first row is [Hermes Agent](https://github.com/NousResearch/hermes-agent)'s own browser tools on the same model, one run per task.

| Mode | What the model reads | Actions per model call | Time | Cost per run | Cost per hour running |
|---|---|---|---|---|---|
| Hermes browser tools | | one | 100.1 s | $0.0112 | $1.60 |
| `basic` | a screenshot every turn; clicks by pixel | one | 56.2 s | $0.0108 | $2.80 |
| `standard` | 12,000 characters of page text, a screenshot on request | every action on the current page | 24.2 s | $0.0073 | $4.31 |
| `fast` (default) | 3,000 characters around the visible part, plus `find` for the rest | a whole plan, run as it streams | 17.1 s | $0.0031 | $2.46 |
| `unlimited` | the whole page, at priority prices | a whole plan, run as it streams | 16.2 s | $0.0507 | $46.56 |

`parachute modes` lists them, and `--set key=value` overrides any setting in [`modes.json`](src/parachute/modes.json) for one run.

## Read-only by default

Parachute does not stop to ask before an irreversible step. So runs are read-only unless you say otherwise: a click on a control labelled buy, add to cart, pay, send, post, delete, follow or sign in is refused, and the model is told why. Pass `--no-read-only`, or `"read_only": false` in a task, when the goal is to press such a button, such as submitting a form. The guard reads labels only: pressing Enter in a field, or a button with no readable label, still goes through.

Page dialogs are closed as they open, and confirm and prompt dialogs are cancelled, so a dialog never approves anything. A password a password manager has filled reads as `(filled)`, so its value never reaches the model or the saved page text.

## Models and sign-in

| Decision API | `--api` | Credential | Run live |
|---|---|---|---|
| ChatGPT sign-in through the Codex endpoint | `codex` (default) | the sign-in Codex keeps in `~/.codex/auth.json`, read and never written | yes, every number here |
| OpenAI API | `openai` | `OPENAI_API_KEY` | no; request format unit-tested |
| OpenRouter | `openrouter` | `OPENROUTER_API_KEY` | no; request format unit-tested |
| Any Chat Completions server (vLLM, Ollama, Gemini's OpenAI endpoint) | `chat --base-url URL` | `PARACHUTE_API_KEY` | no; request format unit-tested |

The default model is `gpt-6.1-terra`; choose another with `--model`. The prices behind the cost figures are in [`prices.json`](src/parachute/prices.json). The page text, and a screenshot when one is used, go to the API you chose and nowhere else; there is no telemetry.

## From an agent

Any agent that can run a shell command can use Parachute: Claude Code, Codex, Hermes Agent. For Hermes, copy [`integrations/hermes/SKILL.md`](integrations/hermes/SKILL.md) into your skills folder. For the others, a prompt like this works:

> Install Parachute with `uv tool install git+https://github.com/andrewmlu/parachute`, read its README, then use `parachute run "<goal>" --start <url> --json` for any browser task I give you, instead of clicking step by step.

The JSON result has `status`, `reason`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, `notes`, `log`, `image`, `page_text`, `tab` (set when the tab was left open), `pages` and `key_pages`. The exit code follows the status:

| Exit code | Status |
|---|---|
| 0 | `done` |
| 1 | `failed` (the model gave up; `reason` says why) or `max_steps` |
| 2 | bad arguments |
| 3 | `timeout`, `over_budget` or `stopped` |
| 4 | `error`, including setup problems: no Chrome, no sign-in, a used-up usage limit |
| 5 | still running (from `wait --timeout`) |
| 6 | `handoff`: a plugin stopped the run for a person's step and left the tab open |

## How it works

```mermaid
flowchart TB
  AGENT["Your agent or terminal<br/>parachute run GOAL --start URL"]
  MODEL["Decision API<br/>Codex sign-in, OpenAI, OpenRouter or any Chat Completions server"]
  subgraph local["parachute process, on your computer"]
    LOOP["Runner<br/>asks once per page it has not seen"]
    PARSE["Stream parser<br/>releases each action when its JSON object closes"]
    REC["Recorder<br/>reads, frames, actions and decisions with ns timestamps"]
  end
  subgraph chrome["Chrome, one background tab over the DevTools protocol"]
    READ["Page read<br/>visible text in order, with links, buttons and fields numbered"]
    INPUT["Real input<br/>mouse and key events that wait for page loads"]
  end
  RESULT["Result<br/>status, answer, final URL, pages, seconds, cost"]
  DISK[("Capture folder<br/>day / run.jsonl, .jpg frames, page text")]

  AGENT -->|"goal, start URL, mode"| LOOP
  LOOP <-->|"page text and numbered elements in about 10 ms"| READ
  LOOP -->|"task, notes, steps so far, page text, and a screenshot only when needed"| MODEL
  MODEL -->|"a JSON list of actions, streamed"| PARSE
  PARSE -->|"click 'Italy', click 'Leonardo da Vinci', each as it arrives"| INPUT
  INPUT -.->|"if a step fails, read the new page"| LOOP
  LOOP --> REC --> DISK
  LOOP -->|"--json"| RESULT
```

Most of the time in a browser agent goes to model calls, so Parachute makes as few as it can. It reads the page as text in about 10 ms instead of sending a screenshot, asks for the whole plan at once, and starts each action the moment that action's JSON closes in the streamed reply, while the model is still writing the rest. Outside basic mode it waits on browser events rather than fixed sleeps, and `find` lets the model look for text anywhere on a long page without another read. [docs/how-it-works.md](docs/how-it-works.md) shows where the seconds go in one run.

## Results

All on 16 December 2026 with GPT-6.1 Terra through the Codex sign-in. Success is checked from the end state (the answer, the final URL or the page), never from what the model says about itself. [BENCHMARKS.md](BENCHMARKS.md) has every table and how to rerun it.

Short tasks: the modes table above.

Long tasks: fifteen read-only tasks across GOV.UK forms, paginated lists, a shop, chains of three to seven Wikipedia articles, the Python docs, MDN and GitHub. Eight were used to tune Parachute and seven were held aside until the end. Times are sums of medians.

| | Hermes browser tools | Parachute fast |
|---|---|---|
| Tuned, 8 tasks | 8/8, 215.5 s, $0.0160 a run | 16/16 (two runs each), 101.4 s, $0.0092 a run |
| Held aside, 7 tasks | 7/7, 184.0 s, $0.0157 a run | 7/7, 77.4 s, $0.0083 a run |

The Wikispeedruns round in the demo: ten fast-mode runs all reached Mahjong, in 18.5 to 30.6 s (median 26.8 s), depending mostly on the route the model chose.

Skydive's speed has not been measured, so these results make no speed comparison with it. On cost, OpenAI's [rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) meters Skydive at 50 credits a minute at Default and 500 at Fastest. OpenAI prints no dollar value for a credit; about $0.04 is derived from Terra's credit rates ([ChatGPT pricing](https://learn.chatgpt.com/docs/pricing)), which equal its [API prices](https://developers.openai.com/api/docs/pricing) at exactly $0.04 a credit. That puts Skydive at about $120 an hour at Default and $1,200 an hour at Fastest, against $2.46 an hour for Parachute fast on the short tasks, with both priced from API rates.

## Limits

- No pause before an irreversible step. The read-only default refuses risky clicks by their label only.
- Bot checks and sign-in walls end a run with status `failed`; Parachute does not get around them.
- Clicking by link text can pick the wrong link when two links share words: one long-task run took 66 s because of it.
- Chrome and Chromium only, over the DevTools protocol.
- Only the Codex sign-in has been run live; the other APIs are tested offline.

## More

- [docs/usage.md](docs/usage.md): the same material at more length, with batch tasks and captures.
- [docs/how-it-works.md](docs/how-it-works.md): the loop, and where the seconds go.
- [BENCHMARKS.md](BENCHMARKS.md): every eval, the run counts, and how to rerun them.
- [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md). MIT licence.
