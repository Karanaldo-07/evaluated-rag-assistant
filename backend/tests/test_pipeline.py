import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
import psycopg
from fastapi.testclient import TestClient
from google.genai.errors import APIError
from httpx2 import ReadTimeout

from app.core.config import settings
from app.core.upload_limit import MAX_UPLOAD_BODY_BYTES
from app.main import app
from app.services.rag_engine import CitationRef, FaithfulnessEvalSchema, GeneratedAnswerSchema


class WorkspacePipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(__file__).resolve().parents[1] / "migrations"
        with psycopg.connect(settings.DATABASE_URL, autocommit=True) as conn:
            for _ in range(2):
                for migration in sorted(directory.glob("*.sql")):
                    conn.execute(migration.read_text(encoding="utf-8"))
        context = TestClient(app)
        cls.client = context.__enter__()
        cls.addClassCleanup(context.__exit__, None, None, None)

    def test_upload_retrieve_evaluate_and_delete_in_one_workspace(self):
        owner = {"X-Workspace-Key": "a" * 64}
        other = {"X-Workspace-Key": "b" * 64}
        vector = [1.0] + [0.0] * 767
        sentence = "Northstar employees receive twenty days of paid annual leave."
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), sentence)
            file_bytes = pdf.tobytes()

        generated = GeneratedAnswerSchema(
            answer="Employees receive twenty days of paid annual leave. [Page 1]",
            is_answerable=True,
            citations=[
                CitationRef(page_number=1, chunk_index=0, quote="twenty days of paid annual leave"),
                CitationRef(page_number=2, chunk_index=0, quote="twenty days of paid annual leave"),
                CitationRef(page_number=1, chunk_index=0, quote="a fabricated quote"),
            ],
        )
        evaluated = FaithfulnessEvalSchema(total_claims=1, supported_claims=1, verdict="Supported.")
        client = self.client

        with (
            patch("app.api.routes.embed_documents", return_value=[vector]),
            patch("app.services.rag_engine.embed_query", return_value=vector) as query_embedding,
            patch("app.services.rag_engine.generate_grounded_answer", return_value=(generated, "test")),
            patch("app.services.rag_engine.evaluate_faithfulness", return_value=(evaluated, "test")),
        ):
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/documents").status_code, 422)
            invalid = client.post(
                "/api/v1/documents/upload", headers=owner, files={"file": ("invalid.pdf", b"bad PDF")},
            )
            self.assertEqual(invalid.status_code, 422, invalid.text)
            upload = client.post(
                "/api/v1/documents/upload",
                headers=owner,
                files={"file": ("policy.pdf", file_bytes, "application/pdf")},
            )
            self.assertEqual(upload.status_code, 201, upload.text)
            document_id = upload.json()["id"]
            try:
                self.assertIn(document_id, [row["id"] for row in client.get("/api/v1/documents", headers=owner).json()])
                self.assertNotIn(document_id, [row["id"] for row in client.get("/api/v1/documents", headers=other).json()])
                body = {"document_id": document_id, "query": "annual leave"}
                self.assertEqual(client.post("/api/v1/chat/query", headers=other, json=body).status_code, 404)
                self.assertEqual(client.post("/api/v1/search/test", headers=other, json=body).status_code, 404)
                self.assertEqual(client.delete(f"/api/v1/documents/{document_id}", headers=other).status_code, 404)
                query_embedding.assert_not_called()

                result = client.post("/api/v1/chat/query", headers=owner, json=body)
                self.assertEqual(result.status_code, 200, result.text)
                answer = result.json()
                self.assertEqual(answer["evaluation"]["faithfulness_score"], 1.0)
                self.assertEqual(answer["answer_mode"], "generated")
                self.assertEqual(answer["citations"], [generated.citations[0].model_dump()])
                self.assertEqual(answer["retrieved_chunks"][0]["content"], sentence)
                with patch("app.services.rag_engine.embed_query", side_effect=ReadTimeout("synthetic timeout")):
                    fallback = client.post("/api/v1/chat/query", headers=owner, json=body).json()
                    self.assertEqual(fallback["answer_mode"], "passages")
                    self.assertEqual(fallback["citations"][0]["quote"], sentence)
            finally:
                self.assertEqual(client.delete(f"/api/v1/documents/{document_id}", headers=owner).status_code, 200)
                with psycopg.connect(settings.DATABASE_URL) as conn:
                    self.assertFalse(conn.execute(
                        "SELECT 1 FROM public.document_chunks WHERE document_id = %s", (document_id,)
                    ).fetchone())

    def test_upload_body_limit_and_validation_redaction(self):
        client = self.client
        malformed = "synthetic-invalid-secret"
        invalid = client.get("/api/v1/documents", headers={"X-Workspace-Key": malformed})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn(malformed, invalid.text)
        response = client.post(
            "/api/v1/documents/upload",
            headers={"X-Workspace-Key": "a" * 64, "Content-Length": str(MAX_UPLOAD_BODY_BYTES + 1)},
            files={"file": ("sample.pdf", b"invalid", "application/pdf")},
        )
        self.assertEqual(response.status_code, 413, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        with patch("app.core.upload_limit.MAX_UPLOAD_BODY_BYTES", 256):
            multipart = (
                b"--fixture\r\nContent-Disposition: form-data; name=\"file\"; filename=\"sample.pdf\"\r\n\r\n"
                + b"A" * 256 + b"\r\n--fixture--\r\n"
            )
            streamed = client.post(
                "/api/v1/documents/upload",
                headers={
                    "X-Workspace-Key": "a" * 64,
                    "Content-Type": "multipart/form-data; boundary=fixture",
                },
                content=iter((multipart[:180], multipart[180:])),
            )
            self.assertEqual(streamed.status_code, 413, streamed.text)

    def test_cors_is_restricted_to_configured_origin(self):
        origin = settings.FRONTEND_URL.split(",")[0].strip().rstrip("/")
        headers = {"Origin": origin, "Access-Control-Request-Method": "POST",
                   "Access-Control-Request-Headers": "x-workspace-key, content-type"}
        path = "/api/v1/documents/upload"
        accepted = self.client.options(path, headers=headers)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.headers["Access-Control-Allow-Origin"], origin)
        rejected = self.client.options(path, headers={**headers, "Origin": "https://untrusted.example"})
        self.assertEqual(rejected.status_code, 400)
        self.assertNotIn("Access-Control-Allow-Origin", rejected.headers)

    def test_pdf_indexing_and_search_when_gemini_is_unavailable(self):
        client = self.client
        owner = {"X-Workspace-Key": "c" * 64}
        other = {"X-Workspace-Key": "d" * 64}
        sentence = "The audit report must be filed within three business days."
        with fitz.open() as pdf:
            for passage in [
                sentence,
                "The office opens at eight.",
                "Team members verify the register.",
                "Records are retained for one year.",
                "Contact the operations team for help.",
            ]:
                pdf.new_page().insert_text((72, 72), passage)
            file_bytes = pdf.tobytes()
        rejected_key = APIError.__new__(APIError)
        rejected_key.code = 400
        rejected_key.status = "INVALID_ARGUMENT"
        rejected_key.details = {"error": {"details": [
            {"reason": "API_KEY_INVALID", "metadata": {"credential": "private-fixture-value"}}
        ]}}
        with (
            patch("app.api.routes.embed_documents", side_effect=rejected_key),
            patch("app.services.rag_engine.embed_query") as embed,
            patch("app.services.rag_engine.generate_grounded_answer") as generate,
        ):
            upload = client.post(
                "/api/v1/documents/upload", headers=owner,
                files={"file": ("audit.pdf", file_bytes, "application/pdf")},
            )
            self.assertEqual(upload.status_code, 201, upload.text)
            self.assertEqual(upload.json()["index_mode"], "keyword")
            self.assertEqual(upload.json()["embedding_diagnostic"], "API_KEY_INVALID")
            self.assertNotIn("private-fixture-value", upload.text)
            doc_id = upload.json()["id"]
            try:
                listed = client.get("/api/v1/documents", headers=owner).json()
                self.assertEqual(next(doc for doc in listed if doc["id"] == doc_id)["index_mode"], "keyword")
                path = "/api/v1/chat/query"
                question = {"document_id": doc_id, "query": "When is the audit report deadline?"}
                self.assertEqual(client.post(path, headers=other, json=question).status_code, 404)
                response = client.post(path, headers=owner, json=question)
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result["answer_mode"], "passages")
                self.assertIsNone(result["evaluation"]["faithfulness_score"])
                self.assertEqual(result["citations"], [{"page_number": 1, "chunk_index": 0, "quote": sentence}])
                response = client.post(path, headers=owner, json={"document_id": doc_id, "query": "unicorn"})
                self.assertEqual(response.json()["citations"], [])
                summary = {"document_id": doc_id, "query": "Summarize!"}
                self.assertEqual(client.post(path, headers=other, json=summary).status_code, 404)
                for prompt in ("Summarize!", "what is this pdf about", "What’s this document about?"):
                    with self.subTest(prompt=prompt):
                        response = client.post(path, headers=owner, json={"document_id": doc_id, "query": prompt})
                        self.assertEqual(response.status_code, 200, response.text)
                        overview = response.json()
                        self.assertEqual(overview["answer_mode"], "overview")
                        self.assertEqual([citation["page_number"] for citation in overview["citations"]], [1, 3, 5])
                        self.assertIsNone(overview["evaluation"]["faithfulness_score"])
                embed.assert_not_called()
                generate.assert_not_called()
            finally:
                self.assertEqual(client.delete(f"/api/v1/documents/{doc_id}", headers=owner).status_code, 200)
