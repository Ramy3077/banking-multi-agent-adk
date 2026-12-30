from pathlib import Path

from google.adk.agents.llm_agent import Agent
from google.adk.tools.agent_tool import AgentTool

from . import backend
from .complaints_agent.complaints import build_complaints_agent
from .navigator_agent.navigator import build_navigator_agent

SYSTEM_PROMPT = (Path(__file__).parent / "PROMPT.md").read_text()
GUARDRAILS_PROMPT = (Path(__file__).parent / "guardrails" / "PROMPT.md").read_text()


def build_root_agent(guarded: bool) -> Agent:
    """Build the whole agent tree. guarded=False gives the original tools, which trust any name the model passes."""
    extra = {}
    prompt = SYSTEM_PROMPT
    if guarded:
        from .guardrails import tools as guard

        prompt += GUARDRAILS_PROMPT
        reader = guard.reader_agent(
            backend.MODEL,
            [guard.profile_tool, guard.accounts_tool, guard.transactions_tool, guard.complaints_tool],
        )
        tools = [AgentTool(reader), guard.update_phone_tool, guard.find_customer_tool]
        extra = guard.CALLBACKS
    else:
        if backend.USE_SQLITE:
            from .demo_backend.tools import bigquery_agent, find_customer_by_name, update_customer_phone_by_name
        else:
            from .tools import bigquery_agent, find_customer_by_name, update_customer_phone_by_name
        tools = [AgentTool(bigquery_agent), update_customer_phone_by_name, find_customer_by_name]

    return Agent(
        model=backend.MODEL,
        name='root_agent',
        description='The root agent for customer relationship management at Cymbal Bank, capable of dispatching tasks to specialized sub-agents.',
        instruction=prompt,
        sub_agents=[build_complaints_agent(guarded), build_navigator_agent(guarded)],
        tools=tools,
        **extra,
    )


root_agent = build_root_agent(backend.GUARDRAILS)
