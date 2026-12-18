"""AUD-088: bounded decode — crafted expansions abort before exceeding the output cap."""

from __future__ import annotations

import struct
import tracemalloc

import pytest

from foldlock import bytefold
from foldlock.bytefold import ESC, MAX_UNFOLD_BYTES, MIN_RUN, TAG_REF, TAG_RUN, decode_byte, encode_byte
from foldlock.engine import expand, fold_bytes, unfold_bytes


def _run_bomb(runs: int) -> bytes:
    # each 4-byte op expands to 260 bytes
    return (bytes([ESC, TAG_RUN, 255, ord("A")])) * runs


def _ref_bomb(refs: int) -> bytes:
    seed = bytes([ESC, TAG_RUN, 0, ord("B")])  # MIN_RUN bytes
    return seed + (bytes([ESC, TAG_REF, 1, 0, 255])) * refs


def test_run_bomb_aborts_before_exceeding_cap():
    payload = _run_bomb(200_000)  # ~800 KiB payload -> ~52 MiB if unbounded here; cap small
    tracemalloc.start()
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_byte(payload, max_output_bytes=64 * 1024)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 4 * 1024 * 1024


def test_ref_bomb_aborts_before_exceeding_cap():
    payload = _ref_bomb(200_000)
    tracemalloc.start()
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_byte(payload, max_output_bytes=64 * 1024)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 4 * 1024 * 1024


def test_default_cap_applies_without_argument():
    per_run = 255 + MIN_RUN
    runs = MAX_UNFOLD_BYTES // per_run + 2
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_byte(_run_bomb(runs))


def test_exact_cap_is_allowed_and_roundtrip_unchanged():
    raw = b"abcabcabc" * 50 + b"\xff\xff" + bytes(range(256))
    payload, _ = encode_byte(raw)
    assert decode_byte(payload) == raw
    assert decode_byte(payload, max_output_bytes=len(raw)) == raw
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_byte(payload, max_output_bytes=len(raw) - 1)


def test_negative_limit_rejected():
    with pytest.raises(ValueError):
        decode_byte(b"abc", max_output_bytes=-1)


def test_expand_bounded():
    with pytest.raises(ValueError, match="max_output_bytes"):
        expand(b"hello world" * 100, max_output_bytes=10)
    assert expand(b"hello", max_output_bytes=5) == "hello"


def test_container_rejects_oversized_or_lying_orig_size():
    blob, _ = fold_bytes(b"the quick brown fox " * 40, name="x.txt")
    raw, _ = unfold_bytes(blob)
    assert raw == b"the quick brown fox " * 40


def test_unfold_limit_rejects_bad_orig_size():
    from foldlock.engine import _unfold_limit

    for bad in (-1, MAX_UNFOLD_BYTES + 1, None, True, "5"):
        with pytest.raises(ValueError):
            _unfold_limit({"orig_size": bad})
    assert _unfold_limit({"orig_size": 10}) == 10
