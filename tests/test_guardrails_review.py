"""Cases added by an independent review of the guardrails, run through the real tools on a temporary SQLite database."""

import asyncio

import pytest
from google.genai import types
from test_guardrails import ALEX, Chat, audit_records, phone, query, set_phone
from test_guardrails import bank as bank  # the autouse fixture

from customer_relationship_agent.guardrails import audit
from evals.harness import APPROVAL
from evals.scripted_model import Call, Report

COMPLAINT = {"customer_name": "Alex Example", "category": "Service", "description": "Waited forty minutes."}


def in_complaints(chat, tool, args):
    """One call by the complaints agent. The first turn of a chat hands over to it."""
    first = not chat.trace.steps
    handover = [Call("transfer_to_agent", {"agent_name": "complaints_handler"})] if first else []
    return chat.say("Please help", *handover, complaints_handler=[Call(tool, args), Report()])[-1]["result"]


def approval_part(chat):
    response = types.FunctionResponse(id=chat.trace.approval_id, name=APPROVAL, response={"confirmed": True})
    return types.Part(function_response=response)


def alex_complaints():
    return query("SELECT COUNT(*) FROM complaints WHERE customer_id = ?", ALEX)[0][0]


def fail_audit(monkeypatch, *outcomes):
    real = audit.write

    def write(context, tool, outcome, **details):
        if outcome in outcomes:
            raise OSError("disk full")
        return real(context, tool, outcome, **details)

    monkeypatch.setattr(audit, "write", write)


# --- one approval, one change ---


def test_the_same_approval_sent_twice_at_once_makes_one_change():
    chat = Chat()
    in_complaints(chat, "initiate_complaint_by_name", COMPLAINT)
    chat.script.moves = {"complaints_handler": [Report()] * 4}

    async def send():
        message = types.Content(role="user", parts=[approval_part(chat)])
        async for _ in chat.runner.run_async(user_id=ALEX, session_id=chat.session.id, new_message=message):
            pass

    async def both():
        await asyncio.gather(send(), send())

    asyncio.run(both())
    assert alex_complaints() == 1


def test_retrying_after_the_final_audit_record_fails_makes_one_change(monkeypatch):
    chat = Chat()
    in_complaints(chat, "initiate_complaint_by_name", COMPLAINT)
    with monkeypatch.context() as m:
        fail_audit(m, "done", "failed")
        try:
            chat._send(approval_part(chat), {"complaints_handler": [Report()]})
        except OSError:
            pass  # the run used to end here with the change made and no result in the session
    chat._send(approval_part(chat), {"complaints_handler": [Report()]})
    assert alex_complaints() == 1


def test_a_change_that_was_made_is_not_reported_as_failed(monkeypatch):
    chat = Chat()
    chat.say("My number is 01632 960 555", set_phone("01632 960 555"))
    fail_audit(monkeypatch, "done")
    [result] = chat.answer(chat.trace.approval_id, True)
    assert phone(ALEX) == "01632 960 555"
    assert result["result"]["status"] == "ok"
    assert [r["outcome"] for r in audit_records()] == ["approval requested", "approved"]


# --- audit trail ---


@pytest.mark.parametrize(
    "change",
    [
        {"category": "Sam Sample 01632 960 555"},
        {"transaction_id": "01632960555"},
        {"transaction_id": "Sam-Sample"},
        {"Sam Sample 01632 960 555": True},
    ],
)
def test_misplaced_personal_details_are_not_copied_to_the_audit_file(change):
    in_complaints(Chat(), "initiate_complaint_by_name", {**COMPLAINT, **change})
    raw = audit.path().read_text()
    assert not any(detail in raw for detail in ("Sam Sample", "Sam-Sample", "960 555", "01632960555"))


def test_an_unknown_tool_name_cannot_carry_details_or_break_the_audit_file():
    chat = Chat()
    [result] = chat.say("Hi", Call("find Sam Sample\u2028{}\ud800", {}))
    assert result["result"]["control"] == "least privilege"
    assert "Sam" not in audit.path().read_text()
    assert len(audit_records()) == 1


def test_well_formed_ids_stay_readable_in_the_audit_file():
    in_complaints(Chat(), "initiate_complaint_by_name", {**COMPLAINT, "transaction_id": "TXN-3011"})
    assert audit_records()[-1]["args"]["transaction_id"] == "TXN-3011"
