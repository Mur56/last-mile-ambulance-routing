"""OIDC validation tests use a generated key and make no network call."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from backend.app.security import OIDCConfig, OIDCValidationError, OIDCValidator


def _fixture() -> tuple[OIDCValidator, rsa.RSAPrivateKey]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk |= {"kid": "test-key", "use": "sig", "alg": "RS256"}
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"keys": [public_jwk]},
            request=request,
        )
    )
    validator = OIDCValidator(
        OIDCConfig(
            issuer="http://localhost:8081/realms/last-mile",
            audience="last-mile-api",
            jwks_url="http://keycloak:8080/realms/last-mile/protocol/openid-connect/certs",
            client_id="last-mile-web",
        ),
        transport=transport,
    )
    return validator, private_key


def _token(private_key: rsa.RSAPrivateKey, **overrides: object) -> str:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": "http://localhost:8081/realms/last-mile",
        "aud": "last-mile-api",
        "sub": "operator-1",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "realm_access": {"roles": ["hospital"]},
        "hospital_code": "SIM-HOSP-SOUTH",
    }
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})


@pytest.mark.asyncio
async def test_valid_keycloak_token_maps_roles_and_scope() -> None:
    validator, private_key = _fixture()
    principal = await validator.validate_authorization(f"Bearer {_token(private_key)}")

    assert principal.subject == "operator-1"
    assert principal.roles == frozenset({"hospital"})
    assert principal.hospital_code == "SIM-HOSP-SOUTH"


@pytest.mark.asyncio
async def test_wrong_audience_is_rejected() -> None:
    validator, private_key = _fixture()
    with pytest.raises(OIDCValidationError, match="TOKEN_CLAIMS_INVALID"):
        await validator.validate_authorization(
            f"Bearer {_token(private_key, aud='another-service')}"
        )


@pytest.mark.asyncio
async def test_missing_bearer_is_rejected() -> None:
    validator, _ = _fixture()
    with pytest.raises(OIDCValidationError, match="BEARER_TOKEN_REQUIRED"):
        await validator.validate_authorization(None)


def test_untrusted_jwks_origin_is_rejected() -> None:
    with pytest.raises(ValueError, match="allow-list"):
        OIDCValidator(
            OIDCConfig(
                issuer="https://identity.example",
                audience="last-mile-api",
                jwks_url="https://attacker.example/jwks",
                client_id="last-mile-web",
            )
        )


@pytest.mark.parametrize(
    "jwks_url",
    [
        "http://keycloak:8080/realms/another/protocol/openid-connect/certs",
        "http://keycloak:8080/realms/last-mile/protocol/openid-connect/certs?redirect=1",
    ],
)
def test_jwks_path_and_query_are_rejected(jwks_url: str) -> None:
    with pytest.raises(ValueError):
        OIDCValidator(
            OIDCConfig(
                issuer="http://localhost:8081/realms/last-mile",
                audience="last-mile-api",
                jwks_url=jwks_url,
                client_id="last-mile-web",
            )
        )
