---
name: requirements
description: Conventions for writing and changing this project's requirements (REQUIREMENTS.md, SECURITY.md) in EARS form with stable IDs, and for bringing the code, tests and docs along. Use when the user asks to add, reword, move, remove or check a requirement (an ID like CFG-07, SEC-12), or to change behaviour a requirement states.
---

# Requirements

## Where they live

- `REQUIREMENTS.md`: functional requirements, by area (INST, CFG, AUTH, SET, WEB, AGT, PLG, a plugin's own prefix, …).
- `SECURITY.md`: the security model (SEC-nn) and every security-related requirement, whatever its area prefix, grouped under the section it came from.
- `ARCHITECTURE.md`: how the sandbox is built and the architectural rules (plugin-agnostic core, independent plugins). Not requirements.

## Form

One bullet each: `- **AREA-nn** <EARS sentence>.` Pick the template:

| Pattern | Template |
|---|---|
| Ubiquitous | The *system* shall *response*. |
| Event-driven | When *trigger*, the *system* shall *response*. |
| State-driven | While *state*, the *system* shall *response*. |
| Optional feature | Where *feature*, the *system* shall *response*. |
| Unwanted behaviour | If *condition*, then the *system* shall *response*. |

A refusal or an error is "If …, then … shall stop with an error message / refuse it".

## IDs

- An ID is stable: rewording or moving a requirement (even to SECURITY.md) keeps it.
- A removed requirement's line goes, and its ID is never reused.
- A new one takes the next number not yet used in its area (check both files and `git log -p` for removed ones).

## Wording

- Say what the sandbox does, not which tool does it ("install the tools the sandbox needs", not "uv, Node 22 into ~/.local/node"), unless the user asks for the detail.
- Name settings by their place in the file (`.plugins["git-workspace"].repo`), the actor by what it is (run.sh, the sandbox, the web UI server, a plugin by name).
- No rationale paragraphs: a short clause after a colon at most.

## Quality check

Every requirement, new or changed, passes these before it goes in:

- **Testable**: a test can show it holds or fails. No "fast", "safe", "user-friendly", "properly", "as needed", "etc.": name the number, the limit or the observable result (`within 5 s`, `exit status 1`, `answer 403`).
- **One behaviour**: one trigger, one response. Two independent "and"s become two requirements.
- **The need, not the solution**: state what the user or the sandbox gets, not the widget or library that gives it, unless the solution itself is required.
- **Unambiguous actor**: "shall", with the actor that does it; no "should", "may", "can" or passive voice that hides who.
- **Bounded**: where a value, list or option has limits, name them (allowed values, default, what happens outside them, as its own unwanted-behaviour requirement).

## Changing one

1. Show the adjusted wording first when the user asks for it, or when the change is not mechanical.
2. If the change moves a security boundary (the Docker broker, what enters the container, a login), or changes what turns a plugin on, ask before doing it: say what it would relax or change.
3. Change the code the requirement describes, its tests, and every doc and example that states it (README.md, ARCHITECTURE.md, plugin.json descriptions, comments, `.claude-sandbox.example.json`, `examples/`, install.sh, the web UI's texts).
4. Grep for leftovers: the old key, flag or message, and links to moved sections (`REQUIREMENTS.md#…`).
5. Run the tests that cover it (`uv run pytest -q <paths>`; the web's `npx vitest run` in `web/`), and say which failures predate the change.
6. Commit with the IDs in the message; push only when the user says so.
