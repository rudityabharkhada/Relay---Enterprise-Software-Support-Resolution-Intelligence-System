import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from storage import database


class EscalationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"SUPPORT_DB": directory + "/relay.db",
            "RELAY_AUTH_MODE": "password", "RELAY_OPERATOR_PASSWORD": "fixture"}))
        self.client = self.enterContext(TestClient(app))
        self.client.post("/api/login", json={"password": "fixture"}).raise_for_status()
        created = self.client.post("/api/tickets", json={"customer_id": 1, "question": "Explain OAuth configuration"})
        created.raise_for_status()
        self.ticket_id = created.json()["ticket_id"]
        self.base = f"/api/tickets/{self.ticket_id}"

    def test_delete_ticket_requires_operator_and_customer_access(self):
        with patch.dict(os.environ, {"RELAY_VIEWER_PASSWORD": "view", "RELAY_OPERATOR_CUSTOMER_ID": "2"}):
            self.client.post("/api/login", json={"role": "viewer", "password": "view"}).raise_for_status()
            self.assertEqual(self.client.delete(self.base).status_code, 403)
            self.client.post("/api/login", json={"password": "fixture"}).raise_for_status()
            self.assertEqual(self.client.delete(self.base).status_code, 404)
        self.client.post("/api/login", json={"password": "fixture"}).raise_for_status()
        self.assertEqual(self.client.delete(self.base).status_code, 204)
        self.assertEqual(self.client.delete(self.base).status_code, 404)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        with database() as db:
            for table in ("turns", "audit"):
                self.assertIsNone(db.execute(f"SELECT 1 FROM {table} WHERE ticket=?", (self.ticket_id,)).fetchone())

    def review(self, action, **fields):
        return self.client.post(self.base + "/review", json={"action": action, "question": "Operator note", **fields})

    def test_transfer_requires_new_claim_and_preserves_owner(self):
        self.assertEqual(self.review("transfer", team="Security").status_code, 409)
        self.assertEqual(self.review("escalate").status_code, 422)
        case = self.review("escalate", team="Support Management").json()
        self.assertEqual(case["escalation"]["account"]["customer_id"], 1)
        self.assertEqual(self.review("escalate", team="Engineering").status_code, 409)
        self.review("claim").raise_for_status()
        case = self.client.post(self.base + "/turns", json={"question": "Connect me to a human"}).json()
        self.assertEqual((case["assigned_team"], case["ticket_status"]), ("Support Management", "In review"))
        case = self.review("transfer", team="Engineering").json()
        self.assertEqual(case["ticket_status"], "Escalated")
        self.assertEqual(case["audit"][-1]["event"], "Transferred")
        self.assertEqual(self.review("resolve").status_code, 409)
        self.review("claim").raise_for_status()
        case = self.review("resolve").json()
        self.assertTrue(case["resolved_at"])
        self.assertEqual(self.review("transfer", team="Security").status_code, 409)

    def test_preclassified_critical_case_enters_review_queue(self):
        with database() as db:
            db.execute("UPDATE support_tickets SET severity_level='Critical' WHERE ticket_id=?", (self.ticket_id,))
        case = self.client.post(self.base + "/turns", json={"question": "Describe rate limiting headers"}).json()
        self.assertEqual((case["severity_level"], case["ticket_status"]), ("Critical", "Escalated"))
        self.assertTrue(case["turns"][-1]["result"]["handoff"])
