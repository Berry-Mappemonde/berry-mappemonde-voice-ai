"""Typed registry: the five Track 1 tools, and no others."""

from __future__ import annotations

import pytest

from voice_ai.tools import (
    TOOL_NAMES,
    Tool,
    ToolParameter,
    ToolRegistry,
    build_captain_registry,
    captain_registry,
    get_expedition_facts,
)
from voice_ai.tools.grounding import ToolResult


def test_registry_lists_exactly_the_track1_tools():
    registry = captain_registry()
    assert registry.names() == TOOL_NAMES
    assert len(registry) == 5
    assert list(registry) == list(TOOL_NAMES)
    for name in TOOL_NAMES:
        assert name in registry
        assert registry.get(name).name == name


def test_catalog_is_typed_and_has_no_extra_tools():
    catalog = build_captain_registry().catalog()
    assert tuple(item["name"] for item in catalog) == TOOL_NAMES
    details = next(item for item in catalog if item["name"] == "get_stop_details")
    assert details["parameters"]["type"] == "object"
    assert details["parameters"]["additionalProperties"] is False
    assert details["parameters"]["required"] == ["stop_id"]
    assert details["parameters"]["properties"]["stop_id"]["type"] == "string"
    weather = next(item for item in catalog if item["name"] == "get_boat_position_and_weather")
    assert weather["parameters"]["required"] == []
    assert weather["parameters"]["properties"]["snapshot_dir"]["type"] == "string"
    stops = next(item for item in catalog if item["name"] == "get_next_stops")
    assert stops["parameters"]["properties"]["limit"]["type"] == "integer"


def test_invoke_matches_the_direct_call_and_rejects_unknown_tools(grounded):
    registry = captain_registry()
    direct = get_expedition_facts()
    via_keywords = registry.invoke("get_expedition_facts")
    via_mapping = registry.invoke("get_expedition_facts", {})
    assert via_keywords.to_dict() == direct.to_dict()
    assert via_mapping.to_dict() == direct.to_dict()
    grounded(via_keywords)
    with pytest.raises(KeyError):
        registry.get("send_payment")
    with pytest.raises(KeyError):
        registry.invoke("charge_card")


def test_invoke_checks_types_and_required_arguments():
    registry = captain_registry()
    with pytest.raises(TypeError):
        registry.invoke("get_stop_details")
    with pytest.raises(TypeError):
        registry.invoke("get_stop_details", stop_id=12)
    with pytest.raises(TypeError):
        registry.invoke("get_next_stops", limit=True)
    with pytest.raises(TypeError):
        registry.invoke("get_next_stops", limit="3")
    with pytest.raises(TypeError):
        registry.invoke("get_next_stops", snapshot_dir="here")
    with pytest.raises(TypeError):
        registry.invoke("get_expedition_facts", {"now": "2027-05-01T00:00:00Z"}, limit=1)


def test_duplicate_registration_is_rejected():
    registry = ToolRegistry()
    tool = Tool(
        name="get_expedition_facts",
        description="A second copy is refused.",
        parameters=(
            ToolParameter(
                name="stop_id",
                json_type="string",
                description="Unused.",
                required=True,
            ),
        ),
        handler=get_expedition_facts,
    )
    registry.register(tool)
    with pytest.raises(ValueError, match="duplicate tool"):
        registry.register(tool)


def test_handler_must_return_its_own_result():
    def wrong(**kwargs) -> ToolResult:
        return get_expedition_facts()

    tool = Tool(
        name="get_next_stops",
        description="Returns another tool's result.",
        parameters=(),
        handler=wrong,
    )
    with pytest.raises(ValueError, match="returned a result"):
        tool()
