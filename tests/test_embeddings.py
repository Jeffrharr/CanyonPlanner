"""
Tests for canyon_planner/embeddings.py.

All tests redirect VECTOR_DIR to a pytest tmp_path so they never touch the real
~/.cache/canyon-planner/canyon_vectors directory. SentenceTransformer is stubbed
with a deterministic fake that returns distinct 384-dim vectors via MD5 seeding —
fast, no model download, and semantically stable within a test run.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from canyon_planner.catalog import CanyonSpec


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def sample_canyons() -> list[CanyonSpec]:
    """Three canyons covering all experience levels for use in index tests."""
    return [
        CanyonSpec(
            name="Slot Alpha",
            region="Zion",
            trailhead_lat=37.2,
            trailhead_lon=-112.9,
            experience_level="intermediate",
            typical_duration_hours=4.0,
            search_terms=["Slot Alpha canyoneeringusa.com"],
            watershed_regions=["Zion"],
        ),
        CanyonSpec(
            name="Narrows Beta",
            region="Escalante",
            trailhead_lat=37.5,
            trailhead_lon=-111.5,
            experience_level="beginner",
            typical_duration_hours=3.0,
            search_terms=["Narrows Beta canyoneeringusa.com"],
            watershed_regions=["Escalante"],
        ),
        CanyonSpec(
            name="Rappel Gamma",
            region="Cedar Mesa",
            trailhead_lat=37.4,
            trailhead_lon=-110.1,
            experience_level="expert",
            typical_duration_hours=8.0,
            search_terms=["Rappel Gamma canyoneeringusa.com"],
            watershed_regions=["Cedar Mesa"],
        ),
    ]


class _FakeEncoder:
    """Deterministic embedding stand-in matching the _Encoder protocol.

    Uses MD5 of each text string as an RNG seed so every distinct text gets
    a distinct but reproducible 384-dim float32 vector. This avoids downloading
    any model while still producing non-degenerate embeddings for chromadb queries.
    """

    def encode(self, texts: list[str], **kwargs) -> np.ndarray:
        vecs = []
        for t in texts:
            seed = int(hashlib.md5(t.encode()).hexdigest(), 16) % (2**32)
            vecs.append(np.random.default_rng(seed).random(384).astype("float32"))
        return np.array(vecs)


@pytest.fixture(autouse=True)
def _patch_embeddings(monkeypatch, tmp_path):
    """Redirect VECTOR_DIR to tmp_path and stub _get_encoder for every test.

    Patching _get_encoder (rather than SentenceTransformer or TextEmbedding directly)
    keeps tests backend-agnostic: they don't care which real backend would be chosen,
    only that the embedding logic behaves correctly.
    """
    import canyon_planner.embeddings as emb

    monkeypatch.setattr(emb, "VECTOR_DIR", tmp_path / "canyon_vectors")
    monkeypatch.setattr(emb, "_get_encoder", lambda: _FakeEncoder())


# ---------------------------------------------------------------------------
# index_exists
# ---------------------------------------------------------------------------

def test_index_exists_false_before_build():
    from canyon_planner.embeddings import index_exists

    assert index_exists() is False


def test_index_exists_true_after_build(sample_canyons):
    from canyon_planner.embeddings import build_index, index_exists

    build_index(sample_canyons)
    assert index_exists() is True


# ---------------------------------------------------------------------------
# build_index
# ---------------------------------------------------------------------------

def test_build_index_stores_all_canyons(sample_canyons):
    import chromadb

    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    build_index(sample_canyons)

    client = chromadb.PersistentClient(path=str(emb.VECTOR_DIR))
    col = client.get_collection(emb.COLLECTION_NAME)
    assert col.count() == len(sample_canyons)


def test_build_index_idempotent(sample_canyons):
    """Running build_index twice must not duplicate entries."""
    import chromadb

    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    build_index(sample_canyons)
    build_index(sample_canyons)

    client = chromadb.PersistentClient(path=str(emb.VECTOR_DIR))
    col = client.get_collection(emb.COLLECTION_NAME)
    assert col.count() == len(sample_canyons)


def test_build_index_uses_description_when_provided(sample_canyons):
    """Descriptions passed to build_index appear in stored documents."""
    import chromadb

    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    descs = {"Slot Alpha": "A dramatic technical slot with multiple rappels."}
    build_index(sample_canyons, descriptions=descs)

    client = chromadb.PersistentClient(path=str(emb.VECTOR_DIR))
    col = client.get_collection(emb.COLLECTION_NAME)
    result = col.get(ids=["Slot Alpha"], include=["documents"])
    assert "dramatic technical slot" in result["documents"][0]


# ---------------------------------------------------------------------------
# query_similar
# ---------------------------------------------------------------------------

def test_query_similar_returns_canyon_names(sample_canyons):
    from canyon_planner.embeddings import build_index, query_similar

    build_index(sample_canyons)
    names = query_similar("technical slot canyon with rappelling")

    assert isinstance(names, list)
    assert len(names) > 0
    known = {c.name for c in sample_canyons}
    assert all(n in known for n in names)


def test_query_similar_count_capped(sample_canyons):
    from canyon_planner.embeddings import build_index, query_similar

    build_index(sample_canyons)
    names = query_similar("slot canyon", n_results=2)

    assert len(names) <= 2


def test_query_similar_returns_all_when_n_exceeds_collection(sample_canyons):
    """Requesting more results than canyons in the index returns all of them."""
    from canyon_planner.embeddings import build_index, query_similar

    build_index(sample_canyons)
    names = query_similar("canyon", n_results=100)

    assert len(names) == len(sample_canyons)


# ---------------------------------------------------------------------------
# _embed_document
# ---------------------------------------------------------------------------

def test_embed_document_contains_name_and_region(sample_canyons):
    from canyon_planner.embeddings import _embed_document

    canyon = sample_canyons[0]
    doc = _embed_document(canyon, description=None)

    assert canyon.name in doc
    assert canyon.region in doc


def test_embed_document_includes_description_when_given(sample_canyons):
    from canyon_planner.embeddings import _embed_document

    desc = "A narrow technical slot with wading and rappels."
    doc = _embed_document(sample_canyons[0], description=desc)

    assert desc in doc


def test_embed_document_omits_description_when_none(sample_canyons):
    """None description must not produce a literal 'None' in the document."""
    from canyon_planner.embeddings import _embed_document

    doc = _embed_document(sample_canyons[0], description=None)

    assert "None" not in doc


# ---------------------------------------------------------------------------
# _tokenize
# ---------------------------------------------------------------------------

def test_tokenize_lowercases_and_splits():
    from canyon_planner.embeddings import _tokenize

    assert _tokenize("Technical Slot Canyon") == ["technical", "slot", "canyon"]


def test_tokenize_empty_string():
    from canyon_planner.embeddings import _tokenize

    assert _tokenize("") == []


# ---------------------------------------------------------------------------
# _rrf — Reciprocal Rank Fusion
# ---------------------------------------------------------------------------

def test_rrf_promotes_items_in_both_lists():
    """An item appearing in both rankings scores higher than items in only one."""
    from canyon_planner.embeddings import _rrf

    # B appears in both lists; A is top of list 1 only; D is top of list 2 only
    result = _rrf([["A", "B", "C"], ["B", "D", "E"]])

    assert result.index("B") < result.index("A"), "B (both lists) should beat A (one list)"
    assert result.index("B") < result.index("D"), "B (both lists) should beat D (one list)"


def test_rrf_includes_all_items():
    """Every item from every input ranking must appear in the fused output."""
    from canyon_planner.embeddings import _rrf

    result = _rrf([["A", "B"], ["B", "C"]])

    assert set(result) == {"A", "B", "C"}


def test_rrf_single_ranking_preserves_order():
    """With one input list, RRF must preserve its order exactly."""
    from canyon_planner.embeddings import _rrf

    ranking = ["A", "B", "C", "D"]
    assert _rrf([ranking]) == ranking


def test_rrf_empty_lists_ignored():
    """Empty sub-rankings don't break fusion."""
    from canyon_planner.embeddings import _rrf

    result = _rrf([["A", "B"], []])

    assert result == ["A", "B"]


