"""AUD-088 review: STRAT_SIR / STRAT_BODYX decode is bounded during expansion, not after."""

from __future__ import annotations

import struct
import tracemalloc

import pytest

from foldlock.engine import TETHERS, fold_bytes, unfold_bytes
from foldlock.sir import decode_bodyx, decode_sir, encode_bodyx
from foldlock.uni1 import STRAT_BODYX, STRAT_SIR, STRAT_TETH_PEER, unfold_uni1_payload

WID = max(range(len(TETHERS)), key=lambda i: len(TETHERS[i]))
OP = bytes([0xFF, 3, WID])  # tether word with leading+trailing space, ~10 bytes out per 3 in


def _sir_bomb(ops: int) -> bytes:
    return bytes([0, 0]) + OP * ops


def _bodyx_bomb(chunks: int, ops_per_chunk: int) -> bytes:
    body = OP * ops_per_chunk
    out = struct.pack("<H", chunks)
    for _ in range(chunks):
        out += struct.pack("<BI", 1, len(body)) + body
    return out


def _peak(fn) -> int:
    tracemalloc.start()
    try:
        with pytest.raises(ValueError, match="max_output_bytes"):
            fn()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return peak


def test_bodyx_multichunk_aborts_early_with_small_cap():
    payload = _bodyx_bomb(20, 8000)  # ~1.6 MiB decoded if unbounded
    assert len(decode_bodyx(payload)) > 1_000_000
    peak = _peak(lambda: unfold_uni1_payload({"strategy_id": STRAT_BODYX}, payload, max_output_bytes=10))
    assert peak < 256 * 1024, peak
    peak = _peak(lambda: decode_bodyx(payload, max_output_bytes=10))
    assert peak < 256 * 1024, peak


def test_bodyx_literal_chunks_counted_against_budget():
    lit = b"x" * 1000
    payload = struct.pack("<H", 5) + b"".join(struct.pack("<BI", 0, len(lit)) + lit for _ in range(5))
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_bodyx(payload, max_output_bytes=1500)
    assert decode_bodyx(payload, max_output_bytes=5000) == "x" * 5000


@pytest.mark.parametrize("strat", [STRAT_SIR, STRAT_TETH_PEER])
def test_sir_aborts_early_with_small_cap(strat):
    payload = _sir_bomb(200_000)  # ~2 MiB decoded if unbounded
    assert len(decode_sir(payload)) > 1_000_000
    peak = _peak(lambda: unfold_uni1_payload({"strategy_id": strat}, payload, max_output_bytes=10))
    assert peak < 256 * 1024, peak


def test_sir_literal_and_number_paths_bounded():
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_sir(bytes([0, 0]) + b"a" * 100, max_output_bytes=10)
    num = bytes([0, 0]) + bytes([0xFF, 0xFA, 1]) + struct.pack("<I", 1234567890)
    assert decode_sir(num) == "1234567890"
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_sir(num, max_output_bytes=5)


def test_valid_roundtrips_unchanged_with_and_without_caps():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    samples = [(root / "examples" / "PROSE.txt").read_bytes(), (root / "examples" / "VECTORS.txt").read_bytes()]
    para = ("the quick brown fox jumps over the lazy dog and so on \n\n") * 30
    samples.append(para.encode())
    for raw in samples:
        blob, _ = fold_bytes(raw, name="s.txt")
        out, _ = unfold_bytes(blob)
        assert out == raw
    body, _ = encode_bodyx(para)
    text = decode_bodyx(body)
    assert text == para
    assert decode_bodyx(body, max_output_bytes=len(para.encode())) == para
    with pytest.raises(ValueError, match="max_output_bytes"):
        decode_bodyx(body, max_output_bytes=len(para.encode()) - 1)
