"""CLI entrypoint for agent-handover-state-distiller."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import HandoverDistillError, TranscriptEvent, distill_handover_packet


def _demo_payload() -> Dict[str, Any]:
    return {
        "events": [
            {"turn_index": 1, "role": "user", "kind": "goal", "content": "Refactor JWT verifier to support key rotation"},
            {"turn_index": 2, "role": "user", "kind": "message", "content": "MUST keep HS256 fallback disabled. NEVER log raw tokens. " + ("chatter " * 60)},
            {"turn_index": 3, "role": "assistant", "kind": "file_edit", "file_path": "auth/jwt.py", "content": "Added JWKS cache"},
            {"turn_index": 4, "role": "tool", "kind": "blocker", "target": "tests/test_jwt.py", "status": "open", "content": "KeyError on kid header"},
            {"turn_index": 5, "role": "assistant", "kind": "file_edit", "file_path": "auth/jwt.py", "content": "Handled missing kid cleanly"},
            {"turn_index": 6, "role": "tool", "kind": "command", "target": "tests/test_jwt.py", "status": "passed", "content": "python -m unittest tests/test_jwt.py (12 passed)"},
            {"turn_index": 7, "role": "tool", "kind": "blocker", "target": "auth/middleware.py", "status": "open", "content": "Update caller timeout config"},
        ]
    }


def _run_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    raw_events = payload.get("events", [])
    if not isinstance(raw_events, list) or not raw_events:
        raise HandoverDistillError("Payload must include non-empty 'events' list.")
    events = [TranscriptEvent(**item) for item in raw_events]
    return distill_handover_packet(events).to_dict()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-handover-state-distiller", description="Distill agent transcripts into handover packets.")
    parser.add_argument("--demo", action="store_true", help="Run built-in handover distillation demo")
    parser.add_argument("--input", type=str, help="Path to JSON events file")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        if args.demo:
            out = _run_payload(_demo_payload())
        elif args.input:
            payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
            out = _run_payload(payload)
        else:
            parser.error("Provide --input <path> or --demo")
            return 2
    except (OSError, json.JSONDecodeError, TypeError, HandoverDistillError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    if args.json or args.demo:
        print(json.dumps(out, indent=2))
    else:
        print(out["markdown"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
