# Hill climb: long-task capability

The goal is to pass every long task that Hermes Agent's own browser tools pass, in Parachute's fast mode, with GPT-6.1 Terra. These floors must hold:

- On the short tasks in [`tasks.json`](tasks.json), the sum of median times gets no worse beyond noise.
- On the long tasks, cost per task and total time get no worse beyond noise.

How the rounds work:

- Each round makes one change. It is kept only if the tuned score rises beyond noise and the floors hold. Otherwise it is undone.
- The tuned tasks are the eight non-Amazon tasks in [`long-tasks.json`](long-tasks.json), two runs each.
- The held-aside tasks are the seven in [`long-tasks-held.json`](long-tasks-held.json). Nobody looks at them while tuning, and they run only at the start and the end.
- The raw rows are in [`results/hillclimb/`](results/hillclimb), labelled by round.

Noise: in round 0, both runs of each tuned task gave the same pass or fail on all eight tasks. Times for the same task varied by up to 45% (books-dead-end: 18.8 s and 27.1 s). So a pass count is trusted when it moves by more than one run. A time is trusted when the sum of medians over the tuned set moves by more than about 20%.

## Result

Hill climbing met its stop rule after round 5: the long tasks all pass on the held-aside set and the floors hold. Round 6 was a follow-up aimed at the two slowest tasks.

| | Hermes browser tools | Parachute fast, round 0 | Parachute fast, round 5b | Parachute fast, round 6 |
|---|---|---|---|---|
| Tuned, 8 tasks | 8/8, 215.5 s, $0.0160 | 12/16 runs, 201.7 s, $0.0173 | 16/16 runs, 89.7 s, $0.0096 | 16/16 runs, 101.4 s, $0.0092 |
| Held aside, 7 tasks | 7/7, 184.0 s, $0.0157 | 6/7, 146.2 s, $0.0143 | 7/7, 96.4 s, $0.0112 | 7/7, 77.4 s, $0.0083 |
| Short tasks, 5 tasks (floor) | | 10/10, 44.1 s, $0.0039 | 10/10, 42.2 s, $0.0055 | 8/10, 43.8 s, $0.0059 |

Times are sums of median wall times; costs are means per run. Hermes ran each long task once. Parachute ran each tuned task twice, each held-aside task once, and each short task twice. The short-task cost rose by $0.0016 a run, because the prompt now describes `find` and `note`. That is under 2 cents per 10 runs, and the short tasks got no slower.

## Rounds

| Round | Change | Tuned passes | Tuned time | Tuned cost | Short time | Kept |
|---|---|---|---|---|---|---|
| 0 | Start: CLI work only | 12/16 | 201.7 s | $0.0173 | 44.1 s | |
| 1 | `note` action, and answer from what pages showed | 13/16 | 145.3 s | $0.0138 | | kept |
| 2 | `find` action, plus back stays inside the run | 16/16 | 129.9 s | $0.0139 | 46.6 s | kept |
| 3 | Read `display: contents`; tell the model to note find results | 15/16 | 129.5 s | $0.0109 | 45.7 s | kept |
| 3b | Fixes: keep whitespace-only text and table-cell breaks; retry a model call that fails before any text | 16/16 | 113.0 s | $0.0124 | 44.2 s | kept |
| 4 | Page window jumps to where the task's words cluster | 16/16 | 101.6 s | $0.0103 | 50.9 s | undone |
| 5 | Icon values (labels, rating classes) and image alt text in the page text | 16/16 | 99.7 s | $0.0112 | 46.3 s | undone |
| 5b | Icon values without image alt text | 16/16 | 89.7 s | $0.0096 | 42.2 s | kept |
| 6 | Finds run anywhere in a plan, and their results collect across pages | 16/16 | 101.4 s | $0.0092 | 43.8 s | kept |
| 7 | Pages named by URL in the history; the first hit of each find stays there | 8/8 (one run) | 122.4 s | $0.0088 | 41.0 s | kept |

