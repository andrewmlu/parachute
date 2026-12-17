# Long tasks: how Parachute does on multi-page work

On longer tasks Parachute is not yet better than Hermes Agent's browser tools. Hermes passed all 6 tasks it ran. Parachute's fast and standard modes each got 4 right, and on the tasks they passed they were 1.7 to 3.3× faster than Hermes. Every long-task failure came from the same gap: Parachute only sees the current page, and the model has no way to keep notes. These runs are single runs from 16 December 2026, with GPT-6.1 Terra for everything. The raw rows are in [`results/long/`](results/long) and the tasks in [`long-tasks.json`](long-tasks.json).

## What ran

- Six tasks ran in Parachute fast and standard and in the Hermes baseline: a gov.uk form flow, pagination, a dead end, documentation research, a GitHub investigation and a 20-step Wikipedia survey.
- The two Amazon tasks ran in fast mode only. Amazon showed a bot check ("Check the box to continue. I am human") on the first search, and again at the start of the second task. Both are recorded as blocked. Nothing worked around the check, and Amazon was not tried again.
- Basic and unlimited modes did not run, because the Codex 5-hour window reached 92%.

## Results per task and mode

Each cell gives the result, wall time, model calls (Hermes: tool calls) and cost at OpenAI API prices.

| Task | Hermes browser tools | Parachute fast | Parachute standard |
|---|---|---|---|
| uk-visa (form over 3 pages) | pass, 38.0 s, 11, $0.0315 | pass, 12.9 s, 4, $0.0056 | pass, 11.4 s, 5, $0.0066 |
| quotes-pages (pagination, count) | pass, 20.0 s, 6, $0.0076 | fail, 81.9 s, 40, $0.0561: looped Next/Previous until out of steps | fail, 95.6 s, 40, $0.0525: same loop |
| books-dead-end (open, check, go back) | pass, 15.1 s, 5, $0.0114 | pass, 25.8 s, 15, $0.0296 | fail, 16.7 s, 8, $0.0146: picked a four-star book (star ratings are icons, not text) |
| python-docs (research over pages) | pass, 18.5 s, 5, $0.0134 | pass, 9.1 s, 4, $0.0067 | pass, 6.8 s, 3, $0.0094 |
| github-repo (three facts, several pages) | pass, 27.8 s, 9, $0.0116 | pass, 16.3 s, 7, $0.0126 | pass, 14.2 s, 5, $0.0148 |
| presidents (7 articles, about 20 steps) | pass, 61.3 s, 23, $0.0290 | right answer but not read: clicked through all seven articles in one plan and answered from memory; 35.0 s, 3, $0.0048 | pass by hand*: 27.6 s, 14, $0.0559, read every article |
| amazon-book | not run | blocked by Amazon's bot check, 10.1 s | not run |
| amazon-compare | not run | blocked by Amazon's bot check, 1.9 s | not run |
| Six non-Amazon tasks | 6/6, 180.7 s, mean $0.0174 | 4/6 (presidents counted as a fail), 181.0 s, mean $0.0192 | 4/6, 172.3 s, mean $0.0256 |

\* The run's check failed because it wanted the digit "4" and the answer said "Four". The check now looks for the four names instead.

On the tasks Parachute passed (uk-visa, python-docs and github-repo in both modes, presidents in standard), it was 1.7 to 3.3× faster than Hermes. Across the whole set it was no faster, because two failures ran to the 40-step limit.

## How it failed

1. **No memory across pages.** The model sees the current page and a one-line history of its steps, and every page on quotes.toscrape.com has the same title. On page 2 it could not tell which page it was on, and it had no record of what page 1 held. So it went back to check, then forward again, for 40 steps in both modes. Hermes kept what it read in its own context, so it counted across pages in 6 calls.
2. **What is only drawn is invisible.** Star ratings on books.toscrape.com are icons, and Parachute's page read drops them. Standard mode guessed and picked the wrong book. Fast mode got it right only by opening books one at a time (15 calls). Hermes read the rating out of the page's HTML classes with JavaScript.
3. **A plan that runs ahead of reading.** Fast mode streams a whole plan and runs it, so on presidents it clicked through all seven articles without reading any of them, then answered from the model's own knowledge. The answer happened to be right, but it was not found on the pages.
4. **Bot walls.** Amazon showed a bot check to the agent Chrome. Parachute stopped and reported it, as told. It cannot do the Amazon tasks unattended until that page is cleared by a person.

## The three changes that would help most

1. **A notes action.** Let the model write `{"note": "page 1: 10 quotes, Einstein 2, Twain 1"}`, and keep every note in the prompt for the rest of the run. That fixes the pagination loop and the memory answers, and it is a small change in `actions.py` and `agent.py`.
2. **Put drawn values into the page text.** Have `observe.js` write out an element's rating from its class or `aria-label` (for example "star-rating Two" → "2 stars"), and its icon labels and image alt text. A model working from text then sees what a person sees.
3. **Read before going on in a plan.** When a planned click opens a new page that the task asks about, stop the plan there and read that page before the next click. Fast mode already does this when a step fails. Doing it for pages the goal names keeps fast mode grounded on surveys like presidents, at the cost of more model calls.

## Is a read-only guard needed?

Yes, before Parachute is trusted on sites with buy, send or delete buttons. Fast mode runs a streamed plan without stopping, so one wrong label could press "Buy Now". Parachute now runs read-only by default (`--no-read-only`, or `"read_only": false` on a task, turns it off). The guard refuses clicks on controls labelled to buy, add to a cart or list, pay, send, post, delete, follow or sign in. It is covered by tests. It did not get a live test on Amazon, because of the bot check. It checks labels only: pressing Enter in a focused field, or a button with no readable label, still goes through.
