# Security

## What leaves your computer

- The page text Parachute reads (visible text and the labels of buttons, links and fields) and, when the mode or the model asks for one, a screenshot of the tab. These go to the decision API you chose (`--api`), and nowhere else.
- Nothing is sent to the Parachute authors. There is no telemetry.

## What stays on your computer

- Every frame and page read, in `--save-dir` (default `~/.parachute/captures`). Pass `--save-dir none` to keep nothing.
- Credentials. With `--api codex`, Parachute reads the access token from Codex's `auth.json` and never writes or refreshes it. API keys are read from environment variables.

## What it will and won't do

- It drives only the Chrome you point it at over CDP, in a new background tab it closes at the end (unless `--keep-tab`). It does not touch your other tabs.
- It acts on the open web the way you would. It does whatever the goal says, including clicking buttons that submit forms, so do not give it a goal you would not do yourself on that site. Run it in a separate Chrome profile that is signed in only where you want it to act.
- Pages can contain text written to mislead an agent (prompt injection). Parachute has no defence against it beyond the model's own; no model is immune. Keep sensitive sessions out of the profile it uses.
- It does not pause before a sensitive step (paying, sending, deleting). That is on the roadmap; until then, keep such sites signed out in its profile.

## Reporting a problem

Open a GitHub security advisory on this repository (Security → Report a vulnerability). Please do not file public issues for vulnerabilities.