# ---------------------------------------------------------------------------
# BM25 corpus (saved by build_index)
# ---------------------------------------------------------------------------

def test_bm25_corpus_saved_by_build_index(sample_canyons):
    """build_index writes a bm25_corpus.json alongside the chromadb collection."""
    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    build_index(sample_canyons)

    assert (emb.VECTOR_DIR / "bm25_corpus.json").exists()


def test_bm25_corpus_contains_all_canyons(sample_canyons):
    """The corpus JSON has one entry per canyon, keyed by name."""
    import json

    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    build_index(sample_canyons)
    corpus = json.loads((emb.VECTOR_DIR / "bm25_corpus.json").read_text())

    assert set(corpus.keys()) == {c.name for c in sample_canyons}


def test_bm25_corpus_idempotent(sample_canyons):
    """Re-running build_index replaces the corpus without duplicating entries."""
    import json

    import canyon_planner.embeddings as emb
    from canyon_planner.embeddings import build_index

    build_index(sample_canyons)
    build_index(sample_canyons)
    corpus = json.loads((emb.VECTOR_DIR / "bm25_corpus.json").read_text())

    assert len(corpus) == len(sample_canyons)


# ---------------------------------------------------------------------------
# query_similar (hybrid path)
# ---------------------------------------------------------------------------

def test_query_similar_still_returns_valid_names_after_hybrid(sample_canyons):
    """query_similar returns only known canyon names after BM25 hybrid is wired in."""
    from canyon_planner.embeddings import build_index, query_similar

    build_index(sample_canyons)
    names = query_similar("technical slot canyon with rappels")

    known = {c.name for c in sample_canyons}
    assert len(names) > 0
    assert all(n in known for n in names)
