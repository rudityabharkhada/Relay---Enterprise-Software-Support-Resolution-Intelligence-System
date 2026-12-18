import unittest

from rag_scores import evaluate_rag


class RagScoresTests(unittest.TestCase):
    def test_reference_fractions_use_every_retrieved_passage(self):
        a = {"title": "API Integration Authentication Guide", "url": "a", "excerpt": "Unauthorized request"}
        b = {"title": "Other", "url": "b", "excerpt": "Unrelated passage."}
        scores, _ = evaluate_rag("What does HTTP 401 mean?", [a, b],
                                 ["Unauthorized request", "Uncited claim"],
                                 [{"url": "a", "text": "Unauthorized request"}], documentation_only=True)
        self.assertEqual(scores, {"faithfulness": 0.5, "context_utilization": 0.5, "context_precision": 0.5,
                                  "context_recall": 0.5, "answer_relevance": 1.0})

    def test_empty_retrieval_is_a_labeled_miss(self):
        scores, _ = evaluate_rag("What does HTTP 401 mean?", [], [], [])
        self.assertEqual(scores, {"context_precision": 0, "context_recall": 0, "answer_relevance": 0})

    def test_unlabeled_structured_answer(self):
        from manual_tables import table_lookup
        question = "What is the business impact for high (p1) severity for incident?"
        source, answer = table_lookup(question)
        scores, metadata = evaluate_rag(question, [source], [answer["text"]], [answer])
        self.assertEqual(scores, {"faithfulness": 1, "context_utilization": 1})
        self.assertEqual(metadata["reference"], "unlabeled")
