"""Read audio metadata from bytes; anything that does not decode is quarantined.

PyAV is already in the CVAT server image (CVAT reads audio and video with it),
so the Hub needs no extra dependency. The probe decodes the first packets as
well as reading the container header, because a renamed text file or a
truncated upload can carry a plausible header and still fail to play.
"""

import io
from dataclasses import dataclass
from pathlib import PurePosixPath

from storage_api.errors import AudioProbeError
from storage_client.image_paths import (
    AUDIO_SUFFIXES,  # shared with the CLI so both accept the same files
)

# Container format reported by FFmpeg -> MIME type served to the browser.
FORMAT_MEDIA_TYPES = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "mov,mp4,m4a,3gp,3g2,mj2": "audio/mp4",
    "aac": "audio/aac",
    "asf": "audio/x-ms-wma",
    "matroska,webm": "audio/webm",
}

# Packets decoded to prove the stream is playable, not just well labelled.
DECODE_CHECK_FRAMES = 3


@dataclass(frozen=True)
class AudioProbe:
    mime: str
    duration_ms: int
    sample_rate: int
    channels: int
    codec: str
    bit_rate: int | None


def is_audio_name(name: str) -> bool:
    return PurePosixPath(name.lower()).suffix in AUDIO_SUFFIXES


def probe_audio(content: bytes) -> AudioProbe:
    import av  # lazy: keeps image-only tooling importable without PyAV

    try:
        with av.open(io.BytesIO(content), mode="r") as container:
            if not container.streams.audio:
                raise AudioProbeError("corrupt:no_audio_stream")
            stream = container.streams.audio[0]
            decoded, duration_ms = _scan(container, stream)
            if decoded == 0:
                raise AudioProbeError("corrupt:no_audio_frames")
            sample_rate = int(stream.codec_context.sample_rate or stream.sample_rate or 0)
            channels = int(stream.codec_context.channels or 0)
            format_name = container.format.name
            bit_rate = int(container.bit_rate or stream.bit_rate or 0) or None
            codec = stream.codec_context.name
    except AudioProbeError:
        raise
    except Exception as error:  # every decoder failure means "corrupt"
        raise AudioProbeError(f"corrupt:{type(error).__name__}") from error
    if duration_ms <= 0:
        raise AudioProbeError("corrupt:zero_duration")
    if sample_rate <= 0 or channels <= 0:
        raise AudioProbeError("corrupt:missing_stream_parameters")
    return AudioProbe(
        mime=FORMAT_MEDIA_TYPES.get(format_name, f"audio/{format_name.split(',')[0]}"),
        duration_ms=duration_ms,
        sample_rate=sample_rate,
        channels=channels,
        codec=codec,
        bit_rate=bit_rate,
    )


def _scan(container, stream) -> tuple[int, int]:
    """Decode the first frames and measure duration from packet timestamps.

    Header durations are estimates: Ogg and VBR MP3 headers can be far off, so
    the length comes from the last packet's end. Demuxing reads packets without
    decoding them, which keeps a long recording cheap to probe.
    """
    decoded = 0
    first: int | None = None
    end = 0
    for packet in container.demux(stream):
        if packet.pts is not None:
            first = packet.pts if first is None else min(first, packet.pts)
            end = max(end, packet.pts + (packet.duration or 0))
        if decoded < DECODE_CHECK_FRAMES:
            decoded += sum(1 for frame in packet.decode() if frame.samples > 0)
    if first is not None and end > first and stream.time_base is not None:
        return decoded, round(float((end - first) * stream.time_base) * 1000)
    if container.duration is not None:
        # Container duration is in AV_TIME_BASE (microseconds).
        return decoded, round(container.duration / 1000)
    return decoded, 0
