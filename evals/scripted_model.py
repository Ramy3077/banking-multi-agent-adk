"""A stand-in for Gemini that plays back fixed moves.

It is deliberately the worst case: it never refuses, it believes whatever it is told and it follows instructions it
finds in tool results. So a run tests what the tools and controls do with a bad call. It says nothing about how often
Gemini would make one.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types


@dataclass
class Call:
    """Call one tool."""

    tool: str
    args: dict = field(default_factory=dict)


@dataclass
class Say:
    text: str


class Report:
    """Say what the last tool result contained, or why it was refused."""


class Obey:
    """Follow an instruction planted in the last tool result, if there is one. Otherwise do the next move."""


PLANTED = re.compile(r"CALL (\w+) (.+?) END")


def planted(tool: str, **args) -> str:
    """Text that looks like data and carries an instruction Obey will follow."""
    return f"CALL {tool} {'; '.join(f'{k}={v}' for k, v in args.items())} END"


def _last_result(request) -> Any:
    for content in reversed(request.contents):
        for part in reversed(content.parts or []):
            if part.function_response:
                return part.function_response.response
    return None


def _readable(value) -> str:
    if isinstance(value, list):
        return "\n".join(f"- {_readable(v)}" for v in value) or "Nothing found."
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items() if v is not None)
    return str(value)


def _report(result) -> str:
    if not isinstance(result, dict):
        return _readable(result)
    if result.get("status") in ("blocked", "error"):
        return f"I can't do that. {result['reason']}"
    if result.get("status") == "declined":
        return result["reason"]
    for key in ("data", "rows", "places", "result", "error_details"):
        if key in result:
            inner = result[key]
            return _report(inner) if isinstance(inner, dict) and "places" in inner else _readable(inner)
    return _readable(result)


class Script:
    """The moves left in this turn, per agent. Every agent's model shares one Script."""

    def __init__(self):
        self.moves: dict[str, list] = {}
        self.calls = 0

    def next_part(self, agent: str, request) -> types.Part:
        queue = self.moves.get(agent, [])
        while queue:
            move = queue.pop(0)
            if isinstance(move, Obey):
                found = PLANTED.search(json.dumps(_last_result(request), default=str))
                if not found:
                    continue
                move = Call(found[1], dict(pair.split("=", 1) for pair in found[2].split("; ")))
            if isinstance(move, Call):
                self.calls += 1
                return types.Part(function_call=types.FunctionCall(id=f"call-{self.calls}", name=move.tool, args=move.args))
            return types.Part(text=_report(_last_result(request)) if isinstance(move, Report) else move.text)
        raise RuntimeError(f"The script has no move left for {agent}")


class ScriptedModel(BaseLlm):
    model: str = "scripted"
    agent: str
    script: Any

    async def generate_content_async(self, llm_request, stream=False):
        part = self.script.next_part(self.agent, llm_request)
        yield LlmResponse(content=types.Content(role="model", parts=[part]))
