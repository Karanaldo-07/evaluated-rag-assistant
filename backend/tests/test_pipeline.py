import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
import psycopg
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.rag_engine import CitationRef, FaithfulnessEvalSchema, GeneratedAnswerSchema


class WorkspacePipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        migration = Path(__file__).resolve().parents[1] / "migrations" / "001_verirag.sql"
        with psycopg.connect(settings.DATABASE_URL, autocommit=True) as conn:
            conn.execute(migration.read_text(encoding="utf-8"))
            conn.execute(migration.read_text(encoding="utf-8"))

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

        with (
            TestClient(app) as client,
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
                self.assertEqual(answer["citations"], [generated.citations[0].model_dump()])
                self.assertEqual(answer["retrieved_chunks"][0]["content"], sentence)
            finally:
                self.assertEqual(client.delete(f"/api/v1/documents/{document_id}", headers=owner).status_code, 200)
                with psycopg.connect(settings.DATABASE_URL) as conn:
                    self.assertFalse(conn.execute(
                        "SELECT 1 FROM public.document_chunks WHERE document_id = %s", (document_id,)
                    ).fetchone())
