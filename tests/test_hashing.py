import hashlib
import os

from relictindex import config, hashing


def test_record_id_for_path_is_stable_sha1():
    p = "/home/user/projects/thing.py"
    expected = hashlib.sha1(p.encode("utf-8", "surrogateescape")).hexdigest()
    assert hashing.record_id_for_path(p) == expected
    # Stable across repeated calls.
    assert hashing.record_id_for_path(p) == hashing.record_id_for_path(p)


def test_record_id_for_path_differs_per_path():
    assert hashing.record_id_for_path("/a") != hashing.record_id_for_path("/b")


def test_content_hash_matches_sha256_of_bytes(tmp_path):
    f = tmp_path / "file.txt"
    data = b"hello relict\n" * 100
    f.write_bytes(data)
    expected = hashlib.sha256(data).hexdigest()
    assert hashing.content_hash(f, f.stat().st_size) == expected


def test_content_hash_returns_none_when_over_max_hash_bytes(tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"x")
    # Report a size above the cap even though the real file is tiny --
    # content_hash must trust the size argument, not re-stat the file.
    assert hashing.content_hash(f, config.MAX_HASH_BYTES + 1) is None


def test_content_hash_returns_none_on_unreadable_file(tmp_path):
    f = tmp_path / "gone.bin"
    # Never created -> open() raises OSError, which content_hash must swallow.
    assert hashing.content_hash(f, 10) is None


def test_content_hash_handles_multi_chunk_reads(tmp_path):
    f = tmp_path / "multichunk.bin"
    data = os.urandom(65536 * 3 + 123)  # forces several 65536-byte read() iterations
    f.write_bytes(data)
    expected = hashlib.sha256(data).hexdigest()
    assert hashing.content_hash(f, len(data)) == expected
