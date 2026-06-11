"""
embeddings.py — local vector index for semantic canyon retrieval.

Builds and queries a chromadb collection of dense embeddings AND a BM25 corpus so
that candidate retrieval benefits from both:
  • Dense (sentence-transformers/all-MiniLM-L6-v2): semantic intent matching —
    "technical slot canyon" surfaces canyons described as narrow rappelling routes
    even without keyword overlap.
  • BM25 (rank-bm25/BM25Okapi): keyword precision — exact canyon names, region
    names, and experience-level terms that dense embeddings can under-weight.

Results from both rankings are merged with Reciprocal Rank Fusion (RRF), which
promotes canyons that score highly on both signals without requiring score normalisation.

Embedding backend (selected automatically at runtime):
    GPU available (CUDA)  → sentence-transformers on GPU   (~90MB model, fast)
    CPU only              → fastembed via ONNX Runtime     (~90MB model, lighter runtime)

Public API used by catalog.py:
    index_exists()  — True if the collection is built and non-empty
    build_index()   — (re)build the collection from the catalog; idempotent
    query_similar() — return canyon names ranked by hybrid BM25 + dense score

CLI entry point:
    build_cli       — canyon-planner-embed command
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np
import chromadb
import click
from rank_bm25 import BM25Okapi

# TYPE_CHECKING guard avoids a circular import:
# catalog.py will import index_exists/query_similar from here, and
# embeddings.py needs CanyonSpec from catalog.py — a cycle at module load time.
# With from __future__ import annotations, all annotations are lazy strings,
# so CanyonSpec is never evaluated at runtime and the cycle never fires.
if TYPE_CHECKING:
    from .catalog import CanyonSpec

logger = logging.getLogger(__name__)

# Persisted vector store location; patched to tmp_path in tests.
VECTOR_DIR = Path.home() / ".cache" / "canyon-planner" / "canyon_vectors"
COLLECTION_NAME = "canyon_catalog"

_ST_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_FE_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class _Encoder(Protocol):
    """Minimal interface shared by sentence-transformers and the fastembed adapter."""
    def encode(self, texts: list[str], **kwargs) -> np.ndarray: ...


class _FastEmbedAdapter:
    """Wrap fastembed.TextEmbedding to match the SentenceTransformer .encode() interface.

    fastembed.embed() returns a generator of per-text arrays; we materialise it
    into a single (N, dim) numpy array so callers don't need to know which backend
    is in use.
    """
    def __init__(self, model) -> None:
        self._model = model

    def encode(self, texts: list[str], **kwargs) -> np.ndarray:
        return np.array(list(self._model.embed(texts)))


def _get_encoder() -> _Encoder:
    """Return the best available embedding backend.

    Preference order:
    1. sentence-transformers on CUDA — fastest; requires an NVIDIA GPU.
    2. fastembed via ONNX Runtime — CPU-optimised; no CUDA dependency at runtime.
    3. sentence-transformers on CPU — fallback if fastembed is unavailable.

    All three produce 384-dim float32 embeddings from all-MiniLM-L6-v2.
    The function is intentionally side-effect-free so tests can replace it
    entirely by monkeypatching canyon_planner.embeddings._get_encoder.
    """
    try:
        import torch
        from sentence_transformers import SentenceTransformer
        if torch.cuda.is_available():
            logger.info("Embedding backend: sentence-transformers (CUDA)")
            return SentenceTransformer(_ST_MODEL_NAME, device="cuda")
    except Exception:
        pass

    try:
        from fastembed import TextEmbedding
        logger.info("Embedding backend: fastembed (ONNX CPU)")
        return _FastEmbedAdapter(TextEmbedding(_FE_MODEL_NAME))
    except ImportError:
        pass

    # Last resort: sentence-transformers on CPU
    from sentence_transformers import SentenceTransformer
    logger.info("Embedding backend: sentence-transformers (CPU)")
    return SentenceTransformer(_ST_MODEL_NAME, device="cpu")


def _tokenize(text: str) -> list[str]:
    """Lowercase whitespace tokenizer for BM25.

    Intentionally simple — BM25Okapi handles IDF weighting, so we just need
    consistent tokens across index and query time. Canyon names, region names,
    and experience level strings are all cleanly separated by whitespace here.
    """
    return text.lower().split()


def _rrf(rankings: list[list[str]], k: int = 60) -> list[str]:
    """Reciprocal Rank Fusion — merge multiple ranked lists into one ordering.

    Standard formula: RRF_score(d) = Σ_i  1 / (k + rank_i(d))
    where rank_i is the 0-based position of d in the i-th ranking list.

    k=60 is the default from the original RRF paper (Cormack et al., 2009).
    Items appearing in multiple lists accumulate score from each, naturally
    promoting canyons that are strong on both keyword and semantic signals.
    Empty sub-rankings are silently ignored.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, name in enumerate(ranking):
            scores[name] = scores.get(name, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=lambda n: scores[n], reverse=True)


def _query_bm25(prompt: str, n_results: int) -> list[str]:
    """Return up to n_results canyon names ranked by BM25 score for prompt.

    Loads the corpus saved by build_index from disk, builds BM25Okapi (fast for
    ~60 docs), and returns names in descending score order. Returns [] when the
    corpus file is absent (index not yet built) or all scores are zero (no token
    overlap), so callers can fall back to dense-only gracefully.
    """
    corpus_path = VECTOR_DIR / "bm25_corpus.json"
    if not corpus_path.exists():
        return []

    corpus: dict[str, str] = json.loads(corpus_path.read_text())
    names = list(corpus.keys())
    tokenized = [_tokenize(doc) for doc in corpus.values()]

    bm25 = BM25Okapi(tokenized)
    scores = bm25.get_scores(_tokenize(prompt))

    if scores.max() == 0:
        # No token overlap — BM25 has nothing to contribute; skip it
        return []

    ranked = sorted(range(len(names)), key=lambda i: scores[i], reverse=True)
    return [names[i] for i in ranked[:n_results]]


