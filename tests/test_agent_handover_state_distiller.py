import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agent_handover_state_distiller import (
    HandoverDistillError,
    TranscriptEvent,
    distill_handover_packet,
)
from agent_handover_state_distiller.cli import main


class TestAgentHandoverStateDistiller(unittest.TestCase):
    def test_extracts_goal_and_imperative_constraints(self):
        events = [
            TranscriptEvent(0, "user", "goal", "Build CSV exporter"),
            TranscriptEvent(1, "user", "message", "Please run fast. MUST quote strings. NEVER load entire table into RAM."),
        ]
        pkt = distill_handover_packet(events)
        self.assertEqual(pkt.goal, "Build CSV exporter")
        self.assertEqual(len(pkt.constraints), 2)
        self.assertTrue(any("MUST quote strings" in c for c in pkt.constraints))

    def test_consolidates_multiple_edits_per_file(self):
        events = [
            TranscriptEvent(1, "assistant", "file_edit", "Initial stub", file_path="app/main.py"),
            TranscriptEvent(2, "assistant", "file_edit", "Added error handler", file_path="app/main.py"),
            TranscriptEvent(3, "assistant", "file_edit", "Added unit test", file_path="tests/test_main.py"),
        ]
        pkt = distill_handover_packet(events)
        self.assertEqual(len(pkt.file_diffs), 2)
        self.assertEqual(pkt.file_diffs[0].edit_count, 2)
        self.assertEqual(pkt.file_diffs[0].latest_summary, "Added error handler")

    def test_resolves_blockers_when_matching_command_passes(self):
        events = [
            TranscriptEvent(1, "tool", "blocker", "TypeError in parser", target="tests/test_p.py", status="open"),
            TranscriptEvent(2, "tool", "command", "unittest tests/test_p.py ok", target="tests/test_p.py", status="passed"),
            TranscriptEvent(3, "tool", "blocker", "Missing API key env", target="env", status="open"),
        ]
        pkt = distill_handover_packet(events)
        self.assertEqual(pkt.open_blockers, ("Missing API key env",))
        self.assertEqual(pkt.resolved_blockers, ("TypeError in parser",))

    def test_achieves_compression_on_noisy_transcript(self):
        events = [
            TranscriptEvent(1, "user", "goal", "Fix bug"),
            TranscriptEvent(2, "assistant", "message", "Thinking through many irrelevant logs " * 40),
            TranscriptEvent(3, "assistant", "decision", "Use stdlib sqlite3"),
        ]
        pkt = distill_handover_packet(events)
        self.assertGreater(pkt.compression_ratio, 0.5)
        self.assertIn("## Key Decisions", pkt.render_markdown())

    def test_invalid_events_raise_handover_error(self):
        with self.assertRaises(HandoverDistillError):
            distill_handover_packet([])
        with self.assertRaises(HandoverDistillError):
            TranscriptEvent(-1, "user", "goal", "bad turn")
        with self.assertRaises(HandoverDistillError):
            TranscriptEvent(1, "user", "unknown_kind", "bad kind")
        with self.assertRaises(HandoverDistillError):
            distill_handover_packet([TranscriptEvent(1, "assistant", "file_edit", "missing path")])

    def test_cli_demo_and_input(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--demo", "--json"])
        self.assertEqual(rc, 0)
        demo = json.loads(buf.getvalue())
        self.assertEqual(len(demo["resolved_blockers"]), 1)
        self.assertEqual(len(demo["open_blockers"]), 1)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tx.json"
            p.write_text(json.dumps({
                "events": [{"turn_index": 0, "role": "user", "kind": "goal", "content": "Ship feature"}]
            }), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = main(["--input", str(p), "--json"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["goal"], "Ship feature")
