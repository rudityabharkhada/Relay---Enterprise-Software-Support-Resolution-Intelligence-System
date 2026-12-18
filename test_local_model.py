import io
import json
import os
import unittest
from unittest.mock import Mock, patch

from local_model import record_usage, synthesize


class LocalModelTests(unittest.TestCase):
    def select(self, indices):
        first = "Review the account settings."
        second = "Back off before retrying the request."
        citations = [{"text": text, "url": str(i)} for i, text in enumerate([first, second])]
        result = {"trace": [], "steps": ["Account verified", first, second], "reasons": [],
                  "sources": [{"excerpt": c["text"], "url": c["url"]} for c in citations],
                  "answer_citations": citations}
        response = {"message": {"content": json.dumps({"indices": indices})}}
        with patch.dict(os.environ, {"RELAY_OLLAMA_MODEL": "qwen3:4b-instruct-2507-q4_K_M"}), patch(
            "local_model.urlopen", return_value=io.BytesIO(json.dumps(response).encode())
        ):
            synthesize(Mock(), "How do I retry?", result)
        return result

    def test_generation_cost_uses_reported_tokens_and_configured_rates(self):
        usage = {}
        generation = {"metadata": {}}
        with patch.dict(os.environ, {"RELAY_OLLAMA_INPUT_USD_PER_MILLION": "0.2",
                                    "RELAY_OLLAMA_OUTPUT_USD_PER_MILLION": "0.5"}):
            record_usage({"prompt_eval_count": 1000, "eval_count": 200}, usage, generation)
        self.assertEqual(generation["usage_details"], {"input": 1000, "output": 200, "total": 1200})
        self.assertAlmostEqual(usage["estimated_local_cost_usd"], 0.0003)
        self.assertEqual(generation["cost_details"]["total"], usage["estimated_local_cost_usd"])

    def test_missing_counts_and_invalid_rates_leave_cost_unavailable(self):
        for response, rate in [({"eval_count": 12}, "0.10"),
                               ({"prompt_eval_count": 45, "eval_count": 12}, "nan")]:
            generation = {"metadata": {}}
            usage = {"estimated_local_cost_usd": None}
            with patch.dict(os.environ, {"RELAY_OLLAMA_INPUT_USD_PER_MILLION": rate}):
                record_usage(response, usage, generation)
            self.assertIsNone(usage["estimated_local_cost_usd"])
            self.assertNotIn("cost_details", generation)

    def test_verified_selection_keeps_citation_and_account_step(self):
        result = self.select([1])
        self.assertEqual(result["usage"]["outcome"], "verified")
        self.assertEqual(result["answer_citations"][0]["url"], "1")
        self.assertEqual(result["steps"], ["Account verified", "Back off before retrying the request."])

    def test_invalid_selection_keeps_original_answer(self):
        for indices in ([2], [-1], [True], [], "0"):
            with self.subTest(indices=indices):
                result = self.select(indices)
                self.assertEqual(result["usage"]["outcome"], "fallback")
                self.assertEqual(len(result["answer_citations"]), 2)