def _get_client() -> chromadb.PersistentClient:
    """Return a chromadb client rooted at VECTOR_DIR, creating the directory if needed."""
    VECTOR_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(VECTOR_DIR))


def _embed_document(canyon: CanyonSpec, description: str | None) -> str:
    """Build a plain-text embedding document from a canyon's catalog metadata.

    Combines the most semantically informative fields so that queries like
    "technical slot canyon" or "wading narrows" surface relevant canyons even
    when the user doesn't use exact catalog keywords.

    description is from the spec cache (first body paragraph of the canyon page)
    and is the richest semantic signal; it's omitted when not yet cached.
    """
    parts = [
        canyon.name,
        canyon.region,
        ", ".join(canyon.watershed_regions),
        canyon.experience_level,
        f"{canyon.typical_duration_hours}h",
    ]
    if description:
        parts.append(description)
    parts.extend(canyon.search_terms)
    return ". ".join(p for p in parts if p)


def index_exists() -> bool:
    """Return True if the vector index has been built and contains the canyon collection."""
    if not VECTOR_DIR.exists():
        return False
    try:
        client = _get_client()
        client.get_collection(COLLECTION_NAME)
        return True
    except Exception:
        return False


def build_index(
    canyons: list[CanyonSpec],
    descriptions: dict[str, str] | None = None,
) -> None:
    """Build or refresh the chromadb collection from the canyon catalog.

    Idempotent: deletes and recreates the collection on every call so that
    re-runs after a re-scrape pick up new canyons and updated descriptions cleanly.

    descriptions: optional map of canyon name → description text (from the spec
    cache). Passed through to _embed_document to enrich embedding quality.
    """
    client = _get_client()

    # Delete existing collection so re-runs don't accumulate duplicates.
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass  # collection didn't exist yet

    collection = client.create_collection(
        COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )

    encoder = _get_encoder()
    docs = [_embed_document(c, (descriptions or {}).get(c.name)) for c in canyons]
    embeddings = encoder.encode(docs)

    collection.add(
        ids=[c.name for c in canyons],
        embeddings=embeddings.tolist(),
        documents=docs,
        metadatas=[
            {
                "experience_level": c.experience_level,
                "duration_hours": c.typical_duration_hours,
            }
            for c in canyons
        ],
    )

    # Save BM25 corpus alongside the chromadb collection.
    # Keyed by canyon name so _query_bm25 can map scores back to names without
    # maintaining a separate index-to-name mapping.
    corpus = {c.name: doc for c, doc in zip(canyons, docs)}
    (VECTOR_DIR / "bm25_corpus.json").write_text(json.dumps(corpus))

    logger.info("Vector index built: %d canyons at %s", len(canyons), VECTOR_DIR)


def query_similar(prompt: str, n_results: int = 15) -> list[str]:
    """Return up to n_results canyon names ranked by hybrid BM25 + dense similarity.

    Runs both dense vector search (semantic intent) and BM25 (keyword precision),
    then fuses the two rankings with Reciprocal Rank Fusion. Canyons that score
    highly on both signals — strong semantic AND keyword match — naturally rise
    to the top without any manual weight tuning.

    Falls back to dense-only when BM25 has no token overlap with the prompt
    (all scores zero) or the corpus file is absent.

    Raises if the chromadb collection is missing — callers should guard with
    index_exists() first. n_results is capped at collection size.
    """
    client = _get_client()
    collection = client.get_collection(COLLECTION_NAME)
    count = collection.count()
    if count == 0:
        return []

    encoder = _get_encoder()
    query_vec = encoder.encode([prompt])[0]
    dense_results = collection.query(
        query_embeddings=[query_vec.tolist()], n_results=count
    )
    dense_ranking: list[str] = dense_results["ids"][0]

    bm25_ranking = _query_bm25(prompt, n_results=count)
    if bm25_ranking:
        fused = _rrf([dense_ranking, bm25_ranking])
    else:
        fused = dense_ranking

    return fused[:n_results]


@click.command()
@click.option("-v", "--verbose", is_flag=True, help="Print per-canyon progress.")
def build_cli(verbose: bool) -> None:
    """Build the canyon vector index from the scraped catalog.

    Run this after canyon-planner-scrape to enable semantic candidate retrieval.
    The index is persisted to ~/.cache/canyon-planner/canyon_vectors/ and reused
    across planner runs until rebuilt.
    """
    # Deferred import: catalog → embeddings is already in the import chain;
    # importing CANYONS here (not at module level) avoids the circular dependency.
    from .catalog import CANYONS
    import canyon_planner.cache as spec_cache

    cached_specs = spec_cache.load()
    descriptions = {
        name: entry["description"]
        for name, entry in cached_specs.items()
        if entry.get("description")
    }

    if verbose:
        click.echo(
            f"Indexing {len(CANYONS)} canyons "
            f"({len(descriptions)} with descriptions)..."
        )

    build_index(CANYONS, descriptions=descriptions)
    click.echo(f"Vector index built: {len(CANYONS)} canyons at {VECTOR_DIR}")
