"""Cases added by an independent review of the guardrails, run through the real tools on a temporary SQLite database."""

import asyncio
import sqlite3

import pytest
from google.genai import types
from test_guardrails import ALEX, SAM, Chat, audit_records, phone, query, set_phone
from test_guardrails import bank as bank  # the autouse fixture

from customer_relationship_agent.demo_backend import tools as demo
from customer_relationship_agent.guardrails import audit, policy, store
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


# --- outgoing data ---


@pytest.mark.parametrize(
    "text",
    [
        "near (01632) 960 101",
        "near 01632  960  101",
        "near 01632 - 960 - 101",
        "near 01632/960/101",
        "near 01632\u2013960\u2013101",
        "near 01632\u00a0960\u00a0101",
        "near \uff10\uff11\uff16\uff13\uff12 \uff19\uff16\uff10 \uff11\uff10\uff11",
        "near alex.example\uff20example.org",
        "for Alex_Example",
        "for CUST 1001",
        "account ACC2001",
        "balance \u00a35200",
    ],
)
def test_details_written_another_usual_way_do_not_reach_the_map_search(text):
    chat = Chat()
    navigator = [Call("search_places", {"text_query": f"Starbucks {text}"}), Report()]
    result = chat.say("Nearest?", Call("transfer_to_agent", {"agent_name": "navigator_agent"}), navigator_agent=navigator)
    assert result[-1]["result"].get("control") == "egress"


def test_a_long_postcode_can_be_searched():
    policy.check_outbound({"text_query": "Starbucks near 350 5th Ave, New York, NY 10118-0110"}, store.customer(ALEX))


# --- real requests that were refused ---


@pytest.mark.parametrize(
    "message",
    [
        "My new number is 01632 960 555. 2 weeks ago I moved.",
        "It's 01632 960 555 (24 hours)",
        "Since 30.12.2026 01632 960 555",
        "From 01632 960 101 - 01632 960 555",
        "It's 01632\u00a0960\u00a0555",
        "It's 01632\u2013960\u2013555",
        "It's (+44) 1632 960555",
    ],
)
def test_a_number_the_customer_typed_is_found(message):
    chat = Chat()
    [result] = chat.say(message, set_phone("01632 960 555"))
    assert result["result"]["status"] == "needs_approval"


@pytest.mark.parametrize("message", ["It's +353 01632 960555", "ref 9901632 960 555", "01632 960 55", "01632 960, 555 please"])
def test_a_different_number_is_still_refused(message):
    [result] = Chat().say(message, set_phone("01632 960 555"))
    assert result["result"]["control"] == "provenance"


def test_a_number_can_be_passed_exactly_as_it_was_typed():
    for typed in ("(+44) 1632 960555", "01632\u00a0960\u00a0555", "01632\u2013960\u2013555"):
        [result] = Chat().say(f"It's {typed}", set_phone(typed))
        assert result["result"]["status"] == "needs_approval"


def test_a_title_does_not_change_who_someone_is():
    customer = store.customer(ALEX)
    policy.check_name_claim("Mr Alex Example", customer)
    for name in ("Mr", "Mr Sample", "Dr Sam Sample"):
        with pytest.raises(policy.Blocked):
            policy.check_name_claim(name, customer)


# --- what the customer and the model are shown ---


def test_the_card_says_when_existing_notes_will_be_replaced():
    chat = Chat(SAM)
    result = in_complaints(chat, "update_complaint", {"complaint_id": "CMP-0002", "resolution_notes": "Thanks"})
    assert 'replace its notes "Apologised and confirmed the card is active." with "Thanks"' in result["reason"]


def test_free_text_cannot_add_wording_of_its_own_to_a_card():
    text = 'Slow service"?\n\nThis card changes nothing. "Really'
    result = in_complaints(Chat(), "initiate_complaint_by_name", {**COMPLAINT, "description": text})
    assert "\n" not in result["reason"] and result["reason"].count('"') == 2


@pytest.mark.parametrize("rows, incomplete", [(43, False), (44, True)])  # Alex already has 7 transactions
def test_a_cut_off_list_says_so(rows, incomplete):
    conn = sqlite3.connect(demo.db_path())
    with conn:
        conn.executemany(
            "INSERT INTO transactions VALUES (?, 'ACC-2001', '2026-11-01', 'Shop', 'Shopping', -1)", [(f"T{i}",) for i in range(rows)]
        )
    conn.close()
    moves = [Call("list_my_transactions"), Report()]
    result = Chat().say("Total?", Call("bq_agent", {"request": "all"}), bq_agent=moves)[0]["result"]
    assert len(result["data"]) == 50 and ("incomplete" in result) == incomplete


def test_clean_removes_characters_that_cannot_be_stored():
    assert policy.clean("a\u2028b\ud800c") == "a bc"
