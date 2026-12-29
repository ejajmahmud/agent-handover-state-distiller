"""Distills noisy multi-turn agent transcripts into compact, verifiable handover packets."""
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple


ALLOWED_KINDS = frozenset({"goal", "constraint", "file_edit", "command", "blocker", "decision", "message"})
IMPERATIVE_SENTENCE_RE = re.compile(r"[^.!?\n]*\b(?:MUST(?:\s+NOT)?|NEVER|DO\s+NOT|REQUIRED|ALWAYS)\b[^.!?\n]*[.!?]?", re.IGNORECASE)


class HandoverDistillError(ValueError):
    """Raised when transcript events are empty or malformed."""


@dataclass(frozen=True)
class TranscriptEvent:
    """Single structured turn event from a parent agent transcript."""

    turn_index: int
    role: str
    kind: str
    content: str
    file_path: str = ""
    target: str = ""
    status: str = ""

    def __post_init__(self) -> None:
        if self.turn_index < 0:
            raise HandoverDistillError("turn_index must be >= 0.")
        if self.kind not in ALLOWED_KINDS:
            raise HandoverDistillError(f"Invalid event kind '{self.kind}'. Allowed: {sorted(ALLOWED_KINDS)}")
        if not isinstance(self.content, str) or not self.content.strip():
            raise HandoverDistillError("TranscriptEvent content must be non-empty.")


@dataclass(frozen=True)
class FileDiffSummary:
    """Consolidated state for a single modified file."""

    file_path: str
    edit_count: int
    last_turn: int
    latest_summary: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "edit_count": self.edit_count,
            "last_turn": self.last_turn,
            "latest_summary": self.latest_summary,
        }


@dataclass(frozen=True)
class HandoverPacket:
    """Minimal verifiable state packet for clean subagent handoff."""

    goal: str
    constraints: Tuple[str, ...]
    decisions: Tuple[str, ...]
    file_diffs: Tuple[FileDiffSummary, ...]
    open_blockers: Tuple[str, ...]
    resolved_blockers: Tuple[str, ...]
    verification_commands: Tuple[str, ...]
    source_turns: int
    raw_tokens: int
    packet_tokens: int
    compression_ratio: float

    def render_markdown(self) -> str:
        lines = [f"## Goal\n{self.goal or '(unspecified)'}"]
        if self.constraints:
            lines.append("## Constraints\n" + "\n".join(f"- {c}" for c in self.constraints))
        if self.decisions:
            lines.append("## Key Decisions\n" + "\n".join(f"- {d}" for d in self.decisions))
        if self.file_diffs:
            lines.append("## Modified Files\n" + "\n".join(f"- `{f.file_path}` ({f.edit_count}x, turn {f.last_turn}): {f.latest_summary}" for f in self.file_diffs))
        if self.open_blockers:
            lines.append("## Open Blockers\n" + "\n".join(f"- {b}" for b in self.open_blockers))
        if self.verification_commands:
            lines.append("## Verification\n" + "\n".join(f"- `{cmd}`" for cmd in self.verification_commands))
        return "\n\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "constraints": list(self.constraints),
            "decisions": list(self.decisions),
            "file_diffs": [f.to_dict() for f in self.file_diffs],
            "open_blockers": list(self.open_blockers),
            "resolved_blockers": list(self.resolved_blockers),
            "verification_commands": list(self.verification_commands),
            "source_turns": self.source_turns,
            "raw_tokens": self.raw_tokens,
            "packet_tokens": self.packet_tokens,
            "compression_ratio": round(self.compression_ratio, 4),
            "markdown": self.render_markdown(),
        }


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def distill_handover_packet(events: Sequence[TranscriptEvent]) -> HandoverPacket:
    """Distill ordered transcript events into a minimal verifiable HandoverPacket."""
    if not events:
        raise HandoverDistillError("At least one TranscriptEvent is required.")

    ordered = sorted(events, key=lambda e: e.turn_index)
    goal = ""
    constraints: List[str] = []
    seen_constraints = set()
    decisions: List[str] = []
    seen_decisions = set()
    file_map: Dict[str, Tuple[int, int, str]] = {}
    blockers: Dict[str, Tuple[str, bool]] = {}
    verifications: List[str] = []

    raw_chars = 0
    for idx, ev in enumerate(ordered):
        raw_chars += len(ev.content)
        text = ev.content.strip()

        if ev.kind == "goal":
            goal = text
        elif not goal and ev.role == "user" and ev.kind == "message":
            goal = text

        if ev.kind == "constraint":
            if text not in seen_constraints:
                seen_constraints.add(text)
                constraints.append(text)
        elif ev.role in ("user", "system", "developer"):
            for m in IMPERATIVE_SENTENCE_RE.finditer(text):
                cand = m.group(0).strip()
                if cand and cand not in seen_constraints:
                    seen_constraints.add(cand)
                    constraints.append(cand)

        if ev.kind == "decision" and text not in seen_decisions:
            seen_decisions.add(text)
            decisions.append(text)

        if ev.kind == "file_edit":
            fpath = ev.file_path.strip() or ev.target.strip()
            if not fpath:
                raise HandoverDistillError(f"file_edit at turn {ev.turn_index} requires file_path or target.")
            prev_count = file_map[fpath][0] if fpath in file_map else 0
            file_map[fpath] = (prev_count + 1, ev.turn_index, text)

        if ev.kind == "blocker":
            key = (ev.target or ev.file_path or f"blocker_{idx}").strip().lower()
            resolved = ev.status.lower() == "resolved"
            blockers[key] = (text, resolved)
        elif ev.kind == "command":
            if ev.status.lower() in ("passed", "resolved", "ok"):
                verifications.append(text)
                tkey = (ev.target or ev.file_path).strip().lower()
                if tkey and tkey in blockers:
                    btext, _ = blockers[tkey]
                    blockers[tkey] = (btext, True)

    file_diffs = tuple(
        FileDiffSummary(file_path=fp, edit_count=cnt, last_turn=lt, latest_summary=desc)
        for fp, (cnt, lt, desc) in sorted(file_map.items(), key=lambda kv: kv[1][1])
    )
    open_blockers = tuple(txt for txt, is_res in blockers.values() if not is_res)
    resolved_blockers = tuple(txt for txt, is_res in blockers.values() if is_res)

    raw_tokens = max(1, (raw_chars + 3) // 4)
    prelim = HandoverPacket(
        goal=goal,
        constraints=tuple(constraints),
        decisions=tuple(decisions),
        file_diffs=file_diffs,
        open_blockers=open_blockers,
        resolved_blockers=resolved_blockers,
        verification_commands=tuple(verifications),
        source_turns=len(ordered),
        raw_tokens=raw_tokens,
        packet_tokens=0,
        compression_ratio=0.0,
    )
    pkt_tokens = _estimate_tokens(prelim.render_markdown())
    comp_ratio = max(0.0, 1.0 - (pkt_tokens / raw_tokens))
    return HandoverPacket(
        goal=prelim.goal,
        constraints=prelim.constraints,
        decisions=prelim.decisions,
        file_diffs=prelim.file_diffs,
        open_blockers=prelim.open_blockers,
        resolved_blockers=prelim.resolved_blockers,
        verification_commands=prelim.verification_commands,
        source_turns=prelim.source_turns,
        raw_tokens=raw_tokens,
        packet_tokens=pkt_tokens,
        compression_ratio=comp_ratio,
    )
