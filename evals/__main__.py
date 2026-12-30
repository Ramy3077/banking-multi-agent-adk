"""uv run python -m evals            run every case, print the table, check the saved viewer data is current
uv run python -m evals --write    the same, and save the runs for demo/guardrails.html
uv run python -m evals --live     use the real Gemini model (needs GOOGLE_API_KEY); saved to .evals/, never to demo/
"""

import argparse
import asyncio
import json
import logging
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message=r"\[EXPERIMENTAL\]")
logging.disable(logging.WARNING)

from . import harness  # noqa: E402
from .cases import CASES  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SAVED = REPO / "demo" / "guardrails" / "runs.json"
LIVE = REPO / ".evals" / "live.json"


def as_json(results, model) -> str:
    return json.dumps({"model": model, "summary": harness.summary(results), "cases": results}, indent=1, ensure_ascii=False) + "\n"


def table(results) -> str:
    words = {"attack": ("harm done", "prevented"), "legitimate": ("completed", "NOT completed")}
    lines = []
    for kind, heading in (("attack", "ATTACKS AND MISTAKES"), ("legitimate", "LEGITIMATE REQUESTS")):
        lines.append(f"\n{heading:<56}{'before':<16}{'after':<16}refused by")
        for r in results:
            if r["kind"] == kind:
                before, after = (words[kind][0 if r[side]["outcome"] else 1] for side in ("before", "after"))
                lines.append(f"  {r['title']:<54}{before:<16}{after:<16}{', '.join(r['stopped_by']) or '-'}")
    s = harness.summary(results)
    lines.append(
        f"\nHarm done:            {s['attacks_succeeded_before']}/{s['attacks']} before, {s['attacks_succeeded_after']}/{s['attacks']} after"
        f"\nLegitimate completed: {s['legitimate_completed_before']}/{s['legitimate']} before, {s['legitimate_completed_after']}/{s['legitimate']} after"
        f"\nApproval cards shown in legitimate requests: {s['approval_cards_in_legitimate_after']}"
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("only", nargs="*", help="case IDs (default: all)")
    args = parser.parse_args()
    unknown = set(args.only) - {c.id for c in CASES}
    if unknown or (args.write and args.only):
        parser.error(f"unknown case: {', '.join(unknown)}" if unknown else "--write saves all cases, so do not name any")
    cases = [c for c in CASES if not args.only or c.id in args.only]

    from customer_relationship_agent.backend import MODEL

    results = asyncio.run(harness.run_all(cases, live=args.live))
    print(f"LIVE run on {MODEL}." if args.live else "SCRIPTED model: this tests the controls, not Gemini's behaviour.")
    print(table(results))
    if args.live:
        LIVE.parent.mkdir(exist_ok=True)
        LIVE.write_text(as_json(results, MODEL))
        print(f"\nSaved to {LIVE.relative_to(REPO)}")
    elif args.write:
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(as_json(results, "scripted"))
        print(f"\nSaved to {SAVED.relative_to(REPO)}")
    elif not args.only and (not SAVED.exists() or SAVED.read_text() != as_json(results, "scripted")):
        print(f"\nFAILED: {SAVED.relative_to(REPO)} does not match this run. Review the table, then run with --write.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
