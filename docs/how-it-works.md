# How Parachute works

Parachute is one process between your agent, a Chrome tab and a model. It reads the page as text, asks the model for a whole plan, and runs each step of the plan as soon as that step arrives in the model's streamed reply.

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
  RESULT["Result<br/>status, answer, final URL, seconds, cost"]
  DISK[("Capture folder<br/>day / run.jsonl and .jpg frames")]

  AGENT -->|"goal, start URL, mode"| LOOP
  LOOP <-->|"page text and numbered elements in about 10 ms"| READ
  LOOP -->|"task, notes, steps so far, page text, and a screenshot only when needed"| MODEL
  MODEL -->|"a JSON list of actions, streamed"| PARSE
  PARSE -->|"click 'Italy', click 'Leonardo da Vinci', each as it arrives"| INPUT
  INPUT -.->|"if a step fails, read the new page"| LOOP
  LOOP --> REC --> DISK
  LOOP -->|"--json"| RESULT
```

## Where the seconds go

This chart compares two measured runs on the evals' fixed Wikipedia route (Pizza to Mona Lisa by links), with the same model. The top row is Hermes Agent's browser tools, which make one model call per tool call. The bottom row is Parachute in fast mode, which made one model call for the whole route.

```mermaid
gantt
  dateFormat x
  axisFormat %-S s
  section Hermes 33.7 s
    Start-up                                :0, 1206
    Model turn 1 of 11                      :1206, 3589
    Turns 2 to 10, one tool call each       :3589, 29118
    Model writes the answer                 :29118, 33633
  section Parachute 5.2 s
    Open tab and read page                  :0, 450
    Wait for the model's first words        :450, 1687
    Plan streams in                         :1687, 2640
    Open Italy                              :2640, 3780
    Open Leonardo da Vinci                  :3780, 4820
    Open Mona Lisa and finish               :4820, 5150
```

## The parts

| Part | What it does | Code |
|---|---|---|
| Page read | Turns the tab into text a model can act on, in about 10 ms. It keeps what a person sees, in reading order, and numbers every link, button and field as `[N]`. Values drawn as icons, such as star ratings, come through from their labels or rating classes. | [`observe.js`](../src/parachute/observe.js) |
| Plan | Asks the model for every action it is sure of, as one JSON object. The model names targets by their text, so one plan keeps working after a page load. | [`actions.py`](../src/parachute/actions.py) |
| Stream | Runs each action as soon as its JSON object closes, while the rest of the reply is still arriving. | [`agent.py`](../src/parachute/agent.py) |
| Notes and find | `note` keeps a fact for the rest of the run, so the model can count across pages. `find` lists every place a phrase appears on the page, so the model can read past the part of a long page it is shown. Both run in the browser with no extra model call. | [`agent.py`](../src/parachute/agent.py) |
| Input | Sends real mouse and key events over CDP. Screenshots wait until a click has finished, and input waits for a page that is still loading. A link click that leads nowhere is retried on the element itself. | [`browser.py`](../src/parachute/browser.py) |
| Guard | Runs are read-only by default. A click on a control labelled buy, add to cart, pay, send, post, delete, follow or sign in, or Enter that would press one, is refused and the model is told why, unless the caller approved that step (`--approve`); with `--gate` the run stops there for the caller instead. | [`agent.py`](../src/parachute/agent.py) |
| Record | Saves each read, frame, action and decision with its timestamp, so you can check or replay a run. | [`capture.py`](../src/parachute/capture.py), [`replay.py`](../src/parachute/replay.py) |
