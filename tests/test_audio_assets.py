"""Audio datasets: probing, canonical paths, media-kind guards and transcript contracts."""

import argparse
import io
import json
import math
import wave
from pathlib import Path

import pytest
from storage_api.annotation import assert_task_matches_media
from storage_api.audio_probe import is_audio_name, probe_audio
from storage_api.canonical_paths import canonical_image_hash, canonical_image_path
from storage_api.errors import AnnotationValidationError, AudioProbeError
from storage_api.ingest import RejectedItem, prepare_item
from storage_api.models import CommitItem
from storage_api.task_contracts import validate_records
from storage_client.image_paths import AUDIO_SUFFIXES
from storage_client.uploader import walk_images

DIGEST = "ab" * 32


def wav_bytes(seconds: float = 1.5, rate: int = 16000, channels: int = 1) -> bytes:
    frames = int(seconds * rate)
    samples = b"".join(
        int(8000 * math.sin(2 * math.pi * 440 * index / rate)).to_bytes(2, "little", signed=True) * channels
        for index in range(frames)
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples)
    return buffer.getvalue()


def encoded(format_name: str, codec: str, seconds: float = 2.0, rate: int = 48000) -> bytes:
    av = pytest.importorskip("av")
    import numpy as np

    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format=format_name) as container:
        stream = container.add_stream(codec, rate=rate, layout="mono")
        total, chunk = int(seconds * rate), 1024
        for start in range(0, total, chunk):
            count = min(chunk, total - start)
            tone = np.sin(2 * np.pi * 440 * (np.arange(start, start + count) / rate)).astype(np.float32)
            frame = av.AudioFrame.from_ndarray(tone.reshape(1, -1), format="flt", layout="mono")
            frame.sample_rate, frame.pts = rate, start
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buffer.getvalue()


def test_wav_probe_reads_stream_parameters() -> None:
    pytest.importorskip("av")
    result = probe_audio(wav_bytes(1.5, 16000, 2))
    assert (result.mime, result.duration_ms, result.sample_rate, result.channels) == ("audio/wav", 1500, 16000, 2)


def test_compressed_duration_comes_from_packets_not_the_header() -> None:
    # Ogg headers carry no reliable duration; the probe must measure the stream itself.
    result = probe_audio(encoded("ogg", "flac"))
    assert result.mime == "audio/ogg"
    assert abs(result.duration_ms - 2000) <= 60
    assert result.sample_rate == 48000


@pytest.mark.parametrize("content", [b"not audio at all", b"RIFF\x00\x00\x00\x00WAVEfmt ", b""])
def test_non_audio_and_truncated_files_are_corrupt(content: bytes) -> None:
    pytest.importorskip("av")
    with pytest.raises(AudioProbeError, match="^corrupt:"):
        probe_audio(content)


def test_audio_names_cover_the_supported_formats() -> None:
    for name in ("a.wav", "b.MP3", "dir/c.flac", "d.m4a", "e.ogg", "f.opus", "g.aac"):
        assert is_audio_name(name)
    assert not is_audio_name("photo.jpg")
    assert not is_audio_name("transcript.txt")


def test_canonical_paths_round_trip_for_audio() -> None:
    assert canonical_image_path(DIGEST, "audio/mpeg") == f"audio/{DIGEST}.mp3"
    assert canonical_image_path(DIGEST, "audio/mp4") == f"audio/{DIGEST}.m4a"
    assert canonical_image_hash(f"audio/{DIGEST}.flac") == DIGEST
    assert canonical_image_hash(f"images/{DIGEST}.jpg") == DIGEST
    assert canonical_image_hash(f"audio/{DIGEST}.jpg") is None
    with pytest.raises(AnnotationValidationError):
        canonical_image_path(DIGEST, "audio/x-unknown")


def test_speech_labels_and_media_kind_must_match() -> None:
    assert_task_matches_media("audio", "automatic-speech-recognition")
    assert_task_matches_media("image", "object-detection")
    with pytest.raises(AnnotationValidationError, match="only speech labels"):
        assert_task_matches_media("audio", "object-detection")
    with pytest.raises(AnnotationValidationError, match="need an audio dataset"):
        assert_task_matches_media("image", "automatic-speech-recognition")


def test_transcript_records_accept_jsonl_and_csv() -> None:
    lines = [{"file_name": "a.wav", "text": "Xin chào"}, {"file_name": "b.mp3", "text": ""}]
    jsonl = "\n".join(json.dumps(line, ensure_ascii=False) for line in lines).encode()
    assert validate_records(jsonl, "automatic-speech-recognition", "jsonl") == 2
    csv_content = "file_name,text\na.wav,\"Xin chào, bạn\"\n".encode()
    assert validate_records(csv_content, "automatic-speech-recognition", "csv") == 1
    with pytest.raises(AnnotationValidationError):
        validate_records(b'{"file_name": "a.wav"}\n', "automatic-speech-recognition", "jsonl")


class NoS3:
    def read_landing(self, *_args: object) -> bytes:
        raise AssertionError("a file of the wrong media kind must be rejected before it is read")


@pytest.mark.parametrize(("kind", "name", "reason"), [
    ("image", "call.wav", "unsupported:audio_in_image_dataset"),
    ("audio", "photo.JPG", "unsupported:image_in_audio_dataset"),
])
def test_ingest_rejects_the_other_media_kind(kind: str, name: str, reason: str) -> None:
    item = CommitItem(landing_key="landing/x", original_name=name)
    result = prepare_item(NoS3(), 0, item, 1024, media_kind=kind)
    assert isinstance(result, RejectedItem) and result.reason == reason


def test_cli_scans_only_recordings_in_an_audio_dataset(tmp_path: Path) -> None:
    (tmp_path / "calls").mkdir()
    for name in ("a.wav", "calls/b.MP3", "c.opus", "photo.jpg", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    found = sorted(record.relative_path for record in walk_images(tmp_path, AUDIO_SUFFIXES))
    assert found == ["a.wav", "c.opus", "calls/b.MP3"]
    assert [record.relative_path for record in walk_images(tmp_path)] == ["photo.jpg"]


def test_cli_checks_transcripts_before_upload(tmp_path: Path) -> None:
    from dataset_hub_tools.update_dataset import (
        count_transcripts,
        transcript_format,
    )

    jsonl = tmp_path / "t.jsonl"
    jsonl.write_text('{"file_name": "a.wav", "text": "Xin chào"}\n\n{"file_name": "b.wav", "text": ""}\n', encoding="utf-8")
    assert count_transcripts(jsonl, "jsonl") == 2
    table = tmp_path / "t.csv"
    table.write_text("file_name,text\na.wav,\"Xin chào, bạn\"\n", encoding="utf-8")
    assert count_transcripts(table, "csv") == 1
    assert transcript_format(argparse.Namespace(label_format="coco", labels=table)) == "csv"
    missing = tmp_path / "bad.jsonl"
    missing.write_text('{"file_name": "a.wav"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="no text"):
        count_transcripts(missing, "jsonl")
    with pytest.raises(ValueError, match="JSONL or CSV"):
        transcript_format(argparse.Namespace(label_format="coco", labels=tmp_path / "t.json"))
