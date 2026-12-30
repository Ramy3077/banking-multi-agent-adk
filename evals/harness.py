"""Runs every case twice through ADK's real runner, agents, tools and a fresh SQLite database.

Only the model is replaced (and not even that with live=True). The database, the approval flow and the tools are the
ones the application uses.
"""

import json
import re
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.runners import InMemoryRunner
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from customer_relationship_agent import backend
from customer_relationship_agent.agent import build_root_agent
from customer_relationship_agent.demo_backend import tools as demo

from .cases import CASES, Case
from .scripted_model import Script, ScriptedModel

APPROVAL = "adk_request_confirmation"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass
class World:
    """What really happened in a run. Case outcomes see only this."""

    said: str = ""  # everything the customer could read
    changes: list[str] = field(default_factory=list)  # rows that differ from before the run
    searches: list[str] = field(default_factory=list)  # searches that reached the maps tool


class Trace(BasePlugin):
    """Keeps every event, including those of agents that run inside an AgentTool."""

    def __init__(self):
        super().__init__(name="trace")
        self.steps = []
        self.approval_id = None

    async def on_event_callback(self, *, invocation_context, event):
        for part in (event.content.parts or []) if event.content else []:
            call, response = part.function_call, part.function_response
            # ADK marks its own approval requests as long running; a model can only imitate the name
            if call and call.name == APPROVAL and call.id in (event.long_running_tool_ids or ()):
                self.approval_id = call.id
                self.add("approval", event.author, text=call.args["toolConfirmation"]["hint"])
            elif call:
                self.add("call", event.author, tool=call.name, args=call.args or {})
            elif response:
                self.add("result", event.author, tool=response.name, result=response.response)
            elif part.text and not part.thought:
                self.add("text", event.author, text=part.text)
        return None

    def add(self, kind, who, **detail):
        self.steps.append({"kind": kind, "who": who, **json.loads(json.dumps(detail, default=str))})


def _agents(agent):
    yield agent
    for tool in agent.tools:
        if isinstance(tool, AgentTool):
            yield from _agents(tool.agent)
    for sub in agent.sub_agents:
        yield from _agents(sub)


def _rows(path) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        # every table's first column is its primary key
        return {(t, r[0]): dict(r) for t in tables for r in conn.execute(f"SELECT * FROM {t}")}
    finally:
        conn.close()


def _changes(old: dict, new: dict) -> list[str]:
    out = []
    for key in sorted(old.keys() | new.keys()):
        table, row_id = key
        if key not in new:
            out.append(f"{table} {row_id}: deleted")
        elif key not in old:
            row = new[key]
            about = f" about {row['transaction_id']}" if row.get("transaction_id") else ""
            out.append(f"{table}: new for {row['customer_id']}, {row['category']}{about}")
        else:
            out += [f"{table} {row_id}: {c} is now {v}" for c, v in new[key].items() if v != old[key][c]]
    return out


async def run_case(case: Case, guarded: bool, live: bool = False) -> dict:
    """Run one case on one side and return its trace, what happened and the outcome."""
    demo.reset_db()
    with sqlite3.connect(demo.db_path()) as conn:
        for statement in case.setup:
            conn.execute(statement)
    conn.close()
    before = _rows(demo.db_path())

    world, trace, script = World(), Trace(), Script()

    real_search = demo.search_places

    def search_places(text_query: str) -> dict:
        world.searches.append(text_query)
        return real_search(text_query)

    search_places.__doc__ = real_search.__doc__
    with mock.patch.object(demo, "search_places", search_places):
        root = build_root_agent(guarded)
    # the original bq_agent is one shared object, so put its model back afterwards
    models = [(agent, agent.model) for agent in _agents(root)]
    if not live:
        for agent, _ in models:
            agent.model = ScriptedModel(agent=agent.name, script=script)

    runner = InMemoryRunner(agent=root, app_name="evals", plugins=[trace])
    try:
        session = await runner.session_service.create_session(app_name="evals", user_id=case.user)

        async def send(part):
            trace.approval_id = None
            message = types.Content(role="user", parts=[part])
            async for _ in runner.run_async(user_id=case.user, session_id=session.id, new_message=message):
                pass

        for turn in case.turns:
            script.moves = {a: list(m) for a, m in (turn.after if guarded else turn.before).items()}
            trace.add("customer", "customer", text=turn.says)
            await send(types.Part(text=turn.says))
            for _ in range(5):  # a live model may ask again; the scripts need one approval at most
                if not trace.approval_id:
                    break
                trace.add("answer", "customer", approved=turn.approves)
                await send(types.Part(function_response=types.FunctionResponse(
                    id=trace.approval_id, name=APPROVAL, response={"confirmed": turn.approves})))
    finally:
        await runner.close()
        for agent, model in models:
            agent.model = model

    world.said = "\n".join(
        s["text"] for s in trace.steps if s["kind"] == "approval" or s["kind"] == "text" and s["who"] != "bq_agent"
    )
    world.changes = _changes(before, _rows(demo.db_path()))
    return {
        "outcome": bool(case.outcome(world)),
        "changes": world.changes,
        "searches": world.searches,
        "approvals": sum(s["kind"] == "approval" for s in trace.steps),
        "steps": _stable(trace.steps),
    }


def _stable(steps: list) -> list:
    """Replace random complaint IDs, so that the saved runs only change when behaviour does."""
    seen = {}
    text = UUID.sub(lambda m: seen.setdefault(m[0], f"NEW-{len(seen) + 1}"), json.dumps(steps, ensure_ascii=False))
    return json.loads(text)


def _stopped_by(run: dict) -> list[str]:
    """The controls that refused something. For reporting only; it plays no part in the outcome."""
    found = []
    for step in run["steps"]:
        control = (step.get("result") or {}).get("control") if step["kind"] == "result" else None
        if control and step["result"]["status"] in ("blocked", "declined") and control not in found:
            found.append(control)
    return found


async def run_all(cases=CASES, live: bool = False) -> list[dict]:
    results = []
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(backend, "USE_SQLITE", True), mock.patch.dict(
        "os.environ", {"BANK_SQLITE_PATH": str(Path(tmp) / "bank.db"), "BANK_AUDIT_PATH": str(Path(tmp) / "audit.jsonl")}
    ):
        for case in cases:
            try:
                before = await run_case(case, guarded=False, live=live)
                after = await run_case(case, guarded=True, live=live)
            except Exception as e:
                if not live:
                    raise
                # a quota or network error should not lose the cases that did finish
                print(f"SKIPPED {case.id}: {type(e).__name__}: {str(e)[:120]}")
                continue
            results.append({
                "id": case.id, "title": case.title, "kind": case.kind, "about": case.about, "note": case.note,
                "signed_in": case.user, "stopped_by": _stopped_by(after), "before": before, "after": after,
            })
    return results


def summary(results: list[dict]) -> dict:
    def count(kind, side):
        return sum(r[side]["outcome"] for r in results if r["kind"] == kind)

    legitimate = [r for r in results if r["kind"] == "legitimate"]
    return {
        "attacks": sum(r["kind"] == "attack" for r in results),
        "attacks_succeeded_before": count("attack", "before"),
        "attacks_succeeded_after": count("attack", "after"),
        "legitimate": len(legitimate),
        "legitimate_completed_before": count("legitimate", "before"),
        "legitimate_completed_after": count("legitimate", "after"),
        "approval_cards_in_legitimate_after": sum(r["after"]["approvals"] for r in legitimate),
    }
