"""Fail-closed deployment and multi-role scope regression tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from backend.app.adapters.extraction.ollama_adapter import OllamaAdapter
from backend.app.api.dependencies import Principal
from backend.app.api.v1.router import _require_assignment_scope, _require_hospital_scope
from backend.app.application.errors import ApplicationError
from backend.app.settings import Settings


def _production_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "app_env": "production",
        "demo_auth_enabled": False,
        "enforce_idempotency": True,
        "auto_create_schema": False,
        "database_url": "postgresql+asyncpg://app:synthetic@db/last_mile",
        "database_url_file": None,
        "valkey_ephemeral_url": "valkeys://valkey-ephemeral.internal:6379/0",
        "public_origin": "https://last-mile.example.test",
        "cors_origins": ["https://last-mile.example.test"],
        "oidc_issuer": "https://identity.example.test/realms/last-mile",
        "oidc_internal_jwks_url": (
            "https://identity.example.test/realms/last-mile/protocol/openid-connect/certs"
        ),
        "oidc_allowed_jwks_hosts": ["identity.example.test"],
        "intake_llm_provider": "ollama",
        "intake_llm_allowed_providers": ["ollama"],
        "remote_llm_allowed": False,
    }
    values.update(overrides)
    return Settings(**values)


def test_production_profile_accepts_only_fail_closed_invariants() -> None:
    settings = _production_settings()
    assert settings.app_env == "production"
    assert settings.demo_auth_enabled is False
    assert settings.enforce_idempotency is True
    assert settings.auto_create_schema is False


def test_comma_separated_environment_lists_are_parsed_before_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTAKE_LLM_PROVIDER", "openai")
    monkeypatch.setenv("INTAKE_LLM_ALLOWED_PROVIDERS", "openai,ollama")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    monkeypatch.setenv("OIDC_ALLOWED_JWKS_HOSTS", "keycloak,localhost")
    settings = Settings(_env_file=None)
    assert settings.intake_llm_allowed_providers == ["openai", "ollama"]
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert settings.oidc_allowed_jwks_hosts == ["keycloak", "localhost"]


@pytest.mark.parametrize(
    "override",
    [
        {"demo_auth_enabled": True},
        {"enforce_idempotency": False},
        {"auto_create_schema": True},
        {"database_url": "sqlite+aiosqlite:///unsafe.db"},
        {"valkey_ephemeral_url": None},
        {"public_origin": "http://last-mile.example.test"},
        {"cors_origins": ["http://last-mile.example.test"]},
        {"cors_origins": ["https://another.example.test"]},
        {"oidc_issuer": "http://identity.example.test/realms/last-mile"},
        {
            "oidc_internal_jwks_url": (
                "http://identity.example.test/realms/last-mile/protocol/openid-connect/certs"
            )
        },
        {
            "oidc_internal_jwks_url": (
                "https://untrusted.example.test/realms/last-mile/protocol/openid-connect/certs"
            )
        },
        {"oidc_internal_jwks_url": "https://identity.example.test/keys"},
        {
            "oidc_internal_jwks_url": (
                "https://identity.example.test/realms/last-mile/protocol/openid-connect/certs?x=1"
            )
        },
    ],
)
def test_production_profile_rejects_unsafe_overrides(override: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _production_settings(**override)


def test_openai_origin_accepts_only_pinned_official_api_urls() -> None:
    settings = Settings(
        _env_file=None,
        openai_base_url="https://us.api.openai.com/v1/",
    )
    assert settings.openai_base_url == "https://us.api.openai.com/v1"


@pytest.mark.parametrize(
    "url",
    [
        "http://api.openai.com/v1",
        "https://example.com/v1",
        "https://user:secret@api.openai.com/v1",
        "https://api.openai.com/v1?redirect=example.com",
        "https://api.openai.com/other",
    ],
)
def test_openai_origin_rejects_unpinned_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, openai_base_url=url)


def test_openai_egress_authorities_map_to_the_same_pinned_upstream_hosts() -> None:
    config = yaml.safe_load(Path("infra/envoy/envoy.yaml").read_text(encoding="utf-8"))
    resources = config["static_resources"]
    manager = resources["listeners"][0]["filter_chains"][0]["filters"][0]["typed_config"]
    virtual_hosts = manager["route_config"]["virtual_hosts"]
    clusters = {cluster["name"]: cluster for cluster in resources["clusters"]}

    actual: dict[str, tuple[str, str, int]] = {}
    for virtual_host in virtual_hosts:
        assert len(virtual_host["domains"]) == 1
        route = virtual_host["routes"][0]
        assert route["match"] == {"connect_matcher": {}}
        cluster_name = route["route"]["cluster"]
        assert route["route"]["upgrade_configs"] == [
            {"upgrade_type": "CONNECT", "connect_config": {}}
        ]
        endpoint = clusters[cluster_name]["load_assignment"]["endpoints"][0]["lb_endpoints"][
            0
        ]["endpoint"]["address"]["socket_address"]
        actual[virtual_host["domains"][0]] = (
            cluster_name,
            endpoint["address"],
            endpoint["port_value"],
        )

    assert actual == {
        "api.openai.com:443": ("api_openai_com", "api.openai.com", 443),
        "us.api.openai.com:443": ("us_api_openai_com", "us.api.openai.com", 443),
    }
    assert set(clusters) == {"api_openai_com", "us_api_openai_com"}


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://user:secret@ollama:11434",
        "file:///tmp/ollama",
        "http://ollama:11434?redirect=example.com",
    ],
)
def test_ollama_origin_is_local_allow_list_only(url: str) -> None:
    settings = Settings(
        _env_file=None,
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
        ollama_url=url,
        ollama_allowed_hosts=["ollama", "localhost", "127.0.0.1"],
    )
    with pytest.raises(ValueError):
        OllamaAdapter(settings)


class _ScopeService:
    async def hospital_offer(self, reservation_id: str) -> dict[str, Any]:
        return {"id": reservation_id, "hospital": {"code": "SIM-HOSP-EXPECTED"}}

    async def crew_mission(self, *, assignment_id: str) -> dict[str, Any]:
        return {
            "id": assignment_id,
            "ambulance": {"code": "SIM-AMB-EXPECTED"},
            "hospital": {"code": "SIM-HOSP-EXPECTED"},
        }


@pytest.mark.asyncio
async def test_multi_role_tokens_cannot_skip_resource_scope() -> None:
    service = _ScopeService()
    hospital_dispatcher = Principal(
        subject="multi-hospital",
        roles=frozenset({"hospital", "dispatcher"}),
        hospital_code=None,
        ambulance_code=None,
    )
    with pytest.raises(ApplicationError) as hospital_error:
        await _require_hospital_scope(  # type: ignore[arg-type]
            service, hospital_dispatcher, "reservation-1"
        )
    assert hospital_error.value.code == "HOSPITAL_SCOPE_REQUIRED"

    crew_dispatcher = Principal(
        subject="multi-crew",
        roles=frozenset({"crew", "dispatcher"}),
        hospital_code=None,
        ambulance_code="SIM-AMB-WRONG",
    )
    with pytest.raises(ApplicationError) as crew_error:
        await _require_assignment_scope(  # type: ignore[arg-type]
            service, crew_dispatcher, "assignment-1", "crew"
        )
    assert crew_error.value.code == "AMBULANCE_SCOPE_FORBIDDEN"


def test_docker_context_is_deny_by_default() -> None:
    lines = [
        line.strip()
        for line in Path(".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert lines[0] == "**"
    assert not any(line.startswith("!.secrets") or line.startswith("!.env") for line in lines)
    assert "!backend/**" in lines
    assert "!frontend/**" in lines
    assert "frontend/node_modules/" in lines


def test_keycloak_realm_maps_api_audience_and_resource_scope_claims() -> None:
    realm = json.loads(Path("infra/keycloak/realm-last-mile.json").read_text(encoding="utf-8"))
    assert any(client.get("clientId") == "last-mile-api" for client in realm["clients"])
    scopes = {scope["name"]: scope for scope in realm["clientScopes"]}
    audience_mappers = scopes["last-mile-api-audience"]["protocolMappers"]
    assert audience_mappers[0]["config"]["included.client.audience"] == "last-mile-api"
    resource_mappers = scopes["last-mile-resource-scope"]["protocolMappers"]
    assert {mapper["config"]["claim.name"] for mapper in resource_mappers} == {
        "hospital_code",
        "ambulance_code",
    }
