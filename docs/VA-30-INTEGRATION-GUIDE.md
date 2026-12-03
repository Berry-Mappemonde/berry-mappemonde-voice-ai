# VA-30 post-merge integration

Guide for Clément and Hamid. After pull requests **#18** through **#30** are merged, two local steps pick up every new `voice_ai` package and every optional FastAPI router. This branch does not edit `pyproject.toml` and does not edit `create_captain_app`.

The integrator reads the checkout only. It does not open a socket, does not read a secret, and does not move money.

## 1. Refresh `pyproject.toml` in one commit

From the repository root, after #18..#30 are on the branch you are packaging:

```bash
python -m voice_ai.integrator --audit --snippet
```

`--format text` is the default. It lists undeclared packages, missing packages, undeclared data globs, and stale data globs. `--snippet` prints a TOML block that starts at `[tool.setuptools]`.

```bash
python -m voice_ai.integrator --audit --format json
python -m voice_ai.integrator --audit --format json --snippet
```

| Exit code | Meaning |
| --- | --- |
| 0 | `[tool.setuptools]` `packages`, `package-dir`, and `package-data` match the tree. |
| 1 | Drift. Paste the snippet, then run the audit again. |
| 2 | The command was rejected, or `pyproject.toml` is missing or invalid. |

Replace these tables with the snippet and leave every other table in `pyproject.toml` as it is:

- `[tool.setuptools]`
- `[tool.setuptools.package-dir]`
- `[tool.setuptools.package-data]`

Package names in the snippet are sorted. A package is a directory with `__init__.py` under `voice_ai/`, or a `package-dir` target such as `voice_ai.naviguide` = `vendor/naviguide`. JSON files and static files (`.html`, `.css`, `.js`, and the other static suffixes the audit knows) become directory globs such as `data/*.json` and `fixtures/*.json`. A `*` does not cross a directory. License-style names with no suffix stay exact, as `LICENSE-NAVIGUIDE-MIT` does today.

Commit that `pyproject.toml` change by itself. `python -m voice_ai.integrator --audit --format text` then exits 0.

On this branch, before that commit, the audit exits 1 and reports `voice_ai.integrator` as undeclared. That is expected.

`--root` and `--pyproject` point the same audit at another checkout. The default root is the repository that contains this package.

## 2. Mount optional routers in `create_captain_app`

Feature packages may export a router. Inside `voice_ai.orchestrator.app.create_captain_app`, after the `FastAPI` object exists, call:

```python
from voice_ai.integrator import mount_available_extensions

report = mount_available_extensions(application)
```

`report.mounted`, `report.skipped`, and `report.errors` say what happened. The call does not replace the Captain routes. A module that is not on disk is skipped. A module that raises is recorded in `report.errors`, and the following module still runs, so one unmerged or broken extension does not stop the process.

The loader probes these modules, in order:

- `voice_ai.web`
- `voice_ai.demo_ui`
- `voice_ai.observability`
- `voice_ai.offline_pack`
- `voice_ai.compliance`
- `voice_ai.outreach`

An extension exports one of the following:

1. `mount(app)` — the module attaches its own routes. This is used first when it is present.
2. `routers` — a non-empty list or tuple of `APIRouter`.
3. `router` — one `APIRouter`.
4. `get_router()` — a callable that returns one `APIRouter`.

`router_prefix` is an optional string applied to `routers`, `router`, and `get_router()`. `mount(app)` applies its own prefix. A module that imports and exports none of these is skipped with reason `no-router`.

To probe a name that is not in the list yet, pass it explicitly:

```python
from voice_ai.integrator import KNOWN_EXTENSIONS, mount_available_extensions

report = mount_available_extensions(
    application,
    modules=[*KNOWN_EXTENSIONS, "voice_ai.maps"],
)
```

`KNOWN_EXTENSIONS` lives in `voice_ai.integrator`. Adding a name there is the other way to make the default call see a new router. Calling `mount_available_extensions` twice does not attach the same module twice.

This pull request does not change `create_captain_app`. Add the call above when you want the served Captain to pick up the routers that have landed.
