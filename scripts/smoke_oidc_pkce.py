"""Opt-in live Keycloak Authorization Code + PKCE and WebSocket-ticket smoke.

This script is deliberately fixed to the repository's loopback-only development
realm and dispatcher identity.  It never prints response bodies, credentials,
authorization codes, access tokens, tickets, cookies, or URLs containing query
parameters.  Output consists only of stable stage names and PASS/FAIL markers.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import secrets
import socket
import tempfile
import time
import uuid
from collections.abc import Sequence
from contextlib import suppress
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import httpx
import uvicorn
import websockets
from websockets.exceptions import InvalidStatus
from websockets.typing import Origin, Subprotocol

from backend.app.main import create_app
from backend.app.settings import Settings

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PASSWORD_FILE = _PROJECT_ROOT / ".secrets" / "keycloak_dispatcher_password"
_REALM_FILE = _PROJECT_ROOT / "infra" / "keycloak" / "realm-last-mile.json"
_KEYCLOAK_ORIGIN = "http://localhost:8081"
_REALM = "last-mile"
_CLIENT_ID = "last-mile-web"
_USERNAME = "demo-dispatcher"
_BROWSER_ORIGIN = "http://localhost:5173"
_REDIRECT_URI = f"{_BROWSER_ORIGIN}/oidc-smoke-callback"
_VALKEY_URL = "valkey://127.0.0.1:6380/0"


class SmokeFailure(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.credential_id = ""
        self._inside_login_form = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = dict(attrs)
        if tag == "form" and self.action is None:
            action = attributes.get("action")
            method = (attributes.get("method") or "get").lower()
            if action and method == "post":
                self.action = action
                self._inside_login_form = True
        elif tag == "input" and self._inside_login_form:
            if attributes.get("name") == "credentialId":
                self.credential_id = attributes.get("value") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._inside_login_form = False


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode_unverified_access_claims(access_token: str) -> dict[str, Any]:
    """Check expected claim presence only; API signature validation remains authoritative."""

    parts = access_token.split(".")
    if len(parts) != 3:
        raise SmokeFailure("ACCESS_TOKEN_FORMAT_INVALID")
    padding = "=" * (-len(parts[1]) % 4)
    try:
        decoded: Any = json.loads(
            base64.urlsafe_b64decode(f"{parts[1]}{padding}".encode("ascii"))
        )
    except (ValueError, UnicodeDecodeError) as exc:
        raise SmokeFailure("ACCESS_TOKEN_CLAIMS_INVALID") from exc
    if not isinstance(decoded, dict):
        raise SmokeFailure("ACCESS_TOKEN_CLAIMS_INVALID")
    return decoded


def _assert_expected_unverified_claim_shape(access_token: str) -> None:
    claims = _decode_unverified_access_claims(access_token)
    if claims.get("iss") != f"{_KEYCLOAK_ORIGIN}/realms/{_REALM}":
        raise SmokeFailure("ACCESS_TOKEN_ISSUER_MISSING")
    audience = claims.get("aud")
    audiences = (
        {audience}
        if isinstance(audience, str)
        else {item for item in audience if isinstance(item, str)}
        if isinstance(audience, list)
        else set()
    )
    if "last-mile-api" not in audiences:
        raise SmokeFailure("ACCESS_TOKEN_API_AUDIENCE_MISSING")
    realm_access = claims.get("realm_access")
    roles = realm_access.get("roles", []) if isinstance(realm_access, dict) else []
    if "dispatcher" not in roles:
        raise SmokeFailure("ACCESS_TOKEN_DISPATCHER_ROLE_MISSING")
    expiry = claims.get("exp")
    if not isinstance(expiry, (int, float)) or float(expiry) <= time.time():
        raise SmokeFailure("ACCESS_TOKEN_EXPIRY_INVALID")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise SmokeFailure("ACCESS_TOKEN_SUBJECT_MISSING")


def _safe_problem_reason(response: httpx.Response) -> str:
    allowed_reasons = {
        "BEARER_TOKEN_REQUIRED",
        "JWKS_NO_USABLE_SIGNING_KEYS",
        "JWKS_UNAVAILABLE",
        "TOKEN_ALGORITHM_OR_KEY_INVALID",
        "TOKEN_CLAIMS_INVALID",
        "TOKEN_HEADER_INVALID",
        "TOKEN_KEY_UNKNOWN",
        "TOKEN_ROLE_REQUIRED",
        "TOKEN_SUBJECT_INVALID",
    }
    try:
        payload: Any = response.json()
    except ValueError:
        return "NO_SAFE_REASON"
    reason = payload.get("reason_code") if isinstance(payload, dict) else None
    return reason if reason in allowed_reasons else "NO_SAFE_REASON"


def _assert_fixed_development_client() -> None:
    document = json.loads(_REALM_FILE.read_text(encoding="utf-8"))
    if document.get("realm") != _REALM or "Local Development" not in str(
        document.get("displayName")
    ):
        raise SmokeFailure("COMMITTED_REALM_NOT_DEVELOPMENT_ONLY")
    clients = {
        item.get("clientId"): item
        for item in document.get("clients", [])
        if isinstance(item, dict)
    }
    client = clients.get(_CLIENT_ID)
    if not isinstance(client, dict):
        raise SmokeFailure("COMMITTED_BROWSER_CLIENT_MISSING")
    if (
        client.get("publicClient") is not True
        or client.get("standardFlowEnabled") is not True
        or client.get("directAccessGrantsEnabled") is not False
        or client.get("serviceAccountsEnabled") is not False
        or client.get("attributes", {}).get("pkce.code.challenge.method") != "S256"
        or not any(
            _REDIRECT_URI.startswith(str(pattern).removesuffix("*"))
            for pattern in client.get("redirectUris", [])
        )
    ):
        raise SmokeFailure("COMMITTED_BROWSER_CLIENT_POLICY_INVALID")


def _read_dispatcher_password() -> str:
    resolved = _PASSWORD_FILE.resolve(strict=True)
    secret_root = (_PROJECT_ROOT / ".secrets").resolve(strict=True)
    if resolved.parent != secret_root or not resolved.is_file():
        raise SmokeFailure("DISPATCHER_PASSWORD_FILE_INVALID")
    password = resolved.read_text(encoding="utf-8").strip()
    if len(password) < 20 or len(password) > 512:
        raise SmokeFailure("DISPATCHER_PASSWORD_INVALID")
    return password


def _assert_keycloak_action(action: str) -> str:
    absolute = urljoin(f"{_KEYCLOAK_ORIGIN}/", action)
    parsed = urlparse(absolute)
    expected = urlparse(_KEYCLOAK_ORIGIN)
    if (
        parsed.scheme != expected.scheme
        or parsed.hostname != expected.hostname
        or parsed.port != expected.port
        or parsed.username
        or parsed.password
        or not parsed.path.startswith(f"/realms/{_REALM}/login-actions/")
        or parsed.fragment
    ):
        raise SmokeFailure("LOGIN_FORM_ACTION_FORBIDDEN")
    return absolute


def _loopback_browser_cookie_header(cookies: httpx.Cookies) -> str:
    """Emulate browsers' localhost Secure-cookie exception for Keycloak dev HTTP.

    Keycloak correctly marks its authentication-session cookies Secure. Browsers
    treat localhost as a potentially trustworthy origin, while httpx deliberately
    applies the stricter generic HTTP rule and withholds them. Copying only these
    allow-listed cookies to the immediately following request on the same fixed
    loopback origin preserves the server policy without changing the realm.
    """

    allowed = {"AUTH_SESSION_ID", "KC_AUTH_SESSION_HASH", "KC_RESTART"}
    values: dict[str, str] = {}
    for cookie in cookies.jar:
        if cookie.name not in allowed:
            continue
        if cookie.domain not in {"localhost", "localhost.local"}:
            raise SmokeFailure("KEYCLOAK_SESSION_COOKIE_DOMAIN_INVALID")
        if not cookie.path.startswith(f"/realms/{_REALM}/"):
            raise SmokeFailure("KEYCLOAK_SESSION_COOKIE_PATH_INVALID")
        value = str(cookie.value)
        if not value or any(character in value for character in "\r\n;"):
            raise SmokeFailure("KEYCLOAK_SESSION_COOKIE_INVALID")
        values[cookie.name] = value
    if not {"AUTH_SESSION_ID", "KC_AUTH_SESSION_HASH"}.issubset(values):
        raise SmokeFailure("KEYCLOAK_SESSION_COOKIE_MISSING")
    return "; ".join(f"{name}={values[name]}" for name in sorted(values))


async def _authorization_code_login(password: str) -> str:
    verifier = _base64url(secrets.token_bytes(48))
    challenge = _base64url(hashlib.sha256(verifier.encode("ascii")).digest())
    expected_state = _base64url(secrets.token_bytes(24))
    nonce = _base64url(secrets.token_bytes(24))
    authorize_url = (
        f"{_KEYCLOAK_ORIGIN}/realms/{_REALM}/protocol/openid-connect/auth"
    )
    token_url = (
        f"{_KEYCLOAK_ORIGIN}/realms/{_REALM}/protocol/openid-connect/token"
    )
    authorize_parameters = {
        "client_id": _CLIENT_ID,
        "redirect_uri": _REDIRECT_URI,
        "response_type": "code",
        "scope": "openid",
        "state": expected_state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "login",
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(10),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": "last-mile-oidc-pkce-smoke/1"},
    ) as client:
        login_page = await client.get(authorize_url, params=authorize_parameters)
        if login_page.status_code != 200:
            raise SmokeFailure("AUTHORIZATION_PAGE_UNAVAILABLE")
        parser = _LoginFormParser()
        parser.feed(login_page.text)
        if parser.action is None:
            raise SmokeFailure("KEYCLOAK_LOGIN_FORM_NOT_FOUND")
        login_action = _assert_keycloak_action(parser.action)
        cookie_header = _loopback_browser_cookie_header(client.cookies)
        try:
            login_response = await client.post(
                login_action,
                data={
                    "username": _USERNAME,
                    "password": password,
                    "credentialId": parser.credential_id,
                },
                headers={"Cookie": cookie_header},
            )
        finally:
            cookie_header = ""
        if login_response.status_code not in {302, 303}:
            raise SmokeFailure("KEYCLOAK_LOGIN_REJECTED")
        location = login_response.headers.get("Location")
        if not location:
            raise SmokeFailure("AUTHORIZATION_REDIRECT_MISSING")
        redirect = urlparse(urljoin(_REDIRECT_URI, location))
        expected_redirect = urlparse(_REDIRECT_URI)
        if (
            redirect.scheme != expected_redirect.scheme
            or redirect.hostname != expected_redirect.hostname
            or redirect.port != expected_redirect.port
            or redirect.path != expected_redirect.path
            or redirect.fragment
        ):
            raise SmokeFailure("AUTHORIZATION_REDIRECT_FORBIDDEN")
        parameters = parse_qs(redirect.query, strict_parsing=True)
        if parameters.get("state") != [expected_state] or "error" in parameters:
            raise SmokeFailure("AUTHORIZATION_STATE_OR_ERROR_INVALID")
        codes = parameters.get("code")
        if not codes or len(codes) != 1 or not codes[0]:
            raise SmokeFailure("AUTHORIZATION_CODE_MISSING")
        code = codes[0]
        token_response = await client.post(
            token_url,
            content=urlencode(
                {
                    "grant_type": "authorization_code",
                    "client_id": _CLIENT_ID,
                    "redirect_uri": _REDIRECT_URI,
                    "code": code,
                    "code_verifier": verifier,
                }
            ),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_response.status_code != 200:
            raise SmokeFailure("AUTHORIZATION_CODE_EXCHANGE_REJECTED")
        try:
            payload: Any = token_response.json()
        except ValueError as exc:
            raise SmokeFailure("TOKEN_RESPONSE_INVALID") from exc
        if not isinstance(payload, dict):
            raise SmokeFailure("TOKEN_RESPONSE_INVALID")
        access_token = payload.get("access_token")
        if (
            not isinstance(access_token, str)
            or len(access_token) < 100
            or any(character.isspace() for character in access_token)
        ):
            raise SmokeFailure("ACCESS_TOKEN_INVALID")
        return access_token


def _temporary_api_settings(runtime_root: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        public_origin=_BROWSER_ORIGIN,
        cors_origins=[_BROWSER_ORIGIN],
        database_url=f"sqlite+aiosqlite:///{(runtime_root / 'oidc-smoke.sqlite3').as_posix()}",
        database_url_file=None,
        auto_create_schema=True,
        demo_auth_enabled=False,
        enforce_idempotency=True,
        valkey_ephemeral_url=_VALKEY_URL,
        oidc_issuer=f"{_KEYCLOAK_ORIGIN}/realms/{_REALM}",
        oidc_internal_jwks_url=(
            f"{_KEYCLOAK_ORIGIN}/realms/{_REALM}/protocol/openid-connect/certs"
        ),
        oidc_audience="last-mile-api",
        oidc_client_id=_CLIENT_ID,
        oidc_allowed_jwks_hosts=["localhost"],
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
        object_store_backend="filesystem",
        object_store_filesystem_root=runtime_root / "objects",
        audio_quarantine_dir=runtime_root / "audio-quarantine",
        audio_promoted_dir=runtime_root / "audio-promoted",
    )


def _listener() -> tuple[socket.socket, int]:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    listener.setblocking(False)
    port = int(listener.getsockname()[1])
    return listener, port


async def _wait_for_server(server: uvicorn.Server) -> None:
    for _ in range(100):
        if server.started:
            return
        await asyncio.sleep(0.05)
    raise SmokeFailure("TEMPORARY_API_START_TIMEOUT")


async def _exercise_api_and_websocket(access_token: str, runtime_root: Path) -> None:
    listener, port = _listener()
    settings = _temporary_api_settings(runtime_root)
    application = create_app(settings)
    configuration = uvicorn.Config(
        application,
        host="127.0.0.1",
        port=port,
        log_level="critical",
        access_log=False,
        ws_max_size=settings.websocket_max_message_bytes,
    )
    server = uvicorn.Server(configuration)
    server_task = asyncio.create_task(server.serve(sockets=[listener]))
    api_origin = f"http://127.0.0.1:{port}"
    try:
        await _wait_for_server(server)
        authorization = {"Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(
            base_url=api_origin,
            timeout=httpx.Timeout(10),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            identity_response = await client.get(
                "/api/v1/auth/me", headers=authorization
            )
            if identity_response.status_code != 200:
                reason = _safe_problem_reason(identity_response)
                raise SmokeFailure(
                    f"BEARER_API_ACCESS_REJECTED_{identity_response.status_code}_{reason}"
                )
            try:
                identity: Any = identity_response.json()
            except ValueError as exc:
                raise SmokeFailure("BEARER_IDENTITY_RESPONSE_INVALID") from exc
            if (
                not isinstance(identity, dict)
                or identity.get("user_id") is None
                or "dispatcher" not in identity.get("roles", [])
                or identity.get("demo_auth") is not False
            ):
                raise SmokeFailure("BEARER_IDENTITY_CLAIMS_INVALID")
            print("stage=bearer_api_access result=PASS")

            incident_response = await client.post(
                "/api/v1/incidents",
                headers=authorization
                | {"Idempotency-Key": f"oidc-smoke-{uuid.uuid4()}"},
                json={
                    "source_mode": "text",
                    "scenario_id": f"sim-oidc-protocol-smoke-{uuid.uuid4()}",
                    "client_timezone": "Asia/Kolkata",
                },
            )
            if incident_response.status_code != 201:
                raise SmokeFailure("OIDC_INCIDENT_CREATE_REJECTED")
            try:
                incident: Any = incident_response.json()
            except ValueError as exc:
                raise SmokeFailure("OIDC_INCIDENT_RESPONSE_INVALID") from exc
            incident_id = incident.get("id") if isinstance(incident, dict) else None
            if not isinstance(incident_id, str) or not incident_id:
                raise SmokeFailure("OIDC_INCIDENT_RESPONSE_INVALID")

            ticket_response = await client.post(
                "/api/v1/event-stream-tickets",
                headers=authorization
                | {"Origin": _BROWSER_ORIGIN, "Cache-Control": "no-store"},
                json={"incident_id": incident_id, "after_sequence": 0},
            )
            if (
                ticket_response.status_code != 201
                or ticket_response.headers.get("Cache-Control") != "no-store"
            ):
                raise SmokeFailure("EVENT_STREAM_TICKET_MINT_REJECTED")
            try:
                ticket_payload: Any = ticket_response.json()
            except ValueError as exc:
                raise SmokeFailure("EVENT_STREAM_TICKET_RESPONSE_INVALID") from exc
            ticket = (
                ticket_payload.get("websocket_subprotocol")
                if isinstance(ticket_payload, dict)
                else None
            )
            if (
                not isinstance(ticket, str)
                or not ticket.startswith("last-mile.events.v1.ticket.")
                or ticket in str(ticket_response.request.url)
            ):
                raise SmokeFailure("EVENT_STREAM_TICKET_RESPONSE_INVALID")
            print("stage=event_stream_ticket_mint result=PASS")

        websocket_url = f"ws://127.0.0.1:{port}/ws/v1/events"
        websocket_origin = Origin(_BROWSER_ORIGIN)
        websocket_protocol = Subprotocol(ticket)
        async with websockets.connect(
            websocket_url,
            origin=websocket_origin,
            subprotocols=[websocket_protocol],
            compression=None,
            proxy=None,
            open_timeout=5,
            close_timeout=2,
            max_size=settings.websocket_max_message_bytes,
        ) as websocket:
            if websocket.subprotocol != ticket:
                raise SmokeFailure("WEBSOCKET_SUBPROTOCOL_NOT_ECHOED")
            await websocket.send(
                json.dumps(
                    {
                        "type": "subscribe",
                        "incident_id": incident_id,
                        "after_sequence": 0,
                    },
                    separators=(",", ":"),
                )
            )
            subscribed = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
            if (
                not isinstance(subscribed, dict)
                or subscribed.get("type") != "subscribed"
                or subscribed.get("incident_id") != incident_id
                or subscribed.get("after_sequence") != 0
            ):
                raise SmokeFailure("WEBSOCKET_SUBSCRIPTION_INVALID")
        print("stage=websocket_ticket_handshake result=PASS")

        try:
            async with websockets.connect(
                websocket_url,
                origin=websocket_origin,
                subprotocols=[websocket_protocol],
                compression=None,
                proxy=None,
                open_timeout=5,
                close_timeout=2,
                max_size=settings.websocket_max_message_bytes,
            ):
                raise SmokeFailure("WEBSOCKET_TICKET_REPLAY_ACCEPTED")
        except InvalidStatus as exc:
            if exc.response.status_code not in {401, 403}:
                raise SmokeFailure("WEBSOCKET_TICKET_REPLAY_RESULT_INVALID") from exc
        print("stage=websocket_ticket_replay_rejected result=PASS")
    finally:
        access_token = ""
        server.should_exit = True
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(server_task, timeout=10)
        if not server_task.done():
            server_task.cancel()
            with suppress(asyncio.CancelledError):
                await server_task
        listener.close()


async def _run() -> None:
    _assert_fixed_development_client()
    print("stage=development_client_policy result=PASS")
    password = _read_dispatcher_password()
    try:
        access_token = await _authorization_code_login(password)
    finally:
        password = ""
    print("stage=authorization_code_pkce result=PASS")
    _assert_expected_unverified_claim_shape(access_token)
    print("stage=expected_access_claim_presence result=PASS")
    try:
        with tempfile.TemporaryDirectory(prefix="last-mile-oidc-smoke-") as directory:
            await _exercise_api_and_websocket(access_token, Path(directory))
    finally:
        access_token = ""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--acknowledge-local-development-identity",
        action="store_true",
        help=(
            "Required acknowledgement that this reads the local demo-dispatcher secret and "
            "contacts only the loopback development Keycloak/Valkey services."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.acknowledge_local_development_identity:
        print("OIDC_PKCE_SMOKE=SKIP reason=EXPLICIT_ACKNOWLEDGEMENT_REQUIRED")
        return 2
    try:
        asyncio.run(_run())
    except SmokeFailure as exc:
        print(f"OIDC_PKCE_SMOKE=FAIL code={exc.code}")
        return 1
    except Exception as exc:
        safe_type = type(exc).__name__.upper()[:80]
        print(f"OIDC_PKCE_SMOKE=FAIL code=UNEXPECTED_{safe_type}")
        return 1
    print("OIDC_PKCE_SMOKE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
