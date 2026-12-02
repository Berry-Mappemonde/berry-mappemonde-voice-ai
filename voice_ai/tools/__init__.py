"""Self-contained Track 1 Captain tools.

The registry exposes five deterministic tools. Weather and film chapters are
read from local snapshots (``SNAPSHOT_DIR`` via ``voice_ai.worker``). Route
facts, stops, and marine projects come from vendored data in this package.
No tool places a network call, and none of them moves money.
"""

from __future__ import annotations

from voice_ai.tools.film import get_film_chapter_info
from voice_ai.tools.grounding import ToolResult
from voice_ai.tools.registry import Tool, ToolParameter, ToolRegistry
from voice_ai.tools.route import get_expedition_facts, get_next_stops, get_stop_details
from voice_ai.tools.weather import get_boat_position_and_weather

TOOL_NAMES: tuple[str, ...] = (
    "get_boat_position_and_weather",
    "get_next_stops",
    "get_stop_details",
    "get_expedition_facts",
    "get_film_chapter_info",
)


def build_captain_registry() -> ToolRegistry:
    """Return the five Track 1 tools, in call order."""

    return ToolRegistry(
        (
            Tool(
                name="get_boat_position_and_weather",
                description=(
                    "Read the local sea-state and wind snapshots. "
                    "Report boat position, weather, and whether each snapshot is stale."
                ),
                parameters=(
                    ToolParameter(
                        name="snapshot_dir",
                        json_type="string",
                        description=(
                            "Local snapshot directory. "
                            "Defaults to the SNAPSHOT_DIR environment variable."
                        ),
                        path=True,
                    ),
                ),
                handler=get_boat_position_and_weather,
            ),
            Tool(
                name="get_next_stops",
                description=(
                    "List vendored stops that arrive after a UTC timestamp."
                ),
                parameters=(
                    ToolParameter(
                        name="now",
                        json_type="string",
                        description="UTC timestamp. Stops that arrive after it are ahead.",
                    ),
                    ToolParameter(
                        name="limit",
                        json_type="integer",
                        description="Maximum number of stops to return.",
                    ),
                    ToolParameter(
                        name="after_stop_id",
                        json_type="string",
                        description="Only stops later on the route than this stop id.",
                    ),
                ),
                handler=get_next_stops,
            ),
            Tool(
                name="get_stop_details",
                description="Return one vendored stop and the marine projects linked to it.",
                parameters=(
                    ToolParameter(
                        name="stop_id",
                        json_type="string",
                        description="Vendored stop id.",
                        required=True,
                    ),
                ),
                handler=get_stop_details,
            ),
            Tool(
                name="get_expedition_facts",
                description=(
                    "Return the vendored expedition figures: route length, crew, "
                    "departure, stops, and marine projects."
                ),
                parameters=(),
                handler=get_expedition_facts,
            ),
            Tool(
                name="get_film_chapter_info",
                description="Read one local film snapshot and describe a chapter.",
                parameters=(
                    ToolParameter(
                        name="snapshot_dir",
                        json_type="string",
                        description=(
                            "Local snapshot directory. "
                            "Defaults to the SNAPSHOT_DIR environment variable."
                        ),
                        path=True,
                    ),
                    ToolParameter(
                        name="language",
                        json_type="string",
                        description="Film snapshot language, en or fr.",
                    ),
                    ToolParameter(
                        name="chapter_id",
                        json_type="string",
                        description="Chapter id inside the local film snapshot.",
                    ),
                ),
                handler=get_film_chapter_info,
            ),
        )
    )


CAPTAIN_REGISTRY = build_captain_registry()


def captain_registry() -> ToolRegistry:
    """A new registry with the same five tools."""

    return build_captain_registry()


__all__ = [
    "CAPTAIN_REGISTRY",
    "TOOL_NAMES",
    "Tool",
    "ToolParameter",
    "ToolRegistry",
    "ToolResult",
    "build_captain_registry",
    "captain_registry",
    "get_boat_position_and_weather",
    "get_expedition_facts",
    "get_film_chapter_info",
    "get_next_stops",
    "get_stop_details",
]
