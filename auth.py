"""Single-user OAuth for the Garmin MCP server.

Claude ("Connexion au navigateur") registers itself, sends the user to /login,
and the user types LOGIN_PASSWORD. Everything (client ids, codes, tokens) is an
HMAC-signed blob, so nothing is lost when Render restarts the free instance.
Changing SIGNING_KEY logs every client out.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from typing import Any

from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

SIGNING_KEY = os.environ.get("SIGNING_KEY", "").encode()
LOGIN_PASSWORD = os.environ.get("LOGIN_PASSWORD", "")
if len(SIGNING_KEY) < 32:
    raise SystemExit("SIGNING_KEY must be a random string of at least 32 characters.")
if len(LOGIN_PASSWORD) < 12:
    raise SystemExit("LOGIN_PASSWORD must be at least 12 characters.")

ACCESS_TTL = 60 * 60                 # 1 hour
REFRESH_TTL = 90 * 24 * 60 * 60      # 90 days
CODE_TTL = 5 * 60                    # 5 minutes
LOGIN_TTL = 15 * 60                  # the login page link is valid 15 minutes
SCOPE = "garmin"

# Only Claude's own OAuth callback hosts may receive codes.
ALLOWED_REDIRECT_HOSTS = {"claude.ai", "claude.com"}


# --------------------------------------------------------------------------
# Signing helpers
# --------------------------------------------------------------------------
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(kind: str, payload: dict[str, Any]) -> str:
    body = _b64(json.dumps({"k": kind, **payload}, separators=(",", ":")).encode())
    mac = hmac.new(SIGNING_KEY, body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(mac)}"


def unsign(kind: str, token: str) -> dict[str, Any] | None:
    try:
        body, mac = token.split(".", 1)
        expected = hmac.new(SIGNING_KEY, body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(mac)):
            return None
        data = json.loads(_unb64(body))
    except Exception:  # noqa: BLE001
        return None
    if data.get("k") != kind:
        return None
    if "exp" in data and data["exp"] < time.time():
        return None
    return data


def _client_secret(client_id: str) -> str:
    return hmac.new(SIGNING_KEY, b"secret:" + client_id.encode(), hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------
# Login rate limiting (per process; plenty for one user)
# --------------------------------------------------------------------------
_fail_lock = threading.Lock()
_failures: list[float] = []
MAX_FAILURES = 5
FAIL_WINDOW = 15 * 60


def _locked_out() -> bool:
    now = time.time()
    with _fail_lock:
        _failures[:] = [t for t in _failures if now - t < FAIL_WINDOW]
        return len(_failures) >= MAX_FAILURES


def _record_failure() -> None:
    with _fail_lock:
        _failures.append(time.time())


# --------------------------------------------------------------------------
# OAuth provider
# --------------------------------------------------------------------------
class SingleUserProvider:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    # --- clients (dynamic registration, stateless) -------------------------
    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        for uri in client_info.redirect_uris or []:
            if uri.scheme != "https" or uri.host not in ALLOWED_REDIRECT_HOSTS:
                raise RegistrationError("invalid_redirect_uri", "Only Claude may use this connector.")
        meta = {
            "r": [str(u) for u in client_info.redirect_uris or []],
            "m": client_info.token_endpoint_auth_method or "client_secret_post",
            "n": (client_info.client_name or "")[:60],
        }
        # The handler returns this same object, so Claude receives our ids.
        client_info.client_id = sign("client", meta)
        if client_info.token_endpoint_auth_method != "none":
            client_info.client_secret = _client_secret(client_info.client_id)
            client_info.client_secret_expires_at = 0
        client_info.scope = SCOPE

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        meta = unsign("client", client_id)
        if meta is None:
            return None
        method = meta.get("m", "client_secret_post")
        return OAuthClientInformationFull(
            client_id=client_id,
            client_secret=None if method == "none" else _client_secret(client_id),
            client_secret_expires_at=None if method == "none" else 0,
            redirect_uris=meta.get("r") or None,
            token_endpoint_auth_method=method,
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope=SCOPE,
            client_name=meta.get("n") or None,
        )

    # --- authorize: send the user to our password page ----------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        uri = params.redirect_uri
        if uri.scheme != "https" or uri.host not in ALLOWED_REDIRECT_HOSTS:
            raise AuthorizeError("invalid_request", "redirect_uri not allowed")
        req = sign("login", {
            "c": client.client_id,
            "s": params.state,
            "ch": params.code_challenge,
            "ru": str(uri),
            "rx": params.redirect_uri_provided_explicitly,
            "res": params.resource,
            "exp": time.time() + LOGIN_TTL,
        })
        return f"{self.base_url}/login?req={req}"

    # --- authorization codes ------------------------------------------------
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        data = unsign("code", authorization_code)
        if data is None or data["c"] != client.client_id:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=[SCOPE],
            expires_at=data["exp"],
            client_id=data["c"],
            code_challenge=data["ch"],
            redirect_uri=AnyUrl(data["ru"]),
            redirect_uri_provided_explicitly=data["rx"],
            resource=data.get("res"),
            subject="owner",
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        return self._issue(client.client_id, authorization_code.resource)

    # --- refresh tokens -----------------------------------------------------
    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        data = unsign("refresh", refresh_token)
        if data is None or data["c"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token, client_id=data["c"], scopes=[SCOPE],
            expires_at=int(data["exp"]), resource=data.get("res"), subject="owner",
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        return self._issue(client.client_id, refresh_token.resource)

    # --- access tokens ------------------------------------------------------
    async def load_access_token(self, token: str) -> AccessToken | None:
        data = unsign("access", token)
        if data is None:
            return None
        return AccessToken(
            token=token, client_id=data["c"], scopes=[SCOPE],
            expires_at=int(data["exp"]), resource=data.get("res"), subject="owner",
        )

    async def revoke_token(self, token: Any) -> None:
        # Stateless tokens: revoke everything by changing SIGNING_KEY.
        return None

    def _issue(self, client_id: str, resource: str | None) -> OAuthToken:
        now = time.time()
        access = sign("access", {"c": client_id, "res": resource, "exp": now + ACCESS_TTL,
                                 "n": secrets.token_hex(4)})
        refresh = sign("refresh", {"c": client_id, "res": resource, "exp": now + REFRESH_TTL,
                                   "n": secrets.token_hex(4)})
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_TTL,
                          refresh_token=refresh, scope=SCOPE)


# --------------------------------------------------------------------------
# Password page
# --------------------------------------------------------------------------
_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Garmin connector</title>
<style>body{{font-family:system-ui,sans-serif;background:#111;color:#eee;display:flex;justify-content:center;
padding-top:12vh;margin:0}}form{{background:#1c1c1c;padding:28px;border-radius:12px;width:min(340px,88vw)}}
h1{{font-size:20px;margin:0 0 6px}}p{{color:#aaa;font-size:14px;margin:0 0 18px}}
input{{width:100%;box-sizing:border-box;padding:12px;border-radius:8px;border:1px solid #444;background:#111;
color:#eee;font-size:16px}}button{{margin-top:14px;width:100%;padding:12px;border:0;border-radius:8px;
background:#2e7d32;color:#fff;font-size:16px;cursor:pointer}}.e{{color:#ff8a80;margin-top:12px;font-size:14px}}
</style></head><body><form method="post" action="/login">
<h1>Garmin connector</h1><p>Enter the connector password to let Claude read your Garmin data.</p>
<input type="hidden" name="req" value="{req}">
<input type="password" name="password" autocomplete="current-password" autofocus required placeholder="Password">
<button type="submit">Allow</button>{error}</form></body></html>"""

