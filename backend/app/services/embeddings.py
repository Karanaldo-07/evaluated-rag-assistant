import math
import logging
from typing import List
import httpx
from google import genai
from google.genai import types
from google.genai.errors import APIError
from app.core.config import settings

logger = logging.getLogger(__name__)
client = genai.Client(
    api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=12_000),
) if settings.GEMINI_API_KEY else None
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 768


class GeminiResponseError(RuntimeError):
    pass


GEMINI_ERRORS = (APIError, httpx.TransportError, GeminiResponseError)


def gemini_models():
    if client is None:
        raise GeminiResponseError("No Gemini key is configured.")
    return client.models


def log_gemini_failure(operation: str, error: Exception) -> None:
    logger.warning("Gemini %s unavailable (%s, status=%s)", operation, type(error).__name__, getattr(error, "code", None))


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return vec
    return [x / norm for x in vec]


def embed_documents(texts: List[str], batch_size: int = 50) -> List[List[float]]:
    all_embeddings: List[List[float]] = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = gemini_models().embed_content(
            model=EMBEDDING_MODEL,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_DOCUMENT",
                output_dimensionality=EMBEDDING_DIM,
            ),
        )
        if not response.embeddings or len(response.embeddings) != len(batch):
            raise GeminiResponseError("Missing document embeddings.")
        for emb in response.embeddings:
            if not emb.values or len(emb.values) != EMBEDDING_DIM:
                raise GeminiResponseError("Invalid document embedding.")
            all_embeddings.append(_l2_normalize(list(emb.values)))

    return all_embeddings


def embed_query(query: str) -> List[float]:
    response = gemini_models().embed_content(
        model=EMBEDDING_MODEL,
        contents=query,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=EMBEDDING_DIM,
        ),
    )
    if not response.embeddings or len(response.embeddings[0].values or []) != EMBEDDING_DIM:
        raise GeminiResponseError("Invalid query embedding.")
    return _l2_normalize(list(response.embeddings[0].values))
