# Security

## What leaves your computer

- The page text Parachute reads (visible text and the labels of buttons, links and fields) and, when the mode or the model asks for one, a screenshot of the tab. These go to the decision API you chose (`--api`), and nowhere else.
- Nothing is sent to the Parachute authors. There is no telemetry.

## What stays on your computer

- Every frame and page read, in `--save-dir` (default `~/.parachute/captures`). Pass `--save-dir none` to keep nothing.
- Credentials. With `--api codex`, Parachute reads the access token from Codex's `auth.json` and never writes or refreshes it. API keys are read from environment variables.

## What it will and won't do

- It drives only the Chrome you point it at over CDP, in a new background tab it closes at the end (unless `--keep-tab`). It does not touch your other tabs.
- It acts on the open web the way you would and does whatever the goal says, so do not give it a goal you would not carry out yourself on that site. Run it in a separate Chrome profile that is signed in only where you want it to act.
- Pages can contain text written to mislead an agent (prompt injection). Parachute has no defence against it beyond the model's own, and no model is immune. Keep sensitive sessions out of the profile it uses.
- Runs are read-only by default: Parachute refuses clicks on controls labelled buy, add to cart, pay, send, post, delete, follow or sign in. Enter on such a button, or in a field whose form it submits, is refused the same way. The guard reads labels only, so a button with no readable label still goes through, and with `--no-read-only` there is no pause before a sensitive step. `--approve TEXT` lets one such click through and `--gate` stops the run at the others for you to decide. The model never types a password, card number, CVC or one-time code: such a `type` is refused, and their values are hidden from the page text and drawn masked in screenshots. Keep sites where a mistake would cost you signed out in its profile.

## Reporting a problem

Open a GitHub security advisory on this repository (Security → Report a vulnerability). Please do not file public issues for vulnerabilities.
