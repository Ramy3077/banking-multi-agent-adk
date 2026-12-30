"""Append-only record of every guarded tool decision, one JSON object per line.

It records who, which tool, which rule and the outcome. It does not copy names, full phone numbers or free text.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / ".audit" / "audit.jsonl"


def path() -> Path:
    return Path(os.environ.get("BANK_AUDIT_PATH", DEFAULT_PATH))


def _redact(key: str, value):
    if value is None or key in ("category", "status", "start_date", "end_date"):
        return value if value is None else str(value)[:40]
    if key in ("transaction_id", "complaint_id"):
        return re.sub(r"[^\w-]", "?", str(value))[:64]
    if "phone" in key:
        return "…" + re.sub(r"\D", "", str(value))[-3:]
    return f"<{len(str(value))} characters>"


def write(tool_context, tool: str, outcome: str, *, customer_id=None, control=None, reason=None, args=None) -> None:
    """Raises if the record cannot be written. Callers must treat that as a refusal."""
    record = {
        "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "session": tool_context.session.id,
        "invocation": tool_context.invocation_id,
        "call": tool_context.function_call_id,
        "agent": tool_context.agent_name,
        "customer_id": customer_id,
        "tool": str(tool)[:80],
        "outcome": outcome,
        "control": control,
        "reason": reason,
        "args": {str(k)[:40]: _redact(str(k), v) for k, v in (args or {}).items()},
    }
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
