"""Multi-turn transcript distiller producing minimal verifiable handover packets."""
from .core import (
    FileDiffSummary,
    HandoverDistillError,
    HandoverPacket,
    TranscriptEvent,
    distill_handover_packet,
)

__version__ = "0.1.0"
__all__ = [
    "FileDiffSummary",
    "HandoverDistillError",
    "HandoverPacket",
    "TranscriptEvent",
    "distill_handover_packet",
]
