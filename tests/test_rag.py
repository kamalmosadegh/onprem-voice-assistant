"""Tests for the LLM/RAG component. Must pass with no Ollama and no installs.

Run with either:
    python3 -m pytest tests/test_rag.py -v
    python3 -m unittest tests.test_rag -v   (from the project root)
    python3 tests/test_rag.py
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from voice_assistant.llm import LLMClient, LLMUnavailableError, extractive_fallback  # noqa: E402
from voice_assistant.rag import RagIndex, RagPipeline  # noqa: E402

SAMPLE_DOCS = PROJECT_ROOT / "data" / "sample_docs"


class RagTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.index = RagIndex(data_dir=self.tmp.name)
        result = self.index.ingest_directory(SAMPLE_DOCS)
        self.assertEqual(result["skipped"], {})
        self.assertGreaterEqual(result["total_chunks"], 3)
        # use_llm=False: deterministic extractive mode, no Ollama required.
        self.pipeline = RagPipeline(index=self.index, use_llm=False)

    def tearDown(self):
        self.tmp.cleanup()

    def test_known_fact_has_citation(self):
        result = self.pipeline.answer("What time does the practice open on Monday?")
        self.assertEqual(result["mode"], "extractive-fallback")
        self.assertIn("8:00 AM", result["text"])
        self.assertTrue(result["citations"], "grounded answer must carry citations")
        self.assertEqual(result["citations"][0]["source"], "hours.md")
        self.assertGreater(result["retrieved"][0]["score"], self.index.threshold)

    def test_insurance_fact_has_citation(self):
        result = self.pipeline.answer("Which insurance plans does the practice accept?")
        self.assertIn("Delta Dental", result["text"])
        self.assertEqual(result["citations"][0]["source"], "insurance.md")

    def test_unrelated_query_explicit_no_source(self):
        result = self.pipeline.answer("What is the capital of France and how do rockets work?")
        self.assertEqual(result["mode"], "no-source")
        self.assertIn("No relevant source found", result["text"])
        self.assertEqual(result["citations"], [])

    def test_empty_index_explicit_no_source(self):
        empty = RagPipeline(index=RagIndex(data_dir=self.tmp.name), use_llm=False)
        result = empty.answer("What time does the practice open on Monday?")
        self.assertEqual(result["mode"], "no-source")
        self.assertIn("No relevant source found", result["text"])

    def test_retrieval_latency_measured(self):
        queries = [
            "What time does the practice open on Monday?",
            "How much is a cleaning without insurance?",
            "How do I cancel an appointment?",
        ]
        started = time.perf_counter()
        for query in queries:
            self.index.retrieve(query, k=4)
        per_query_ms = (time.perf_counter() - started) * 1000 / len(queries)
        print(f"\n[latency] retrieval avg {per_query_ms:.3f} ms/query "
              f"over {len(self.index.chunks)} chunks ({self.index.embedder.name})")
        self.assertLess(per_query_ms, 1000)  # generous bound; observed is ~ms

    def test_index_persistence_roundtrip(self):
        self.index.save()
        reloaded = RagIndex(data_dir=self.tmp.name)
        self.assertTrue(reloaded.load())
        self.assertEqual(len(reloaded.chunks), len(self.index.chunks))
        hits = reloaded.relevant("cancel appointment 24 hours")
        self.assertTrue(hits)
        self.assertEqual(hits[0].source, "booking.md")

    def test_extractive_fallback_only_from_chunks(self):
        chunks = self.index.relevant("Saturday opening hours")
        answer = extractive_fallback("Saturday opening hours", chunks)
        self.assertEqual(answer.mode, "extractive-fallback")
        self.assertIn("Saturday", answer.text)
        self.assertTrue(answer.citations)


class LlmClientTestCase(unittest.TestCase):
    def test_unreachable_llm_raises_explicit_error(self):
        # Port 9 (discard) on localhost: nothing listens -> fast refusal.
        client = LLMClient(base_url="http://127.0.0.1:9/v1", timeout=2)
        self.assertFalse(client.health_check())
        with self.assertRaises(LLMUnavailableError):
            client.chat([{"role": "user", "content": "hello"}])

    def test_defaults(self):
        client = LLMClient()
        self.assertTrue(client.config.base_url.startswith("http"))
        self.assertTrue(client.config.model)


if __name__ == "__main__":
    unittest.main(verbosity=2)