_HEADERS = {"X-Frame-Options": "DENY", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _page(req: str, error: str = "", status: int = 200) -> HTMLResponse:
    err = f'<div class="e">{html.escape(error)}</div>' if error else ""
    return HTMLResponse(_PAGE.format(req=html.escape(req, quote=True), error=err), status, headers=_HEADERS)


async def login_get(request: Request) -> Response:
    req = request.query_params.get("req", "")
    if unsign("login", req) is None:
        return HTMLResponse("This login link has expired. Start the connection again from Claude.", 400,
                            headers=_HEADERS)
    return _page(req)


async def login_post(request: Request) -> Response:
    form = await request.form()
    req = str(form.get("req", ""))
    password = str(form.get("password", ""))
    data = unsign("login", req)
    if data is None:
        return HTMLResponse("This login link has expired. Start the connection again from Claude.", 400,
                            headers=_HEADERS)
    if _locked_out():
        return _page(req, "Too many wrong attempts. Try again in 15 minutes.", 429)
    if not hmac.compare_digest(password.encode(), LOGIN_PASSWORD.encode()):
        _record_failure()
        await asyncio.sleep(1)
        return _page(req, "Wrong password.", 401)
    code = sign("code", {
        "c": data["c"], "ch": data["ch"], "ru": data["ru"], "rx": data["rx"],
        "res": data.get("res"), "exp": time.time() + CODE_TTL, "n": secrets.token_hex(8),
    })
    return RedirectResponse(construct_redirect_uri(data["ru"], code=code, state=data.get("s")), 302,
                            headers=_HEADERS)
