import unittest

from query_router import contextual_query, plan_query
from workflow import assess, classify


class QueryRouterTests(unittest.TestCase):
    def test_source_selection(self):
        cases = {
            "Explain the incident lifecycle": "RAG",
            "Show me the incident lifecycle": "RAG",
            "List active incidents in our region": "SQL",
            "What is our first response time for P1?": "SQL",
            "How does my tier affect API limits?": "Hybrid",
            "Our production service is down": "Multi-agent",
        }
        for question, route in cases.items():
            with self.subTest(question=question):
                text = contextual_query(question, [])
                self.assertEqual(plan_query(text, classify(text), assess(text)).route, route)

    def test_followup_replaces_severity_and_new_topic_resets(self):
        prior = [{"question": "What is our SLA for P1?", "result": {}}]
        text = contextual_query("What about P0?", prior)
        self.assertIn("sla", text)
        self.assertIn("p0", text)
        self.assertNotIn("p1", text)
        self.assertEqual(contextual_query("HTTP 401?", prior), "http 401?")
