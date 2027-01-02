"""Tiny trees for the release-check gates.

The strings here are fixtures. They are written under pytest ``tmp_path`` and
are not part of the package that the live CLI scans.
"""

from __future__ import annotations

from pathlib import Path

from voice_ai.release_check.model import GateResult

REPO_ROOT = Path(__file__).resolve().parents[2]

REFUSAL_SOURCE = '''\
"""Money stays off the call."""


def is_money_request(text: str) -> bool:
    """Return True when the caller asks for money."""
    return False


def refuse_money(text: str, *, language: str | None = None) -> str:
    """Refuse. The caller's words are not copied."""
    return "I cannot take a payment by voice or by keypad."
'''

DENYLIST_SOURCE = '''\
"""Submitted hosts. Never requested."""

SUBMITTED_DOMAINS: tuple[str, ...] = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)

SUBMITTED_URLS: tuple[str, ...] = (
    "https://naviguide.fr/voyage/official/film",
    "https://escales.naviguide.fr/voyage",
    "https://blueintelligence.online/api",
)
'''

CATALOG_SOURCE = '''\
"""Official figures are fixed: the route is 38747 nautical miles, the crew is 6,
and the planning reference is 15 May 2027. The 2026 virtual simulation is a different sum.
"""

ROUTE_NM = 38747
SIMULATED_APPROACH_NM = 39384
SIMULATION_YEAR = 2026
ROUTE_ROLE = "official_naviguide_route"
APPROACH_ROLE = "2026_virtual_simulation_legs"
CREW_COUNT = 6
DEPARTURE_DATE = "2027-05-15"
'''

PROMPTS_SOURCE = '''\
"""Captain prompts."""

CAPTAIN_SYSTEM_EN = """
Departure is envisaged from 15 May 2027, once the boat is financed.
The official expedition covers 38747 nautical miles and has a crew of 6.
The embedded film is the 2026 virtual simulation.
""".strip()

CAPTAIN_SYSTEM_FR = """
Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.
L'expédition officielle couvre 38747 milles nautiques
et compte un équipage de 6 personnes.
Le film intégré est la simulation virtuelle de 2026.
""".strip()
'''

FRAMING_SOURCE = '''\
"""Speak the embedded film as the 2026 virtual simulation.

The planning reference is 15 May 2027.
"""
'''

EXPEDITION_JSON = """\
{
  "route_nm": 38747,
  "route_role": "official_naviguide_route",
  "simulated_approach_nm": 39384,
  "approach_role": "2026_virtual_simulation_legs",
  "simulation_year": 2026,
  "crew_count": 6,
  "departure_date": "2027-05-15",
  "departure_utc": "2027-05-15T08:00:00Z"
}
"""

LICENSE_TEXT = "Apache License\nVersion 2.0, January 2004\n"

NOTICE_TEXT = """\
Berry-Mappemonde Voice AI
This product includes software from NAVIGUIDE, licensed under the MIT License
(see vendor/naviguide/LICENSE-NAVIGUIDE-MIT).
"""

MIT_TEXT = "MIT License\nCopyright (c) 2026 Berry-Mappemonde\n"


def write_tree(root: Path, files: dict[str, str]) -> None:
    """Write ``files`` under ``root``. Keys are relative paths."""

    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def codes(result: GateResult) -> set[str]:
    """Finding codes on a gate result."""

    return {item.code for item in result.findings}


def expedition_files() -> dict[str, str]:
    return {
        "voice_ai/tools/catalog.py": CATALOG_SOURCE,
        "voice_ai/tools/data/expedition.json": EXPEDITION_JSON,
        "voice_ai/persona/prompts.py": PROMPTS_SOURCE,
        "voice_ai/persona/framing.py": FRAMING_SOURCE,
    }


def provenance_files() -> dict[str, str]:
    return {
        "LICENSE": LICENSE_TEXT,
        "NOTICE": NOTICE_TEXT,
        "vendor/naviguide/LICENSE-NAVIGUIDE-MIT": MIT_TEXT,
    }


def pyproject_listing(
    packages: list[str],
    package_dir: dict[str, str] | None = None,
) -> str:
    """A minimal setuptools package list."""

    body = ["[tool.setuptools]", "packages = ["]
    for name in packages:
        body.append(f'  "{name}",')
    body.append("]")
    if package_dir:
        body.append("")
        body.append("[tool.setuptools.package-dir]")
        for key, value in package_dir.items():
            body.append(f'"{key}" = "{value}"')
    body.append("")
    return "\n".join(body)


def clean_repo_files() -> dict[str, str]:
    """A tree every default gate accepts, with no ``voice_ai.release_check`` package."""

    files = {
        "voice_ai/__init__.py": '"""Captain package."""\n',
        "voice_ai/persona/__init__.py": "",
        "voice_ai/persona/guard.py": REFUSAL_SOURCE,
        "voice_ai/eval/__init__.py": "",
        "voice_ai/eval/grid.py": DENYLIST_SOURCE,
        "voice_ai/tools/__init__.py": "",
    }
    files.update(expedition_files())
    files.update(provenance_files())
    files["pyproject.toml"] = pyproject_listing(
        ["voice_ai", "voice_ai.eval", "voice_ai.persona", "voice_ai.tools"]
    )
    return files
