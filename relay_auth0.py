"""Auth0 configuration and OpenID Connect client for the Relay web application."""
import os
import re
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from authlib.integrations.starlette_client import OAuth
from starlette.middleware.sessions import SessionMiddleware


@dataclass
class Auth0:
    issuer: str
    callback_url: str
    logout_url: str
    client: object


def configure(app):
    mode = os.getenv("RELAY_AUTH_MODE", "").strip().lower()
    if mode not in {"", "password", "demo", "auth0"}:
        raise ValueError("Unknown RELAY_AUTH_MODE")
    if mode != "auth0":
        return None
    names = ("AUTH0_DOMAIN", "AUTH0_CLIENT_ID", "AUTH0_CLIENT_SECRET", "AUTH0_CALLBACK_URL",
             "AUTH0_LOGOUT_RETURN_URL", "RELAY_SESSION_SECRET")
    missing = [name for name in names if not os.getenv(name, "").strip()]
    if missing:
        raise ValueError("Missing Auth0 configuration: " + ", ".join(missing))
    domain, client_id, secret, callback, home, key = (os.environ[name].strip() for name in names)
    if not re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", domain):
        raise ValueError("AUTH0_DOMAIN must be the tenant or custom hostname")
    location = urlsplit(callback)
    if (not location.hostname or location.username or location.password or location.path != "/auth/callback"
            or location.query or location.fragment or home != f"{location.scheme}://{location.netloc}/"
            or not (location.scheme == "https" or
                    (location.scheme == "http" and location.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise ValueError("Use an HTTPS app origin (or HTTP loopback), /auth/callback and a matching logout root")
    if len(key) < 32:
        raise ValueError("RELAY_SESSION_SECRET must contain at least 32 characters")
    issuer = f"https://{domain}/"
    client = OAuth().register(name="auth0", client_id=client_id, client_secret=secret,
                              server_metadata_url=issuer + ".well-known/openid-configuration",
                              client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256",
                                             "token_endpoint_auth_method": "client_secret_basic"})
    app.add_middleware(SessionMiddleware, secret_key=key, path="/auth", session_cookie="relay_oidc",
                       https_only=location.scheme == "https", same_site="lax", max_age=600)
    logout_url = issuer + "v2/logout?" + urlencode({"client_id": client_id, "returnTo": home})
    return Auth0(issuer, callback, logout_url, client)
