import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from psycopg_pool import PoolTimeout

from storage import database


class Auth0Tests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "SUPPORT_DB": str(Path(temp) / "relay.db"), "RELAY_AUTH_MODE": "auth0",
            "AUTH0_DOMAIN": "tenant.example.org", "AUTH0_CLIENT_ID": "relay-test",
            "AUTH0_CLIENT_SECRET": "fixture", "AUTH0_CALLBACK_URL": "http://127.0.0.1:8765/auth/callback",
            "AUTH0_LOGOUT_RETURN_URL": "http://127.0.0.1:8765/", "RELAY_SESSION_SECRET": "a"*32,
        }))
        spec = importlib.util.spec_from_file_location("relay_auth0_test_app", Path(__file__).with_name("app.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        self.http = self.enterContext(TestClient(module.app, base_url="http://127.0.0.1:8765", follow_redirects=False))
        self.provider = module.app.state.auth0
        self.key = RSAKey.generate_key(2048)
        self.provider.client.server_metadata.update({
            "_loaded_at": time.time(), "issuer": self.provider.issuer,
            "authorization_endpoint": self.provider.issuer + "authorize",
            "jwks": {"keys": [self.key.as_dict(private=False)]},
        })
        with database() as db:
            db.execute("INSERT INTO relay_identities VALUES(?,?,?,?)", (self.provider.issuer,"member","viewer",1))

    def callback(self, **overrides):
        redirect = self.http.get("/auth/login")
        params = parse_qs(urlsplit(redirect.headers["location"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        now = int(time.time())
        claims = dict(iss=self.provider.issuer, aud="relay-test", sub="member",
                      iat=now, exp=now+300, nonce=params["nonce"][0])
        signed = jwt.encode({"alg": "RS256"}, claims | overrides, self.key)
        with patch.object(self.provider.client, "fetch_access_token", new=AsyncMock(
                return_value={"access_token": "fixture", "id_token": signed})):
            return self.http.get("/auth/callback", params={"code":"fixture","state":params["state"][0]})

    def test_login_scope_role_changes_and_logout(self):
        self.assertEqual(self.http.get("/api/config").json()["auth_mode"], "auth0")
        self.assertEqual(self.http.post("/api/login", json={"role":"operator"}).status_code, 403)
        self.assertEqual(self.callback().status_code, 303)
        self.assertEqual(self.http.get("/api/workspace").json()["role"], "viewer")
        self.assertEqual(self.http.get("/api/tickets/2").status_code, 404)
        self.assertEqual(self.http.post("/api/tickets", json={"customer_id":1,"question":"What is my SLA?"}).status_code, 403)
        with database() as db:
            db.execute("UPDATE relay_identities SET role='operator'")
        self.assertEqual(self.http.post("/api/tickets", json={"customer_id":1,"question":"What is my SLA?"}).status_code, 201)
        self.assertEqual(self.http.post("/api/logout").json()["logout_url"], self.provider.logout_url)
        self.assertEqual(self.http.get("/api/workspace").status_code, 401)

    def test_multiple_customers_and_live_revocation(self):
        self.assertEqual(self.callback().status_code, 303)
        with database() as db:
            db.execute("INSERT INTO relay_customer_grants VALUES(?,?,?)", (self.provider.issuer,"member",2))
        workspace = self.http.get("/api/workspace").json()
        self.assertEqual([a["customer_id"] for a in workspace["accounts"]], [1,2])
        self.assertEqual(self.http.get("/api/tickets/2").status_code, 200)
        data = {"customer_id":2, "question":"Check my account"}
        self.assertEqual(self.http.post("/api/tickets", json=data).status_code, 403)
        with database() as db:
            db.execute("UPDATE relay_identities SET role='operator'")
        self.assertEqual(self.http.post("/api/tickets", json=data | {"customer_id":3}).status_code, 404)
        case = self.http.post("/api/tickets", json=data)
        self.assertEqual(case.status_code, 201)
        path = "/api/tickets/" + str(case.json()["ticket_id"])
        with database() as db:
            db.execute("DELETE FROM relay_customer_grants")
        self.assertEqual(self.http.get(path).status_code, 404)
        for suffix, body in [("/turns", {"question":"Follow up"}), ("/review", {"action":"resolve","question":"Review note"})]:
            self.assertEqual(self.http.post(path+suffix, json=body).status_code, 404)
        workspace = self.http.get("/api/workspace").json()
        self.assertEqual([a["customer_id"] for a in workspace["accounts"]], [1])
        self.assertTrue(all(t["customer_id"] == 1 for t in workspace["tickets"]))
        self.assertEqual(workspace["metrics"]["turns"], 0)

    def test_pool_timeout_requires_new_sign_in(self):
        with patch.object(self.module, "database", side_effect=PoolTimeout("private details")):
            with self.assertLogs("relay", level="ERROR") as logs:
                failed = self.callback()
        self.assertEqual(failed.status_code, 503)
        self.assertIn('href="/auth/login"', failed.text)
        self.assertEqual(failed.headers["cache-control"], "no-store")
        self.assertNotIn("relay", self.http.cookies)
        self.assertNotIn("private details", failed.text + str(logs.output))
        self.assertNotIn("code=", str(logs.output))
        self.assertEqual(self.callback().status_code, 303)

    def test_invalid_identity_or_callback_denied(self):
        self.assertEqual(self.http.get("/auth/callback?code=fixture&state=unknown").status_code, 401)
        self.assertEqual(self.callback(sub="unmapped").status_code, 403)
        for overrides in ({"nonce":"wrong"}, {"aud":"other"}, {"iss":"https://other.test/"}, {"exp":int(time.time())-500}):
            with self.subTest(claims=overrides):
                self.assertEqual(self.callback(**overrides).status_code, 401)
        self.assertEqual(self.http.get("/api/workspace").status_code, 401)
