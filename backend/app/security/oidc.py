"""Fail-closed JWT validation for a configured local Keycloak realm."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class OIDCValidationError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class OIDCConfig:
    issuer: str
    audience: str
    jwks_url: str
    client_id: str
    timeout_s: float = 3.0
    cache_ttl_s: float = 300.0


@dataclass(frozen=True, slots=True)
class OIDCPrincipal:
    subject: str
    roles: frozenset[str]
    hospital_code: str | None = None
    ambulance_code: str | None = None
    token_expires_at: datetime | None = None


class _JWK(BaseModel):
    model_config = ConfigDict(extra="allow")

    kid: str = Field(min_length=1)
    kty: str
    use: str | None = None
    alg: str | None = None
    n: str | None = None
    e: str | None = None


class _JWKS(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keys: list[_JWK]


class OIDCValidator:
    """Validate bearer JWTs without trusting token-controlled URLs or algorithms."""

    def __init__(
        self,
        config: OIDCConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allowed_jwks_hosts: frozenset[str] = frozenset({"keycloak", "127.0.0.1", "localhost"}),
    ) -> None:
        issuer = urlparse(config.issuer)
        jwks = urlparse(config.jwks_url)
        if issuer.scheme not in {"http", "https"} or not issuer.hostname:
            raise ValueError("OIDC issuer must be an absolute HTTP(S) URL")
        if jwks.scheme not in {"http", "https"} or not jwks.hostname:
            raise ValueError("OIDC JWKS URL must be an absolute HTTP(S) URL")
        if jwks.hostname.lower() not in allowed_jwks_hosts:
            raise ValueError("OIDC JWKS host is outside the configured allow-list")
        if issuer.username or issuer.password or issuer.query or issuer.fragment:
            raise ValueError("OIDC issuer must not contain credentials, query, or fragment")
        if jwks.username or jwks.password or jwks.query or jwks.fragment:
            raise ValueError("OIDC JWKS URL must not contain credentials, query, or fragment")
        expected_jwks_path = f"{issuer.path.rstrip('/')}/protocol/openid-connect/certs"
        if jwks.path.rstrip("/") != expected_jwks_path:
            raise ValueError("OIDC JWKS path must match the configured issuer realm")
        self._config = config
        self._transport = transport
        self._keys: dict[str, Any] = {}
        self._cache_deadline = 0.0

    async def validate_authorization(self, authorization: str | None) -> OIDCPrincipal:
        if authorization is None or not authorization.startswith("Bearer "):
            raise OIDCValidationError("BEARER_TOKEN_REQUIRED")
        token = authorization.removeprefix("Bearer ").strip()
        if not token:
            raise OIDCValidationError("BEARER_TOKEN_REQUIRED")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise OIDCValidationError("TOKEN_HEADER_INVALID") from exc
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise OIDCValidationError("TOKEN_ALGORITHM_OR_KEY_INVALID")
        key = await self._key(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                audience=self._config.audience,
                issuer=self._config.issuer,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise OIDCValidationError("TOKEN_CLAIMS_INVALID") from exc
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise OIDCValidationError("TOKEN_SUBJECT_INVALID")
        roles = _roles(claims, self._config.client_id)
        if not roles:
            raise OIDCValidationError("TOKEN_ROLE_REQUIRED")
        return OIDCPrincipal(
            subject=subject,
            roles=frozenset(roles),
            hospital_code=_optional_string(claims.get("hospital_code")),
            ambulance_code=_optional_string(claims.get("ambulance_code")),
            token_expires_at=datetime.fromtimestamp(float(claims["exp"]), UTC),
        )

    async def _key(self, kid: str) -> Any:
        if time.monotonic() >= self._cache_deadline:
            await self._refresh()
        key = self._keys.get(kid)
        if key is None:
            await self._refresh()
            key = self._keys.get(kid)
        if key is None:
            raise OIDCValidationError("TOKEN_KEY_UNKNOWN")
        return key

    async def _refresh(self) -> None:
        try:
            async with httpx.AsyncClient(
                timeout=self._config.timeout_s,
                follow_redirects=False,
                trust_env=False,
                transport=self._transport,
            ) as client:
                response = await client.get(self._config.jwks_url)
                response.raise_for_status()
                document = _JWKS.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError) as exc:
            raise OIDCValidationError("JWKS_UNAVAILABLE") from exc
        keys: dict[str, Any] = {}
        for item in document.keys:
            if (
                item.kty != "RSA"
                or item.use not in {None, "sig"}
                or item.alg
                not in {
                    None,
                    "RS256",
                }
            ):
                continue
            try:
                keys[item.kid] = RSAAlgorithm.from_jwk(item.model_dump_json(exclude_none=True))
            except (ValueError, TypeError):
                continue
        if not keys:
            raise OIDCValidationError("JWKS_NO_USABLE_SIGNING_KEYS")
        self._keys = keys
        self._cache_deadline = time.monotonic() + self._config.cache_ttl_s


def _roles(claims: dict[str, Any], client_id: str) -> set[str]:
    result: set[str] = set()
    realm_access = claims.get("realm_access")
    if isinstance(realm_access, dict) and isinstance(realm_access.get("roles"), list):
        result.update(role for role in realm_access["roles"] if isinstance(role, str))
    resource_access = claims.get("resource_access")
    if isinstance(resource_access, dict):
        client = resource_access.get(client_id)
        if isinstance(client, dict) and isinstance(client.get("roles"), list):
            result.update(role for role in client["roles"] if isinstance(role, str))
    allowed = {"dispatcher", "hospital", "crew", "researcher", "auditor", "admin"}
    return {role for role in result if role in allowed}


def _optional_string(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
