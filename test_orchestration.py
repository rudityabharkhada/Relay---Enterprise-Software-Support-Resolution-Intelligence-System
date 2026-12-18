import os
import tempfile
import unittest
from unittest.mock import patch

from storage import database, initialize
from workflow import run


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"SUPPORT_DB": directory + "/support.db"}))
        initialize()
        self.db = self.enterContext(database())

    def test_sql_only_delegation(self):
        result = run(self.db, "What is my subscription tier?", 1, [])
        self.assertEqual([e["agent"] for e in result["agent_events"]],
                         ["Intent Classification", "Account Validation",
                          "Incident Severity Assessment", "Escalation Manager"])
        self.assertIsNone(result["handoff"])

    def test_missing_documentation_rechecks_new_account_evidence(self):
        prior = [{"id": 12, "question": "Installation prerequisites", "result": {}}]
        result = run(self.db, "zzqqvv", 2, prior, 2)
        self.assertEqual(result["planned_route"], "RAG")
        self.assertEqual(result["route"], "Multi-agent")
        self.assertEqual(result["handoff"]["severity"], "Critical")
        self.assertEqual(result["handoff"]["previous_turn_ids"], [12])
        self.assertEqual(result["answer_citations"], [])
        self.assertTrue(result["handoff"]["evidence_urls"])
        self.assertEqual(sum(e["phase"] == "check" for e in result["agent_events"]), 2)
