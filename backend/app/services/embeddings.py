import math
import logging
from typing import List
import httpx
from httpx2 import TransportError as SDKTransportError
from google import genai
from google.genai import types
from google.genai.errors import APIError
from app.core.config import settings

logger = logging.getLogger(__name__)
client = genai.Client(
    api_key=settings.GEMINI_API_KEY,
    http_options=types.HttpOptions(timeout=12_000, retry_options=types.HttpRetryOptions(attempts=1)),
) if settings.GEMINI_API_KEY else None
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 768


class GeminiResponseError(RuntimeError):
    pass


TRANSPORT_ERRORS = (httpx.TransportError, SDKTransportError)
GEMINI_ERRORS = (APIError, *TRANSPORT_ERRORS, GeminiResponseError)


def gemini_models():
    if client is None:
        raise GeminiResponseError("No Gemini key is configured.")
    return client.models


def _gemini_failure_reason(error: Exception) -> str:
    if isinstance(error, TRANSPORT_ERRORS):
        return "TRANSPORT_ERROR"
    if not isinstance(error, APIError):
        return "KEY_MISSING" if client is None else "NO_USABLE_RESPONSE"

    # Google ErrorInfo can include project and credential metadata. Keep only known reason codes.
    payload = error.details if isinstance(error.details, dict) else {}
    provider_error = payload.get("error", payload)
    details = provider_error.get("details", []) if isinstance(provider_error, dict) else []
    if isinstance(details, list):
        for item in details:
            if isinstance(item, dict) and item.get("reason") in (
                "API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED",
                "API_KEY_IP_ADDRESS_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED",
                "SERVICE_DISABLED", "BILLING_DISABLED", "CONSUMER_INVALID",
            ):
                return item["reason"]

    message = (error.message or "").lower()
    if "location is not supported" in message or "country is not supported" in message:
        return "LOCATION_UNSUPPORTED"
    if "reported as leaked" in message:
        return "API_KEY_LEAKED"
    if "api key not valid" in message:
        return "API_KEY_INVALID"
    if error.status in ("INVALID_ARGUMENT", "FAILED_PRECONDITION", "UNAUTHENTICATED",
                        "PERMISSION_DENIED", "NOT_FOUND", "RESOURCE_EXHAUSTED", "UNAVAILABLE"):
        return error.status
    return "PROVIDER_ERROR"


def log_gemini_failure(operation: str, error: Exception) -> str:
    reason = _gemini_failure_reason(error)
    logger.warning(
        "Gemini %s unavailable (%s, status=%s, reason=%s)",
        operation, type(error).__name__, getattr(error, "code", None), reason,
    )
    return reason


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
