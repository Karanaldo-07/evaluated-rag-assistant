const API_BASE = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/+$/, "") ||
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");

export const hasDocumentApi = Boolean(API_BASE);

const CONNECTION_ATTEMPTS = [
  { delay: 0, timeout: 15_000 },
  { delay: 2_000, timeout: 25_000 },
  { delay: 5_000, timeout: 45_000 },
];

class DocumentServiceError extends Error {
  constructor(message: string, readonly retryable: boolean) {
    super(message);
  }
}

function isTransientStatus(status: number): boolean {
  return status === 408 || status === 429 || status >= 500;
}

export interface DocumentItem {
  id: string;
  title: string;
  page_count: number;
  created_at: string;
  index_mode?: "keyword" | "hybrid";
}

export interface CitationRef {
  chunk_index: number;
  page_number: number;
  quote: string;
}

export interface RetrievedChunk {
  chunk_id: string;
  page_number: number;
  chunk_index: number;
  content: string;
  rrf_score: number;
}

export interface RagQueryResponse {
  answer: string;
  answer_mode?: "generated" | "passages" | "overview";
  is_answerable: boolean;
  citations: CitationRef[];
  retrieved_chunks: RetrievedChunk[];
  evaluation: {
    faithfulness_score: number | null;
    supported_claims: number;
    total_claims: number;
    verdict: string;
  };
  metrics: {
    model_used: string;
    retrieval_ms: number;
    generation_ms: number;
    evaluation_ms: number;
    total_ms: number;
  };
}

function getWorkspaceKey(): string {
  try {
    const storageKey = "verirag-workspace-key";
    const existing = localStorage.getItem(storageKey);
    if (existing && /^[0-9a-f]{64}$/.test(existing)) return existing;
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    const key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    localStorage.setItem(storageKey, key);
    return key;
  } catch {
    throw new Error("Allow browser storage to use your PDF library.");
  }
}

async function serviceFetch(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE}${path}`, { ...init, cache: "no-store" });
  } catch {
    const problem = init.signal?.aborted
      ? "The document service took too long to respond."
      : "The browser could not reach the document service.";
    throw new DocumentServiceError(problem, true);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!API_BASE) throw new Error("PDF processing is unavailable on this deployment.");
  const headers = new Headers(init.headers);
  headers.set("X-Workspace-Key", getWorkspaceKey());
  const result = await serviceFetch(`/api/v1${path}`, {
    ...init,
    headers,
    signal: init.signal ?? AbortSignal.timeout(120_000),
  });
  if (!result.ok) {
    const error = await result.json().catch(() => null);
    throw new DocumentServiceError(
      typeof error?.detail === "string" ? error.detail : `The document request failed (HTTP ${result.status}).`,
      isTransientStatus(result.status),
    );
  }
  if (result.headers.get("X-Workspace-Scoped") !== "1") {
    throw new DocumentServiceError("The document service did not confirm workspace access.", true);
  }
  return result.json().catch(() => {
    throw new DocumentServiceError("The document service returned an unreadable response.", true);
  });
}

async function checkReadiness(signal: AbortSignal): Promise<void> {
  const health = await serviceFetch("/health", { signal });
  const readiness = await health.json().catch(() => null);
  if (health.ok && readiness?.database === "ready") return;
  if (readiness?.database === "not ready") {
    throw new DocumentServiceError("The document database is temporarily unavailable.", true);
  }
  if (!health.ok) {
    throw new DocumentServiceError(`The document service health check returned HTTP ${health.status}.`,
      isTransientStatus(health.status));
  }
  throw new DocumentServiceError("The document service did not report database readiness.", true);
}

export async function fetchDocuments(): Promise<DocumentItem[]> {
  if (!API_BASE) throw new Error("PDF processing is unavailable on this deployment.");
  let connectionError: DocumentServiceError | undefined;
  for (const { delay, timeout } of CONNECTION_ATTEMPTS) {
    if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
    const signal = AbortSignal.timeout(timeout);
    try {
      await checkReadiness(signal);
      return await request("/documents", { signal });
    } catch (error) {
      if (!(error instanceof DocumentServiceError) || !error.retryable) throw error;
      connectionError = error;
    }
  }
  throw connectionError ?? new Error("The document service could not be reached.");
}

export function uploadPdfDocument(file: File): Promise<DocumentItem> {
  const body = new FormData();
  body.append("file", file);
  return request("/documents/upload", { method: "POST", body });
}

export function deleteDocumentById(documentId: string): Promise<{ deleted_id: string }> {
  return request(`/documents/${documentId}`, { method: "DELETE" });
}

export function queryDocumentRag(documentId: string, query: string): Promise<RagQueryResponse> {
  return request("/chat/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ document_id: documentId, query }),
  });
}
