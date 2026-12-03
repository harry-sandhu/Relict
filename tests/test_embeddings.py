import sys
import types

import pytest

from relictindex import db as db_mod, embeddings


@pytest.fixture(autouse=True)
def reset_model_cache():
    """embeddings._model is a process-local cache; don't leak a fake model
    between tests."""
    embeddings._model = None
    yield
    embeddings._model = None


def _install_fake_sentence_transformers(monkeypatch, encode_fn=None):
    """Installs a fake sentence_transformers module in sys.modules so
    embeddings._get_model's lazy import succeeds without the real
    dependency or any network access."""
    encode_fn = encode_fn or (lambda text: [float(len(text)), 1.0, 0.0])

    class FakeSentenceTransformer:
        def __init__(self, model_name):
            self.model_name = model_name

        def encode(self, text):
            return encode_fn(text)

    fake_module = types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)


def test_get_model_raises_when_sentence_transformers_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with pytest.raises(embeddings.EmbeddingsUnavailable, match="embeddings.*extra"):
        embeddings.embed_text("hello")


def test_embed_text_uses_fake_model(monkeypatch):
    _install_fake_sentence_transformers(monkeypatch)
    vector = embeddings.embed_text("hello")
    assert vector == [5.0, 1.0, 0.0]


def test_model_is_cached_across_calls(monkeypatch):
    calls = []

    class FakeSentenceTransformer:
        def __init__(self, model_name):
            calls.append(model_name)

        def encode(self, text):
            return [1.0]

    fake_module = types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)
    embeddings.embed_text("a")
    embeddings.embed_text("b")
    assert len(calls) == 1  # model constructed once, not per call


def test_cosine_similarity_identical_vectors_is_one():
    assert embeddings.cosine_similarity([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors_is_zero():
    assert embeddings.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_similarity_opposite_vectors_is_negative_one():
    assert embeddings.cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)


def test_cosine_similarity_mismatched_lengths_is_zero():
    assert embeddings.cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0


def test_cosine_similarity_empty_vectors_is_zero():
    assert embeddings.cosine_similarity([], []) == 0.0


def test_cosine_similarity_zero_vector_is_zero():
    assert embeddings.cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_pack_unpack_vector_round_trip():
    vector = [0.1, -2.5, 3.333333, 0.0]
    packed = embeddings.pack_vector(vector)
    assert isinstance(packed, bytes)
    unpacked = embeddings.unpack_vector(packed)
    assert len(unpacked) == len(vector)
    for a, b in zip(vector, unpacked):
        assert a == pytest.approx(b, abs=1e-6)


def test_record_text_joins_name_description_capabilities():
    row = {"name": "denoiser", "description": "removes noise", "capabilities": '["audio", "dsp"]'}
    assert embeddings._record_text(row) == "denoiser removes noise audio dsp"


def test_record_text_skips_missing_fields():
    row = {"name": None, "description": "only this", "capabilities": None}
    assert embeddings._record_text(row) == "only this"


def test_record_text_empty_when_all_fields_missing():
    row = {"name": None, "description": None, "capabilities": None}
    assert embeddings._record_text(row) == ""


def test_record_text_falls_back_to_empty_on_malformed_capabilities_json():
    row = {"name": "x", "description": None, "capabilities": "not valid json"}
    assert embeddings._record_text(row) == "x"


def _insert_record(conn, record_id, name="thing", description="desc", capabilities=""):
    db_mod.upsert_record(conn, {
        "id": record_id, "path": f"/x/{record_id}", "project_root": None,
        "record_type": "tool", "name": name, "language": None, "extension": None,
        "size_bytes": 10, "mtime": 0.0, "content_hash": None, "description": description,
        "capabilities": [capabilities] if capabilities else [], "dependencies": [],
        "entry_points": [], "invocation": None, "confidence": "high",
        "scan_status": "ok", "warnings": [], "is_executable": 0, "is_symlink": 0,
    })


def test_generate_for_index_embeds_and_skips_empty_text(test_db, monkeypatch):
    _install_fake_sentence_transformers(monkeypatch)
    _insert_record(test_db, "a", name="has text")
    _insert_record(test_db, "b", name=None, description=None, capabilities="")
    summary = embeddings.generate_for_index(test_db)
    assert summary.embedded == 1
    assert summary.skipped_empty_text == 1
    assert db_mod.count_embeddings(test_db, embeddings.MODEL_NAME) == 1


def test_generate_for_index_skips_already_embedded_unless_forced(test_db, monkeypatch):
    _install_fake_sentence_transformers(monkeypatch)
    _insert_record(test_db, "a", name="has text")
    first = embeddings.generate_for_index(test_db)
    assert first.embedded == 1
    second = embeddings.generate_for_index(test_db)
    assert second.embedded == 0
    assert second.skipped_already_embedded == 1
    third = embeddings.generate_for_index(test_db, force=True)
    assert third.embedded == 1


def test_generate_for_index_excludes_missing_records(test_db, monkeypatch):
    _install_fake_sentence_transformers(monkeypatch)
    _insert_record(test_db, "a", name="has text")
    test_db.execute("UPDATE records SET scan_status='missing' WHERE id='a'")
    summary = embeddings.generate_for_index(test_db)
    assert summary.embedded == 0
    assert summary.skipped_already_embedded == 0
    assert summary.skipped_empty_text == 0


def test_semantic_search_ranks_by_similarity(test_db, monkeypatch):
    # Query text and "a"'s text hash to the same length-based fake vector,
    # so "a" should score higher than "b" (different length).
    _install_fake_sentence_transformers(monkeypatch, encode_fn=lambda text: [float(len(text)), 0.0, 0.0])
    _insert_record(test_db, "a", name="query")  # len("query") == 5 -> matches query vector
    _insert_record(test_db, "b", name="totally different length here")
    embeddings.generate_for_index(test_db)
    results = embeddings.semantic_search(test_db, "query", limit=10)
    assert [row["id"] for row, score in results][0] == "a"
    assert results[0][1] == pytest.approx(1.0)


def test_semantic_search_returns_empty_when_no_embeddings(test_db, monkeypatch):
    _install_fake_sentence_transformers(monkeypatch)
    assert embeddings.semantic_search(test_db, "anything") == []


def test_semantic_search_raises_when_unavailable(test_db, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with pytest.raises(embeddings.EmbeddingsUnavailable):
        embeddings.semantic_search(test_db, "anything")
