"""
Unit tests for StreamEngine range parsing and local file streaming.
"""

import pytest
from pathlib import Path
from core.stream_engine import StreamEngine


def test_parse_range_header():
    file_size = 1000

    # No range header
    s, e = StreamEngine.parse_range_header(None, file_size)
    assert s == 0
    assert e == 999

    # Valid range
    s, e = StreamEngine.parse_range_header("bytes=0-499", file_size)
    assert s == 0
    assert e == 499

    # Range from offset to end
    s, e = StreamEngine.parse_range_header("bytes=500-", file_size)
    assert s == 500
    assert e == 999

    # Range exceeding file size clamped
    s, e = StreamEngine.parse_range_header("bytes=900-2000", file_size)
    assert s == 900
    assert e == 999


def test_stream_local_file(tmp_path):
    test_file = tmp_path / "sample.mp4"
    data = b"0123456789" * 1000  # 10,000 bytes
    test_file.write_bytes(data)

    class DummyEngine:
        pass

    engine = StreamEngine.__new__(StreamEngine)
    chunks = list(engine.stream_local_file(str(test_file), 100, 499))
    concatenated = b"".join(chunks)

    assert len(concatenated) == 400
    assert concatenated == data[100:500]
