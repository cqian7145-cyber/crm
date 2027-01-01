"""OpenAI-compatible embedding client with deterministic offline MOCK_EMBEDDING=true support."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re

import httpx

from b2b_core.config import get_settings

logger = logging.getLogger(__name__)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)?")


def _deterministic_token_embedding(text: str, dim: int = 1536) -> list[float]:
    """Deterministic L2-normalized signed feature-hashing vector preserving lexical & SKU overlap."""
    vec = [0.0] * dim
    norm_text = (text or "").lower().strip()
    if not norm_text:
        vec[0] = 1.0
        return vec

    tokens = TOKEN_RE.findall(norm_text)
    features: list[tuple[str, float]] = []
    for tok in tokens:
        weight = 2.5 if re.match(r"^[a-z]{1,5}-?\d{2,5}[a-z]?$", tok) else 1.0
        features.append((f"tok:{tok}", weight))
        # Also index de-hyphenated SKU forms (e.g. sp-400 -> sp400)
        if "-" in tok:
            features.append((f"tok:{tok.replace('-', '')}", weight))
        # Character 3-grams for partial fuzzy matching
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append((f"tri:{tok[i:i+3]}", 0.25))

    # Bigrams for multi-word terms like "lead time", "fob shenzhen", "ul 61730"
    for i in range(len(tokens) - 1):
        features.append((f"bi:{tokens[i]}_{tokens[i+1]}", 1.2))

    if not features:
        features.append((norm_text[:64], 1.0))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        idx = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        vec[0] = 1.0
        return vec
    return [round(x / norm, 6) for x in vec]


def embed_texts(texts: list[str], *, mock: bool | None = None, dim: int | None = None) -> list[list[float]]:
    """Embed a batch of texts using OpenAI-compatible embeddings API or deterministic mock vectors."""
    if not texts:
        return []

    settings = get_settings()
    target_dim = dim or settings.embedding_dim or 1536
    env_mock = os.getenv("MOCK_EMBEDDING")
    use_mock = (
        mock
        if mock is not None
        else (env_mock.lower() in ("true", "1", "yes") if env_mock is not None else settings.mock_embedding)
    )
    api_key = (os.getenv("EMBEDDING_API_KEY") or settings.embedding_api_key or "").strip()

    if not use_mock and not api_key:
        raise ValueError('Embedding API key missing')
    if use_mock:
        return [_deterministic_token_embedding(t, target_dim) for t in texts]

    base_url = (os.getenv("EMBEDDING_BASE_URL") or settings.resolved_embedding_base_url).rstrip("/")
    model = os.getenv("EMBEDDING_MODEL") or settings.embedding_model

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "input": [t[:8000] for t in texts]},
            )
            resp.raise_for_status()
            data = resp.json()["data"]
            data.sort(key=lambda item: item["index"])
            vectors: list[list[float]] = []
            for item in data:
                emb = [float(x) for x in item["embedding"]]
                if len(emb)!=target_dim or not all(math.isfinite(x) for x in emb):
                    raise ValueError("Embedding shape or value invalid")
                vectors.append(emb)
            if [x["index"] for x in data]!=list(range(len(texts))):
                raise ValueError("Incomplete embedding response")
            return vectors
    except Exception as exc:
        raise ValueError("Embedding provider failed, index not updated") from exc


def embed_text(text: str, *, mock: bool | None = None, dim: int | None = None) -> list[float]:
    return embed_texts([text], mock=mock, dim=dim)[0]
