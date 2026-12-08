from unittest import TestCase
from unittest.mock import patch

import pymupdf as fitz
from fastapi.testclient import TestClient
from psycopg import OperationalError

from app.main import app, settings
from app.services import rag_engine
from app.services.pdf_processor import extract_and_chunk_pdf, split_text_with_overlap


class PdfProcessorTest(TestCase):
    def test_chunk_limits_and_overlap(self):
        text = "A" * 32
        self.assertEqual(split_text_with_overlap(text, chunk_size=12, chunk_overlap=2), ["A" * 12] * 3)
        with self.assertRaises(ValueError):
            split_text_with_overlap(text, chunk_size=12, chunk_overlap=12)

    def test_extraction_preserves_physical_page_numbers_through_blank_pages(self):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "First page")
            pdf.new_page()
            pdf.new_page().insert_text((72, 72), "Third page")
            parsed = extract_and_chunk_pdf(pdf.tobytes())
        self.assertEqual(parsed["page_count"], 3)
        self.assertEqual(
            [(c["page_number"], c["chunk_index"], c["content"]) for c in parsed["chunks"]],
            [(1, 0, "First page"), (3, 1, "Third page")],
        )


class StartupTest(TestCase):
    def test_failed_migration_stops_startup_without_reporting_connection_details(self):
        with (
            patch.object(settings, "AUTO_MIGRATE", True),
            patch("app.main.migrate_database", side_effect=OperationalError("private-connection-fixture")),
            self.assertLogs("app.main", level="ERROR") as output,
        ):
            with self.assertRaisesRegex(RuntimeError, "Database startup migration failed") as error:
                with TestClient(app):
                    self.fail("An API with a failed migration must not start.")
        self.assertNotIn("private-connection-fixture", str(error.exception))
        self.assertNotIn("private-connection-fixture", "\n".join(output.output))


class GroundingTest(TestCase):
    def setUp(self):
        self.chunk = {"chunk_id": "test", "page_number": 1, "chunk_index": 0,
                      "content": "The audit report is due Friday.", "rrf_score": 0.01}

    def evaluate_answer(self, answer, judge=None):
        with (
            patch.object(rag_engine, "retrieve_hybrid_chunks", return_value=([self.chunk], "hybrid")),
            patch.object(rag_engine, "generate_grounded_answer", return_value=(answer, "fixture")),
            patch.object(rag_engine, "evaluate_faithfulness", return_value=(judge, "fixture")) as evaluator,
        ):
            result = rag_engine.run_evaluated_rag("doc", "When is the report due?", 5, "workspace")
        return result, evaluator

    def test_declines_unanswerable_or_uncited_answers_without_a_faithfulness_score(self):
        for answerable in (False, True):
            with self.subTest(answerable=answerable):
                answer = rag_engine.GeneratedAnswerSchema(
                    answer="There is a made-up deadline. [Page 99]", is_answerable=answerable,
                    citations=[rag_engine.CitationRef(page_number=99, chunk_index=0, quote="made-up deadline")],
                )
                result, evaluator = self.evaluate_answer(answer)
                self.assertFalse(result["is_answerable"])
                self.assertNotIn("made-up", result["answer"])
                self.assertEqual(result["citations"], [])
                self.assertIsNone(result["evaluation"]["faithfulness_score"])
                evaluator.assert_not_called()

    def test_verified_citations_survive_and_unsupported_pages_are_removed(self):
        citation = rag_engine.CitationRef(page_number=1, chunk_index=0, quote="audit report is due Friday")
        answer = rag_engine.GeneratedAnswerSchema(
            answer="The audit report is due Friday. [Page 1] [Page 99]", is_answerable=True, citations=[citation],
        )
        judge = rag_engine.FaithfulnessEvalSchema(total_claims=2, supported_claims=1, verdict="One unsupported claim.")
        result, evaluator = self.evaluate_answer(answer, judge)
        self.assertEqual(result["citations"], [citation.model_dump()])
        self.assertIn("[Page 1]", result["answer"])
        self.assertNotIn("[Page 99]", result["answer"])
        self.assertEqual(result["evaluation"]["faithfulness_score"], 0.5)
        self.assertEqual(evaluator.call_args.args[0], result["answer"])

    def test_inconsistent_claim_counts_do_not_produce_a_score(self):
        citation = rag_engine.CitationRef(page_number=1, chunk_index=0, quote="due Friday")
        answer = rag_engine.GeneratedAnswerSchema(answer="Friday. [Page 1]", is_answerable=True, citations=[citation])
        judge = rag_engine.FaithfulnessEvalSchema(total_claims=1, supported_claims=2, verdict="All claims supported.")
        result, _ = self.evaluate_answer(answer, judge)
        self.assertIsNone(result["evaluation"]["faithfulness_score"])
        self.assertIn("inconsistent", result["evaluation"]["verdict"])
