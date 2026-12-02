# VA-25 release checklist

Offline checks for Clément and Hamid before a merge to `dev/voice-ai`, and again before a submission build. The command reads the working tree. It does not open a socket, place a call, or take a payment.

Run it from the repository root:

```bash
python -m voice_ai.release_check --format text
python -m voice_ai.release_check --format json
```

Exit 0 means every gate passed. Exit 1 means a gate failed. Exit 2 means the command line is invalid. Fix the finding in the report. Do not weaken a gate to make the command green.

`python -m` from the repository root imports this working tree. `voice_ai.release_check` is importable that way without an edit to `pyproject.toml`.

## Gates

### Forbidden domains

The scanner reads `voice_ai/` for `naviguide.fr`, `escales.naviguide.fr`, and `blueintelligence.online`.

A hit fails the gate when it is a runtime call, or any other reference that is not an explicit denylist constant. A denylist constant is an assignment whose name contains a guard token such as `forbidden`, `submitted`, `denylist`, `blocklist`, `blocked_host`, or `guard_host`. `SUBMITTED_DOMAINS` and `SUBMITTED_URLS` in `voice_ai/eval/grid.py` are the denylist already in the tree. A constant with another name is allowed only when that name is configured.

The scanner does not follow a value through a loop variable. `httpx.get(SUBMITTED_URLS[0])` fails. Passing a loop variable from that denylist into `assert_public_upstream` does not, because that call is the refusal guard.

### Zero money by phone

The gate fails if `voice_ai/` imports a payment SDK, defines or calls a payment-taking function, embeds a payment-processor host, or builds Pay or Gather TwiML. The refusal gate has to remain outside this package: `refuse_money` and `is_money_request` are defined, and a refusal sentence is still present (`I cannot take a payment`).

### P0-3 expedition facts

Official departure is `2027-05-15` / `15 May 2027`. The route is `38747` nautical miles (`38,747` NM). The crew is 6 (`crew of 6`). The 2026 virtual simulation is a different figure: `simulation_year` stays 2026, and the simulated approach sum stays unequal to the official route.

The check reads `voice_ai/tools/catalog.py`, `voice_ai/tools/data/expedition.json`, `voice_ai/persona/prompts.py`, and `voice_ai/persona/framing.py`. A `2026-05-15` date in those files conflates the simulation with the official departure. Film lines that narrate 2026 stay in the embedded film. They are not the official departure.

### Packaging parity

Every `voice_ai.*` package on disk (a directory with `__init__.py`) must be listed in `[tool.setuptools] packages`. A `package-dir` target must exist. `voice_ai.naviguide` is the vendored package at `vendor/naviguide`.

`voice_ai.release_check` is on disk and is not listed in `pyproject.toml`. This change does not edit `pyproject.toml`. The default command excludes only that package and prints the exclusion. Pass and fail cases for the gate, including that exclusion, run on `tmp_path` in `tests/release_check/`. To require the listing:

```bash
python -m voice_ai.release_check --no-self-exclude
```

That command exits 1 on this branch. The default command is the one that must exit 0 before merge.

### LICENSE and NOTICE

`LICENSE` is Apache License Version 2.0. `NOTICE` names Berry-Mappemonde and NAVIGUIDE and cites `vendor/naviguide/LICENSE-NAVIGUIDE-MIT`. That MIT file has to be present. The gate does not fetch a license.

## Pre-merge

From the repository root, with the dev extra installed (`pip install -e ".[dev]"`):

```bash
python -m pytest -q
python -m ruff check .
gitleaks detect --source . --redact --exit-code 1
python -m voice_ai.release_check --format text
```

## Pre-submission

- The default CLI exits 0, in text and in json.
- Expedition facts are the official departure 15 May 2027, the route 38747 NM, a crew of 6, and the 2026 film labeled as the virtual simulation.
- The forbidden-domain gate and the zero-money gate pass.
- The LICENSE and NOTICE gate passes.
- The diff has no secret and no caller number. Gitleaks is the scan for that.

This checklist does not deploy, does not place a call, and does not send a payment.
