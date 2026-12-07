const API_BASE = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");

export const hasDocumentApi = Boolean(API_BASE);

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
  answer_mode?: "generated" | "passages";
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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!API_BASE) throw new Error("PDF processing is unavailable on this deployment.");
  const headers = new Headers(init.headers);
  headers.set("X-Workspace-Key", getWorkspaceKey());
  let result: Response;
  try {
    result = await fetch(`${API_BASE}/api/v1${path}`, {
      ...init,
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(120_000),
    });
  } catch {
    throw new Error("The document service could not be reached. Please try again.");
  }
  if (!result.ok) {
    const error = await result.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : "The request could not be completed.");
  }
  if (result.headers.get("X-Workspace-Scoped") !== "1") {
    throw new Error("The document service is still updating. Please try again.");
  }
  return result.json();
}

export async function fetchDocuments(): Promise<DocumentItem[]> {
  if (!API_BASE) throw new Error("PDF processing is unavailable on this deployment.");
  const health = await fetch(`${API_BASE}/health`, { cache: "no-store", signal: AbortSignal.timeout(60_000) })
    .catch(() => null);
  const readiness = health?.ok ? await health.json().catch(() => null) : null;
  if (readiness?.database !== "ready") {
    throw new Error("The document service is starting or updating. Please try again.");
  }
  return request("/documents");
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
