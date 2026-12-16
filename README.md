# Parachute 🪂

**Skydive for the rest of us.**

[![ci](https://github.com/andrewmlu/parachute/actions/workflows/ci.yml/badge.svg)](https://github.com/andrewmlu/parachute/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Powerful Agentic Retrieval And Capture Harness for Ultra-fast Task Execution. Parachute does a browser task from start to finish in a background Chrome tab. It reads the page, asks a model for a plan (usually in one call), clicks and types each step as the plan streams in, and saves every page it saw. Your agent runs it as one command and gets the answer back as JSON.

![Parachute playing the real Wikipedia game on Wikispeedruns, Kamehameha I to Mahjong, in 28.5 seconds](docs/demo.gif)

*The real Wikipedia game: the [Wikispeedruns](https://wikispeedruns.com) prompt of the day, Kamehameha I to Mahjong by article links only, played in fast mode with GPT-6.1 Terra and the [tips in the task](evals/tasks.json). It took 28.5 s from opening the round to the finish screen, and the site's own clock read 18.2 s and 4 links: Kamehameha I → Hawaiʻi (island) → History of Hawaii → China → Mahjong. This is a rendition at 1x speed, rebuilt from the run's timestamps and screenshots, with a drawn cursor. It is not a screen recording, because the tab runs in the background.*

## Speed and cost

These numbers come from four fixed tasks, three runs per mode, with GPT-6.1 Terra on a ChatGPT sign-in and the same Chrome for every run. The [raw runs](evals/results) and [full tables](BENCHMARKS.md) are in the repo.

| | Pizza → Mona Lisa, median | Four tasks, sum of medians | Faster than basic | Success | Cost per run | Cost per minute of running |
|---|---|---|---|---|---|---|
| Parachute basic (ordinary computer use) | 82.0 s | 123.8 s | 1× | 12/12 | $0.0124 | $0.024 |
| Parachute standard | 13.5 s | 28.6 s | 4.3× | 12/12 | $0.0085 | $0.068 |
| **Parachute fast** (default) | **4.8 s** | **15.0 s** | **8.2×** | 12/12 | **$0.0012** | **$0.018** |
| Parachute unlimited | 4.7 s | 11.8 s | 10.5× | 12/12 | $0.0046 | $0.085 |
| Hermes Agent browser tools, same model, one run per task | 33.7 s | 100.1 s | 1.2× | 3 of 3 checkable | $0.0112 | $0.027 |
| OpenAI Skydive, Default speed (estimate) | not measured | not measured | | | about $0.006 at 4.8 s | about $0.077 |
| OpenAI Skydive, Fastest speed (estimate) | not measured | not measured | | | about $0.057 at 4.8 s | about $0.71 |

Parachute's costs are what its tokens would cost on the OpenAI API. On a ChatGPT sign-in the tokens come out of the plan's Codex allowance instead.

Skydive has no per-token price, so its rows are estimates. It spends a ChatGPT plan's allowance, and OpenAI publishes how many hours of Skydive a week each plan buys if all of it goes to Skydive. Pro 100 ($100 a month) buys 5 hours, Pro 200 buys 10, and Pro 500 buys 25 at Default or 2.7 at Fastest ([OpenAI help](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac)). Plan price divided by hours a month (weekly hours × 52 ÷ 12) gives about $4.62 an hour at Default and $42.74 at Fastest. Nobody has measured Skydive's time on these tasks, so its cost per run assumes it matches Parachute fast's 4.8 s on the Wikipedia game. At the same speed, Parachute fast costs about 4.3× less than Skydive Default and about 40× less than Skydive Fastest.

## Install

Parachute needs Python 3.11 or later and a Chrome it can reach over the DevTools protocol.

```bash
uv tool install "git+https://github.com/andrewmlu/parachute"     # or: pip install "git+https://github.com/andrewmlu/parachute"
```

Start a Chrome for it with a profile of its own.

```bash
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"   # macOS: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

Run a task. The default `--api codex` uses the ChatGPT sign-in that [Codex](https://github.com/openai/codex) already holds after `codex login`, so you need no API key.

```bash
parachute run "Open the Mystery category and find the price of 'Sharp Objects'." --start https://books.toscrape.com/
```

```
done in 2.3s, 1 steps, $0.0016 API-equivalent
answer: The price of 'Sharp Objects' is £47.82.
log: ~/.parachute/captures/2026-12-16/040925_task.jsonl
```

## Use it from your agent

Any agent that can run a shell command can use Parachute, including Claude Code, Codex and Hermes Agent. With `--json` it prints one result object with `done`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd` and `log`.

```bash
parachute run "GOAL" --start URL --json
```

For Hermes Agent, copy [`integrations/hermes/SKILL.md`](integrations/hermes/SKILL.md) into your skills folder and set `PARACHUTE_SAVE_DIR` to the folder where you keep browser captures.

For Claude Code or Codex, paste this prompt.

> Install Parachute with `uv tool install "git+https://github.com/andrewmlu/parachute"`, read its README, then use `parachute run "<goal>" --start <url> --json` for any browser task I give you, instead of clicking step by step.

## How it works

Parachute is one small process that sits between your agent, a Chrome tab and a model. It asks the model for a whole plan, and the tab runs each step of the plan as soon as that step arrives.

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
  RESULT["Result<br/>done, answer, final URL, seconds, cost"]
  DISK[("Capture folder<br/>day / run.jsonl and .jpg frames")]

  AGENT -->|"goal, start URL, mode"| LOOP
  LOOP <-->|"page text and numbered elements in about 10 ms"| READ
  LOOP -->|"task, steps so far, page text, and a screenshot only when needed"| MODEL
  MODEL -->|"a JSON list of actions, streamed"| PARSE
  PARSE -->|"click 'Italy', click 'Leonardo da Vinci', each as it arrives"| INPUT
  INPUT -.->|"if a step fails, read the new page"| LOOP
  LOOP --> REC --> DISK
  LOOP -->|"--json"| RESULT
```

This chart shows where the seconds went on the evals' fixed Wikipedia route, Pizza to Mona Lisa, with the same model. The top row is Hermes Agent's browser tools and the bottom row is Parachute fast. Both are measured runs.

```mermaid
gantt
  dateFormat x
  axisFormat %-S s
  section Hermes 33.7 s
    Start-up                                :0, 1206
    Model turn 1 of 11                      :1206, 3589
    Turns 2 to 10, one tool call each       :3589, 29118
    Model writes the answer                 :29118, 33633
  section Parachute 4.7 s
    Open tab and read page                  :0, 721
    Wait for the model's first words        :721, 2319
    First action streams in                 :2319, 2876
    Open Italy                              :2876, 3652
    Open Leonardo da Vinci                  :3652, 4380
    Open Mona Lisa and finish               :4380, 4683
```

| Part | What it does | Code |
|---|---|---|
| Page read | Turns the tab into text a model can act on, in about 10 ms. It keeps what a person sees in reading order, numbers every link, button and field as `[N]`, and adds a link's tooltip when the tooltip names a different page. | [`observe.js`](src/parachute/observe.js) |
| Plan | Asks the model for every action it is sure of, as one JSON object. The model names targets by their text, so one plan keeps working after a page load. | [`actions.py`](src/parachute/actions.py) |
| Stream | Runs each action as soon as its JSON object closes, while the rest of the reply is still arriving. | [`agent.py`](src/parachute/agent.py) |
| Input | Sends real mouse and key events over CDP. Screenshots wait until a click has finished, input waits for a page that is still loading, and Parachute retries a link click that leads nowhere on the element itself. | [`browser.py`](src/parachute/browser.py) |
| Record | Saves each read, frame, action and decision with its timestamp, so you can check or replay a run. | [`capture.py`](src/parachute/capture.py), [`replay.py`](src/parachute/replay.py) |

## How Parachute compares

Parachute is inspired by [OpenAI Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and [Freefall](https://github.com/walidboulanouar/freefall), and shares no code with either.

| | Parachute | OpenAI Skydive | Screenshot computer use | Hermes Agent browser tools |
|---|---|---|---|---|
| Where it runs | A background tab in any Chrome or Chromium you point it at | The ChatGPT desktop app on macOS, controlling the whole screen | Any screen or browser | The agent's Chrome |
| Models | Any model behind the Codex endpoint, the OpenAI API, OpenRouter or a Chat Completions server | GPT-6.1 Terra | Vision models | Any model Hermes supports |
| What the model sees | Page text with numbered elements, and a screenshot only when needed | Continuous screen video and microphone audio | A screenshot each turn | Whatever each tool call returns |
| Model calls per task | Usually one, because the plan carries across page loads | One live session | One per action | One per tool call |
| How you start it | A CLI command that returns JSON | Typing or speaking in the app | Depends on the harness | A chat turn |
| Pizza → Mona Lisa here | 4.8 s median (fast) | Not measured | 82.0 s median (Parachute basic) | 33.7 s, one run |
| Cost basis | Tokens, or a ChatGPT plan's Codex allowance | A ChatGPT Pro or Business Premium plan's allowance | Tokens | Tokens |

Skydive works in any Mac app, listens to your voice and watches the screen continuously, and Parachute does none of those. Parachute is Chrome only, has no voice, and is built for tasks that run unattended from a script or another agent.

## Modes

Each mode trades cost for speed. Every setting is in [`modes.json`](src/parachute/modes.json), and `--set key=value` overrides any of them for one run.

| Mode | What the model reads | Actions per model call | Reasoning | Waits |
|---|---|---|---|---|
| `basic` | a screenshot every turn, and it clicks by pixel | one | medium | a fixed 1 s |
| `standard` | 12,000 characters of page text, and a screenshot on request | every action on the current page | low | browser events |
| `fast` | 3,000 characters of page text around the visible part | a whole plan, run as it streams | none | browser events |
| `unlimited` | the whole page text, with priority processing | a whole plan, run as it streams | none | browser events |

## Models and decision APIs

| Decision API | `--api` | Credential | Tested |
|---|---|---|---|
| ChatGPT sign-in through the Codex endpoint (Responses) | `codex` | Codex `auth.json`, read only | live, all evals |
| OpenAI API (Responses) | `openai` | `OPENAI_API_KEY` | request format, unit tests |
| OpenRouter (Chat Completions) | `openrouter` | `OPENROUTER_API_KEY` | request format, unit tests |
| Any Chat Completions server, such as vLLM, Ollama or Gemini's OpenAI endpoint | `chat --base-url URL` | `PARACHUTE_API_KEY` | request format, unit tests |

Choose the model with `--model`. The prices behind the cost figures are in [`prices.json`](src/parachute/prices.json). Parachute drives Chrome or Chromium over CDP and no other browser.

## Evals

```bash
parachute eval                    # every task in every mode; --only, --modes and --repeat narrow or widen it
parachute report evals/results/*.jsonl --baseline evals/baseline-hermes.json
```

The evals check success from the end state, meaning the answer, the final URL or the page, and never from what the model says about itself. [`evals/tasks.json`](evals/tasks.json) holds the tasks: a fixed Wikipedia route (Pizza to Mona Lisa), a Wikispeedruns round, a form, a shop lookup and a site search.

## Replays and captures

Parachute saves every page read, frame, action and decision under `--save-dir`, which defaults to `~/.parachute/captures`. Pass `--save-dir none` to keep nothing. Each run gets one `.jsonl` file with nanosecond timestamps, plus `.jpg` frames, in `<dir>/<YYYY-MM-DD>/`. `parachute replay RUN.jsonl --out run.gif` renders a run at 1x speed with a drawn cursor, like the demo above.

## Questions

### What is Parachute?

An open-source command-line tool that does browser tasks in Chrome with an AI model and returns the result as JSON. It is MIT licensed.

### Is it an open-source alternative to OpenAI Skydive?

For browser tasks, yes. It is a separate project with a different design. Skydive controls a whole Mac by voice and screen video, and Parachute drives Chrome from a command and reads page text.

### How fast is it?

In fast mode it finished a fixed Wikipedia route (Pizza to Mona Lisa) in a median 4.8 s, four everyday tasks in 15.0 s in total, and a real Wikispeedruns round in 28.5 s. That is 8.2× faster than screenshot-per-step computer use on the same model.

### What does a task cost?

About $0.0012 per task in fast mode at OpenAI API prices for GPT-6.1 Terra. On a ChatGPT sign-in it uses the Codex allowance instead of money.

### Can Claude Code or Codex use it?

Yes. Either one can run `parachute run "<goal>" --start <url> --json` and read the result.

### Does it record my screen?

No. It saves only the frames and page text of its own tab, in a local folder, and `--save-dir none` turns that off.

## What leaves your computer

The page text, and a screenshot when one is used, go to the decision API you chose. Parachute sends nothing anywhere else and has no telemetry. It does not yet pause before paying, sending or deleting, so give it a Chrome profile that is signed in only where you want it to act. [SECURITY.md](SECURITY.md) has the details.

## Roadmap

- A confirmation step before irreversible actions.
- An MCP server alongside the CLI.
- Live evals on OpenRouter and local models.
- Continuous frame capture for pages that change without navigating, such as video and canvas apps.

## Contributing and licence

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md). Parachute is released under the MIT licence.
