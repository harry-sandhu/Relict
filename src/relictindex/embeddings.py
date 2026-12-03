"""Optional semantic search layer, on top of (never instead of) the FTS5
keyword search in db.py. This is the one deliberate exception to Relict's
"no network, ever" rule: generating an embedding needs a model, and the
first time this runs on a machine, sentence-transformers downloads that
model (~80MB) from Hugging Face. After that one download it's cached
locally and every future embed/search call runs fully offline.

Nothing here runs unless the user explicitly installs the `embeddings`
extra and explicitly runs `relict embed` or `relict search --semantic`.
A plain `relict scan` or `relict search` never touches this module.
"""
from __future__ import annotations

import struct
import sys
import time
from dataclasses import dataclass

MODEL_NAME = "all-MiniLM-L6-v2"

_model = None  # process-local cache: load the model at most once per run


class EmbeddingsUnavailable(RuntimeError):
    """Raised when sentence-transformers isn't installed."""


def _get_model():
    global _model
    if _model is not None:
        return _model
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as e:
        raise EmbeddingsUnavailable(
            "Semantic search needs the 'embeddings' extra, which isn't installed. "
            "Run: pip install 'relictindex[embeddings]'"
        ) from e
    print(
        f"Loading sentence-transformers model '{MODEL_NAME}' "
        "(downloads ~80MB from Hugging Face the first time this runs on this "
        "machine, then it's cached locally and every run after this is fully "
        "offline)...",
        file=sys.stderr,
    )
    _model = SentenceTransformer(MODEL_NAME)
    return _model


def embed_text(text: str) -> list[float]:
    """Embed one piece of text into a vector. Raises EmbeddingsUnavailable
    if sentence-transformers isn't installed."""
    model = _get_model()
    vector = model.encode(text)
    return [float(x) for x in vector]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Pure function, no model needed -- safe to call on any two vectors
    of matching length, e.g. in tests, without sentence-transformers."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def pack_vector(vector: list[float]) -> bytes:
    """Serialize a vector to bytes for storage, no third-party dependency needed."""
    return struct.pack(f"{len(vector)}f", *vector)


def unpack_vector(blob: bytes) -> list[float]:
    """Inverse of pack_vector."""
    count = len(blob) // 4
    return list(struct.unpack(f"{count}f", blob))


def _record_text(row) -> str:
    """Same fields FTS5 already indexes (see db.rebuild_fts): name,
    description, and capabilities, concatenated into one string for
    embedding. capabilities is stored as a JSON array (see db.upsert_record)
    and decoded here rather than embedding the raw "[]"/"[\"x\"]" text."""
    import json

    capabilities_raw = row["capabilities"]
    try:
        capabilities = json.loads(capabilities_raw) if capabilities_raw else []
    except (TypeError, ValueError):
        capabilities = []
    parts = [row["name"] or "", row["description"] or "", " ".join(capabilities)]
    return " ".join(p for p in parts if p).strip()


@dataclass
class EmbedSummary:
    embedded: int = 0
    skipped_already_embedded: int = 0
    skipped_empty_text: int = 0
    duration_s: float = 0.0


def generate_for_index(conn, force: bool = False) -> EmbedSummary:
    """Embed every non-missing record that doesn't already have a
    current-model embedding (or every record, if force=True). Incremental
    by default: a record already embedded with MODEL_NAME is skipped."""
    from . import db as db_mod

    start = time.time()
    summary = EmbedSummary()
    rows = conn.execute("SELECT * FROM records WHERE scan_status != 'missing'").fetchall()
    for row in rows:
        if not force and db_mod.has_embedding(conn, row["id"], MODEL_NAME):
            summary.skipped_already_embedded += 1
            continue
        text = _record_text(row)
        if not text:
            summary.skipped_empty_text += 1
            continue
        vector = embed_text(text)
        db_mod.upsert_embedding(conn, row["id"], MODEL_NAME, vector)
        summary.embedded += 1
    conn.commit()
    summary.duration_s = time.time() - start
    return summary


def semantic_search(conn, query: str, limit: int = 25) -> list[tuple[object, float]]:
    """Embed `query` and rank all stored embeddings by cosine similarity.
    Returns (record row, score) pairs, best first. Raises EmbeddingsUnavailable
    if sentence-transformers isn't installed; returns [] if no embeddings
    have been generated yet (caller distinguishes via db.count_embeddings)."""
    from . import db as db_mod

    query_vector = embed_text(query)
    scored = []
    for record_id, vector in db_mod.iter_embeddings(conn, MODEL_NAME):
        score = cosine_similarity(query_vector, vector)
        scored.append((record_id, score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    out = []
    for record_id, score in scored[:limit]:
        row = db_mod.get_record(conn, record_id)
        if row is not None:
            out.append((row, score))
    return out
