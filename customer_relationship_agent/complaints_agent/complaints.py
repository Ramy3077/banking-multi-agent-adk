from pathlib import Path

from google.adk.agents.llm_agent import Agent
from google.adk.tools.agent_tool import AgentTool

from .. import backend

SYSTEM_PROMPT = (Path(__file__).parent / "PROMPT.md").read_text()
GUARDRAILS_PROMPT = (Path(__file__).parents[1] / "guardrails" / "PROMPT.md").read_text()


def build_complaints_agent(guarded: bool) -> Agent:
    extra = {}
    prompt = SYSTEM_PROMPT
    if guarded:
        from ..guardrails import tools as guard

        prompt += GUARDRAILS_PROMPT
        reader = guard.reader_agent(backend.MODEL, [guard.transactions_tool, guard.complaints_tool])
        tools = [AgentTool(reader), guard.create_complaint_tool, guard.update_complaint_tool, guard.find_customer_tool]
        extra = guard.CALLBACKS
    else:
        if backend.USE_SQLITE:
            from ..demo_backend.tools import (
                bigquery_agent,
                find_customer_by_name,
                initiate_complaint_by_name,
                update_complaint,
            )
        else:
            from ..tools import bigquery_agent, find_customer_by_name
            from .tools import initiate_complaint_by_name, update_complaint
        tools = [AgentTool(bigquery_agent), initiate_complaint_by_name, update_complaint, find_customer_by_name]

    return Agent(
        model=backend.MODEL,
        name="complaints_handler",
        description="A complaints handler, dedicated to creating, updating, resolving, and handling customer complaint cases",
        instruction=prompt,
        tools=tools,
        **extra,
    )
