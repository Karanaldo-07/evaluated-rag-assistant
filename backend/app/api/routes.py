from hashlib import sha256
from typing import Annotated
from uuid import UUID

import pymupdf as fitz
from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field, StringConstraints

from app.core.database import get_db_conn
from app.core.upload_limit import MAX_PDF_BYTES
from app.services.embeddings import GEMINI_ERRORS, embed_documents, log_gemini_failure
from app.services.pdf_processor import PdfLimitError, extract_and_chunk_pdf
from app.services.rag_engine import retrieve_hybrid_chunks, run_evaluated_rag

router = APIRouter(prefix="/api/v1", tags=["RAG Pipeline"])


def workspace_hash(
    key: Annotated[str, Header(alias="X-Workspace-Key", min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")],
) -> str:
    return sha256(key.encode("ascii")).hexdigest()


Workspace = Annotated[str, Depends(workspace_hash)]


class ChatQueryRequest(BaseModel):
    document_id: UUID
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    top_k: int = Field(default=5, ge=1, le=10)


@router.post("/documents/upload", status_code=201)
def upload_document(workspace: Workspace, file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Choose a PDF file.")
    file_bytes = file.file.read(MAX_PDF_BYTES + 1)
    if len(file_bytes) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDFs must be 15 MB or smaller.")

    try:
        parsed = extract_and_chunk_pdf(file_bytes)
    except PdfLimitError as error:
        raise HTTPException(422, str(error)) from error
    except (fitz.FileDataError, fitz.EmptyFileError) as error:
        raise HTTPException(422, "This PDF could not be read.") from error

    chunks = parsed["chunks"]
    if not chunks:
        raise HTTPException(422, "No selectable text was found. Export a searchable PDF and try again.")

    with get_db_conn() as conn:
        conn.execute("SELECT workspace_hash FROM public.documents LIMIT 0")

    embedding_diagnostic = None
    try:
        vectors: list[list[float] | None] = list(embed_documents([chunk["content"] for chunk in chunks]))
    except GEMINI_ERRORS as error:
        embedding_diagnostic = log_gemini_failure("document embedding", error)
        vectors = [None] * len(chunks)

    with get_db_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.documents (title, page_count, is_demo, workspace_hash)
            VALUES (%s, %s, false, %s)
            RETURNING id, title, page_count, created_at
            """,
            (file.filename.replace("\\", "/").rsplit("/", 1)[-1][:255], parsed["page_count"], workspace),
        )
        doc_id, title, pages, created_at = cur.fetchone()
        cur.executemany(
            """
            INSERT INTO public.document_chunks (document_id, page_number, chunk_index, content, embedding)
            VALUES (%s, %s, %s, %s, %s::vector)
            """,
            [
                (doc_id, chunk["page_number"], chunk["chunk_index"], chunk["content"], vector)
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )

    return {
        "id": doc_id,
        "document_id": doc_id,
        "title": title,
        "page_count": pages,
        "chunks_indexed": len(chunks),
        "index_mode": "keyword" if vectors[0] is None else "hybrid",
        "embedding_diagnostic": embedding_diagnostic,
        "is_demo": False,
        "created_at": created_at,
    }


@router.get("/documents")
def list_documents(workspace: Workspace):
    with get_db_conn() as conn:
        rows = conn.execute(
            """
            SELECT d.id, d.title, d.page_count, d.is_demo, d.created_at,
                EXISTS (SELECT 1 FROM public.document_chunks AS c WHERE c.document_id = d.id AND c.embedding IS NOT NULL)
            FROM public.documents AS d WHERE d.workspace_hash = %s
            ORDER BY d.created_at DESC, d.id
            """,
            (workspace,),
        ).fetchall()
    return [
        {
            "id": row[0], "title": row[1], "page_count": row[2], "is_demo": row[3], "created_at": row[4],
            "index_mode": "hybrid" if row[5] else "keyword",
        }
        for row in rows
    ]


@router.delete("/documents/{document_id}")
def delete_document(document_id: UUID, workspace: Workspace):
    with get_db_conn() as conn:
        deleted = conn.execute(
            "DELETE FROM public.documents WHERE id = %s AND workspace_hash = %s RETURNING id",
            (document_id, workspace),
        ).fetchone()
    if not deleted:
        raise HTTPException(404, "Document not found.")
    return {"deleted_id": deleted[0]}


@router.post("/search/test")
def test_hybrid_search(payload: ChatQueryRequest, workspace: Workspace):
    chunks, mode = retrieve_hybrid_chunks(str(payload.document_id), payload.query, payload.top_k, workspace)
    return {
        "query": payload.query,
        "matches": chunks,
        "search_mode": mode,
    }


@router.post("/chat/query")
def chat_with_document(payload: ChatQueryRequest, workspace: Workspace):
    return run_evaluated_rag(str(payload.document_id), payload.query, payload.top_k, workspace)
