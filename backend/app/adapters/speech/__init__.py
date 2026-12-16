"""Local-only speech adapter contracts."""

from .faster_whisper import (
    ASRReadiness,
    FasterWhisperAdapter,
    LocalTranscript,
    LocalTranscriptSegment,
)

__all__ = [
    "ASRReadiness",
    "FasterWhisperAdapter",
    "LocalTranscript",
    "LocalTranscriptSegment",
]
