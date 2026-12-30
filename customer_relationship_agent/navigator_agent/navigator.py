import os
from pathlib import Path

from google.adk.agents.llm_agent import Agent
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

from .. import backend

SYSTEM_PROMPT = (Path(__file__).parent / "PROMPT.md").read_text()
GUARDRAILS_PROMPT = (Path(__file__).parents[1] / "guardrails" / "PROMPT.md").read_text()


def _maps_tool():
    if backend.USE_SQLITE:
        # Demo backend: a local search_places that returns fictional locations, so no Maps key is needed.
        from ..demo_backend.tools import search_places

        return search_places
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url="https://mapstools.googleapis.com/mcp",
            headers={"X-Goog-Api-Key": os.environ.get("GOOGLE_MAPS_API_KEY", "")},
        ),
        tool_filter=["search_places"],
    )


def build_navigator_agent(guarded: bool) -> Agent:
    extra = {}
    prompt = SYSTEM_PROMPT
    if guarded:
        from ..guardrails import tools as guard

        prompt += GUARDRAILS_PROMPT
        reader = guard.reader_agent(backend.MODEL, [guard.address_tool])
        extra = guard.CALLBACKS
    elif backend.USE_SQLITE:
        from ..demo_backend.tools import bigquery_agent as reader
    else:
        from ..tools import bigquery_agent as reader

    return Agent(
        model=backend.MODEL,
        name="navigator_agent",
        description="Helps users find their nearest Cymbal Bank branch or Pop-Up Advisor.",
        instruction=prompt,
        tools=[AgentTool(reader), _maps_tool()],
        **extra,
    )
