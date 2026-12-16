from __future__ import annotations

import base64
import json
import time

import httpx
import pytest

from scripts import smoke_oidc_pkce


def _segment(value: dict[str, object]) -> str:
    encoded = base64.urlsafe_b64encode(
        json.dumps(value, separators=(",", ":")).encode("utf-8")
    )
    return encoded.rstrip(b"=").decode("ascii")


def test_protocol_smoke_requires_explicit_ack_before_reading_secret(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def forbidden_read() -> str:
        raise AssertionError("secret file must not be read without acknowledgement")

    monkeypatch.setattr(smoke_oidc_pkce, "_read_dispatcher_password", forbidden_read)
    assert smoke_oidc_pkce.main([]) == 2
    assert capsys.readouterr().out.strip() == (
        "OIDC_PKCE_SMOKE=SKIP reason=EXPLICIT_ACKNOWLEDGEMENT_REQUIRED"
    )


def test_loopback_cookie_bridge_accepts_only_keycloak_session_cookie_scope() -> None:
    cookies = httpx.Cookies()
    cookies.set(
        "AUTH_SESSION_ID",
        "synthetic-auth-session",
        domain="localhost.local",
        path="/realms/last-mile/",
    )
    cookies.set(
        "KC_AUTH_SESSION_HASH",
        "synthetic-session-hash",
        domain="localhost.local",
        path="/realms/last-mile/",
    )
    header = smoke_oidc_pkce._loopback_browser_cookie_header(cookies)
    assert set(item.split("=", 1)[0] for item in header.split("; ")) == {
        "AUTH_SESSION_ID",
        "KC_AUTH_SESSION_HASH",
    }


def test_unverified_claim_presence_check_requires_api_audience_and_dispatcher() -> None:
    claims: dict[str, object] = {
        "iss": "http://localhost:8081/realms/last-mile",
        "aud": ["last-mile-api"],
        "sub": "synthetic-subject",
        "exp": int(time.time()) + 60,
        "realm_access": {"roles": ["dispatcher"]},
    }
    token = f"{_segment({'alg': 'RS256'})}.{_segment(claims)}.synthetic-signature"
    smoke_oidc_pkce._assert_expected_unverified_claim_shape(token)

    claims["aud"] = ["account"]
    missing_audience = (
        f"{_segment({'alg': 'RS256'})}.{_segment(claims)}.synthetic-signature"
    )
    with pytest.raises(
        smoke_oidc_pkce.SmokeFailure,
        match="ACCESS_TOKEN_API_AUDIENCE_MISSING",
    ):
        smoke_oidc_pkce._assert_expected_unverified_claim_shape(missing_audience)