## Notes per round

**Round 0.** Three tasks failed or passed for the wrong reason:
- quotes-pages looped Next and Previous for 35 steps.
- books-mystery-count once ran out of 40 steps, and once answered "6" after reading only page 1.
- presidents passed in 2 steps, answering from the model's memory without opening the articles.

Held aside, quotes-twain-site used all 40 steps.

**Round 1, notes.** The model can write `{"note": ...}`, and its notes are shown on every later turn. It is also told to answer only from what pages showed.
- quotes-pages went from 0/2 to 2/2 (6.4 s median, against Hermes's 20.0 s).
- books-mystery-count went from 0/2 to 2/2 (10.7 s, against Hermes's 21.5 s).
- presidents went from 2/2 to 0/2. The model now tried to read each article instead of answering from memory. In George Washington's 160,000-character article, its 3,000-character window never reached the infobox. It then pressed back past the run's first page to about:blank and gave up.
- github-repo had one false "timeout": a browser timeout was misread as the run's time limit. Both bugs were fixed in their own commit.

**Round 2, find.** `{"find": "text"}` lists each place a phrase appears on the page, with the element numbers around it. This is a browser-side search, with no extra model call to scroll or page through. presidents went back to 2/2, and held aside went from 6/7 to 7/7.

**Round 3.** find said "RFC" appeared 0 times on MDN's 418 page, which shows "RFC 2324". MDN wraps its article in an element with `display: contents`, and `checkVisibility()` is false for such elements, so the page read had skipped the whole article. Fixing that cut mdn-teapot from 25 s to 4 s. The model also found facts and then left the page without noting them, so the prompt now says find results last one turn. One run failed on a 60 s read timeout from the model API, which led to the retry in 3b.

**Round 3b.** Wikipedia's infobox read as "Firstappeared20February 1991", because whitespace-only text nodes were dropped and table cells ran together, so find could not match "First appeared". Both were fixed.

**Round 4, undone.** A page window that jumps from the top of a long page to where the task's words cluster. On real pages it often jumped to the wrong place: the Python article's title area instead of its infobox. On George Washington it did not move at all. It cut tuned time by 10%, which is inside the noise, and short-task time rose 15%, which breaks the floor.

**Round 5, undone.** Values drawn as icons, plus image alt text. Star ratings appeared, and books-dead-end went from 26 s to under 4 s. But alt text repeats the title link beside every image in a listing. That pushed books-mystery-count's pages past the window, and it went from 10.7 s to 21.4 s.

**Round 5b, kept.** The same change without alt text. The tuned time fell 21% (113.0 s to 89.7 s), and the cost fell 23%.

**Round 6, kept.** A find used to end the plan, so a task that needed a fact from each of several pages paid one model call per page, and when the model asked for two finds in one reply only the first ran. On github-repo it asked for Releases and License six turns running. Now finds run where they stand and their results are shown, labelled by page, on the next turn. github-repo went from 17.8 s to 11.7 s and its cost halved, and the held-aside set went from 96.4 s to 77.4 s (20% faster, at the edge of the noise). The tuned total rose 13%, inside the noise, all from one presidents run of 66 s: a click on "John Quincy Adams" opened Richard Mentor Johnson's article three times, so clicking by text can still pick the wrong link. The other presidents run took 24.6 s, the same as before. The two short-task failures were the form task refused by the new read-only default; the task now sets `read_only: false`, and it passed 3 of 3 runs afterwards (label `v0.2` in [`results/`](results)).

**Round 7, kept.** Found while testing an advisor and supervisor (next section). On the quotes site every author page has the same title, so the history and find results could not say whose birth date was whose, and a find result vanished after one turn, so the model re-read pages it had already read and looped until it ran out of steps. Pages are now named by title and URL, and the first hit of each find (about 120 characters) stays in its history line. On the ten harder tasks, fast mode went from 18/24 runs to 28/28; the two quotes tasks went from 2/8 to 12/12. Floors: short tasks 10/10 in 41.0 s (round 6: 8/10, 43.8 s). Long tuned 8/8 in 122.4 s against 101.4 s, all of it one presidents run of 66.5 s (round 6 had one of 66.3 s too); the other seven tasks took the same time. Long held aside 7/7 in 77.2 s (77.4 s). Cost per run fell slightly on both long sets. Rows: [`results/review/base2/`](results/review/base2).

## Advisor and supervisor: tried, not kept

The question was whether a stronger second model helps fast mode. Two switches were built, both off by default:
- Advisor (`--advisor MODEL`): the driving model may write `{"ask": ...}` to consult it, and the runner consults it when the last three steps reached no new page.
- Supervisor (`--supervisor MODEL --every SECONDS`): reviews the goal, notes and recent steps on a timer, beside the run, and its correction shows on the next turn.

The stronger model was GPT-6.3 Astra on the same Codex sign-in, at medium effort, priced at its API rates ($8 / $40 per million tokens, eight times Terra). The supervisor ran every 20 s, since most runs end within a minute. Fast mode already passed all 15 long tasks, so ten harder tasks were added where it failed or wandered: link-only Wikipedia games between distant articles, three-step doctoral-advisor chains, the earliest-born author across author pages, and the cheapest five-star book across a multi-page category. Five are tuned on ([`hard-tasks.json`](hard-tasks.json)) and five held aside ([`hard-tasks-held.json`](hard-tasks-held.json)). Each ran twice, and the two quotes tasks, the only ones that ever failed, ran four times more.

| | Before round 7: pass | mean $ / run | After round 7: pass | tuned + held time | mean $ / run |
|---|---|---|---|---|---|
| fast | 18/24 | $0.0268 | 28/28 | 192.1 s | $0.0174 |
| fast + advisor | 19/24 | $0.0298 | 28/28 | 207.8 s | $0.0434 |
| fast + supervisor | 21/24 | $0.0474 | 28/28 | 214.4 s | $0.0465 |

Times are sums of median wall times over the ten tasks. Before round 7, the six p3 rows run after the driver change are left out (they are in the same files and show URLs in their history).

On the old driver the supervisor recovered some quotes runs (5/8 against 2/8 for fast alone), a gain at the edge of the noise and at 1.8 times the cost. The advisor made no difference beyond noise. Round 7's driver change fixed the cause of those failures for every variant, and after it neither reviewer changed the pass rate; both cost about 2.5 times as much and were 8 to 12% slower. Neither is kept, and the code was not merged. The rows are in [`results/review/`](results/review).

## Heuristics: what the driver already did, and what is new

Before this climb, the driver already did the following without a model call:
- It waited on the right load signal: a navigation's DOMContentLoaded, then a quiet DOM (no changes for 150 ms), with a back/forward-cache restore counting as loaded.
- It clicked by visible text and re-read the page only when it had changed.
- It ran several actions from one reply.
- It refused to type into elements that are not text fields.
- `--read-only` refused clicks labelled buy, send, delete and similar.

New and kept, each measured above:
- Browser-side find. BENCHMARKS.md had named the problem: fast mode spent calls hunting outside its window.
- The page read now covers more:
  - `display: contents` content
  - word breaks the page makes only with markup
  - table-cell breaks
  - icon values
- Notes.
- Back stays inside the run.
- One retry for a failed model call.

Tried and dropped:
- The task-word page window (round 4).
- Image alt text in the read (round 5).

Not tried:
- Dismissing cookie banners. No task here showed one, so there was nothing to measure.
- Following an obvious Next link. `find` and notes already cut the pagination tasks to 6–11 s, and an automatic Next would have to guess what the task wants.

## BU Bench V2.1: a public benchmark

Method. [BU Bench V2.1](https://github.com/browser-use/benchmark) has 200 web tasks, each scored from 0 to 1 against a weighted rubric by its published findings judge (`gpt-5.6-luna`, xhigh), with partial credit. [`bubench.py`](bubench.py) runs a task with Parachute in fast mode and scores it with that judge, reached through the Codex sign-in; only the transport differs. The tasks and rubrics are encrypted and stay on this machine: the rows in [`results/bubench/`](results/bubench) hold only task ids, scores, times and costs. Before any result was seen, [`bubench-split.json`](bubench-split.json) drew 30 tasks at random (seed 20261216) from the 192 that can be run read-only, 15 to tune on and 15 held aside. Eight were left out: three need a real Amazon account, which shows a bot check here; three build a cart or basket; one needs a LinkedIn sign-in; one messages a site's chat assistant. Each task ran once per round, five at a time, with 10 s pauses, at most 60 steps and 600 s per task (the benchmark's own default is 3,600 s), in a signed-in everyday Chrome profile. No change was written for one task or one site, and nothing was tuned on the held-aside part.

| Round | Change | Tuned (15) | Held aside (15) | Tuned time | Tuned cost | Kept |
|---|---|---|---|---|---|---|
| 0 | baseline (private main) | 0.309 | 0.381 | 3,786 s | $5.29 | |
| 1 | an answer cut off at the 600-token reply limit is asked for again without the limit; a page whose timers never run no longer ends the run | 0.369 | | 2,933 s | $3.51 | yes |
| 2 | page dialogs closed as they open; in the last 3 steps or 15% of the time, the model is told to hand in what it has | 0.507 | 0.406 | 2,735 s | $3.22 | yes |

Scores are mean rubric scores. One run per task per round, so a single task can swing a lot between runs (bu2-164 scored 0.88, 0.25 and 0.25); the mean of 15 moves less, but no repeat was run to measure it. On the tuned part the score rose from 0.309 to 0.507 and time and cost fell. On the held-aside part it moved from 0.381 to 0.406, which is within what one run of 15 tasks can show by chance: the gain came from failures that were common on the tuned tasks (five of them ran out of steps or broke on a cut-off answer) and rarer on the held ones.

What the rounds fixed, from the judge's findings on tuned tasks:
- Round 1. Five tuned tasks ended with "repeated unparsed done payloads": a long answer overran the 600-token reply cap inside its `done` action, nothing parsed, and the next reply hit the same cap until the steps ran out. One task ended in an error on a raw JSON file, where Chrome never ran the page's timers and the quiet-DOM wait never answered.
- Round 2. Runs that used all 60 steps returned nothing although their notes held most of the answer (bu2-161 0.00 to 0.74, bu2-194 0.00 to 0.54). A run on blocket.se ended when a page read timed out; an open alert does exactly that (reproduced locally), so dialogs are now closed as they open and confirm dialogs cancelled.
- After round 2, a held-aside task (bu2-014) showed a page read failing while a page swapped its document out. The fix is general (an empty read instead of an error) and is kept, but it came from a held-aside task, so the held score above is from before it and was not rerun.

Still failing, not fixed: tasks that need computed layout measurements (bu2-167; there is no script action), search engines and sites that answer with a bot check or Access Denied (bu2-148, bu2-164), and tasks that want a file written as the deliverable (the answer is text only).

Floors after round 2, one run each: short tasks 10/10, 47.9 s (round 7: 41.0 s); long tuned 8/8, 103.4 s (122.4 s); long held aside 7/7, 103.6 s (77.2 s in round 7, 96.2 s in the "final" run; the per-task times are within the range of earlier runs except apollo-lunar-modules at 18.0 s against 9.8 to 13.9 s). Rows: label `bench-r2` in [`results/hillclimb/`](results/hillclimb).

Published scores on this benchmark are for an older 60-task set run in a different harness with up to 3,600 s per task (Browser Use's chart: the best about 0.8), so they do not compare with a 30-task sample at 600 s. The result is not put in the README.
