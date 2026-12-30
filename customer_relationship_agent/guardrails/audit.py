"""Append-only record of every guarded tool decision, one JSON object per line.

It records who, which tool, which rule and the outcome. It does not copy names, full phone numbers or free text.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from . import policy

DEFAULT_PATH = Path(__file__).resolve().parents[2] / ".audit" / "audit.jsonl"


def path() -> Path:
    return Path(os.environ.get("BANK_AUDIT_PATH", DEFAULT_PATH))


# The model chooses every argument, so a value is copied only if it has the shape that argument should have.
_DATE = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII)
_ID = re.compile(r"(?:[A-Za-z]{2,8}[-_])?\d{1,9}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.ASCII)
_COPIED = {
    "category": re.compile("|".join(policy.CATEGORIES), re.IGNORECASE),
    "status": re.compile("|".join(policy.STATUSES), re.IGNORECASE),
    "start_date": _DATE,
    "end_date": _DATE,
    "transaction_id": _ID,
    "complaint_id": _ID,
}
_OTHER_ARGS = {"customer_name", "new_phone_number", "description", "resolution_notes", "text_query", "request"}


def _redact(key: str, value):
    if value is None:
        return None
    text = str(value)
    if key == "new_phone_number":
        return "..." + re.sub(r"\D", "", text, flags=re.ASCII)[-3:]
    if key in _COPIED and _COPIED[key].fullmatch(text):
        return text
    return f"<{len(text)} characters>"


def _redact_args(args: dict) -> dict:
    known = {k: _redact(k, v) for k, v in args.items() if k in _COPIED or k in _OTHER_ARGS}
    unexpected = len(args) - len(known)  # their names are free text too
    return {**known, "unexpected arguments": unexpected} if unexpected else known


def write(tool_context, tool: str, outcome: str, *, customer_id=None, control=None, reason=None, args=None) -> None:
    """Raises if the record cannot be written. Callers must treat that as a refusal."""
    record = {
        "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "session": tool_context.session.id,
        "invocation": tool_context.invocation_id,
        "call": tool_context.function_call_id,
        "agent": tool_context.agent_name,
        "customer_id": customer_id,
        "tool": tool if re.fullmatch(r"[A-Za-z_]{1,64}", str(tool)) else f"<{len(str(tool))} characters>",
        "outcome": outcome,
        "control": control,
        "reason": reason,
        "args": _redact_args(args or {}),
    }
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(record) + "\n")
