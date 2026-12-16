"""Fail-closed loader for immutable, versioned domain-agent prompts."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path, PurePosixPath


class PromptCatalogError(ValueError):
    """Base error for invalid catalog metadata or prompt artifacts."""


class PromptIntegrityError(PromptCatalogError):
    """The on-disk prompt does not match its reviewed catalog entry."""


class PromptRenderError(PromptCatalogError):
    """A caller supplied an invalid set of prompt variables."""


class PromptAgent(StrEnum):
    """The exact five existing decision-agent class names."""

    INTAKE = "IntakeUncertaintyAgent"
    ALLOCATION = "JointResourceAllocationAgent"
    HOSPITAL = "HospitalNegotiationReadinessAgent"
    MOBILITY = "TwoLegMobilityAgent"
    TRAFFIC = "TrafficPriorityCoordinationAgent"


_SEMVER = re.compile(r"[1-9]\d*\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_PLACEHOLDER = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")
_COMMON_VARIABLES = (
    "observation_json",
    "proposal_contract_json",
    "deterministic_policy_json",
)
_DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "config" / "agent-prompts"


def _canonical_text(raw: bytes, path: Path) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PromptIntegrityError(f"prompt is not valid UTF-8: {path}") from exc
    if text.startswith("\ufeff"):
        raise PromptIntegrityError(f"prompt must not contain a UTF-8 BOM: {path}")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _content_sha256(text: str) -> str:
    """Hash canonical UTF-8/LF content so provenance is cross-platform."""

    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PromptSpec:
    agent: PromptAgent
    version: str
    relative_path: str
    required_variables: tuple[str, ...]
    expected_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.agent, PromptAgent):
            raise PromptCatalogError("prompt agent must be one of the fixed five agents")
        if _SEMVER.fullmatch(self.version) is None:
            raise PromptCatalogError("prompt version must be a positive semantic version")
        if "\\" in self.relative_path:
            raise PromptCatalogError("prompt paths must use portable forward slashes")
        relative = PurePosixPath(self.relative_path)
        if relative.is_absolute() or not relative.parts or ".." in relative.parts:
            raise PromptCatalogError("prompt path must stay inside the catalog root")
        if len(set(self.required_variables)) != len(self.required_variables):
            raise PromptCatalogError("prompt variables must be unique")
        if not self.required_variables or any(
            re.fullmatch(r"[a-z][a-z0-9_]*", name) is None
            for name in self.required_variables
        ):
            raise PromptCatalogError("prompt variables must use non-empty snake_case names")
        if _SHA256.fullmatch(self.expected_sha256) is None:
            raise PromptCatalogError("expected_sha256 must be a lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class PromptProvenance:
    agent: PromptAgent
    version: str
    relative_path: str
    template_sha256: str
    required_variables: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    text: str
    rendered_sha256: str
    provenance: PromptProvenance


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    text: str
    provenance: PromptProvenance

    def render(self, variables: Mapping[str, str]) -> RenderedPrompt:
        """Render exactly the reviewed variables without evaluating inserted text."""

        if any(not isinstance(name, str) for name in variables):
            raise PromptRenderError("prompt variable names must be strings")
        required = set(self.provenance.required_variables)
        supplied = set(variables)
        missing = sorted(required - supplied)
        unexpected = sorted(supplied - required)
        if missing or unexpected:
            details: list[str] = []
            if missing:
                details.append(f"missing={','.join(missing)}")
            if unexpected:
                details.append(f"unexpected={','.join(unexpected)}")
            raise PromptRenderError("invalid prompt variables: " + "; ".join(details))
        for name in self.provenance.required_variables:
            value = variables[name]
            if not isinstance(value, str) or not value.strip():
                raise PromptRenderError(f"prompt variable {name!r} must be a non-empty string")

        # re.sub does not recursively interpret braces inside replacement values,
        # which keeps untrusted observation text inert at the template layer.
        rendered = _PLACEHOLDER.sub(lambda match: variables[match.group(1)], self.text)
        return RenderedPrompt(
            text=rendered,
            rendered_sha256=_content_sha256(rendered),
            provenance=self.provenance,
        )


DEFAULT_PROMPT_SPECS: tuple[PromptSpec, ...] = (
    PromptSpec(
        agent=PromptAgent.INTAKE,
        version="1.0.0",
        relative_path="v1/intake-uncertainty.md",
        required_variables=_COMMON_VARIABLES,
        expected_sha256="0005a7ccf292c2e4a2960fa12bc94c5300fff716a5cb3c19ed05f6cba45f9948",
    ),
    PromptSpec(
        agent=PromptAgent.ALLOCATION,
        version="1.0.0",
        relative_path="v1/joint-resource-allocation.md",
        required_variables=_COMMON_VARIABLES,
        expected_sha256="08fa8dfecd1ec907ea5f67360f276a7fef94e42a0eb3a1c363a6378e46cf1aa5",
    ),
    PromptSpec(
        agent=PromptAgent.HOSPITAL,
        version="1.0.0",
        relative_path="v1/hospital-negotiation-readiness.md",
        required_variables=_COMMON_VARIABLES,
        expected_sha256="92b49fabf54ad542dd5e790e9dc2a6bed260597d1dafdde927168013012fd885",
    ),
    PromptSpec(
        agent=PromptAgent.MOBILITY,
        version="1.0.0",
        relative_path="v1/two-leg-mobility.md",
        required_variables=_COMMON_VARIABLES,
        expected_sha256="7d661137a514537861a6515211793ad3fbbe9474e05b44b0d1a9baba09146c0b",
    ),
    PromptSpec(
        agent=PromptAgent.TRAFFIC,
        version="1.0.0",
        relative_path="v1/traffic-priority-coordination.md",
        required_variables=_COMMON_VARIABLES,
        expected_sha256="03e12ee6c423d39edfba890543065f173f3eae2674188b6fbd0a1b3d7e367c9a",
    ),
)


class PromptCatalog:
    """Load reviewed prompt artifacts while rejecting drift and path escape."""

    def __init__(
        self,
        root: Path = _DEFAULT_ROOT,
        specs: Sequence[PromptSpec] = DEFAULT_PROMPT_SPECS,
    ) -> None:
        self._root = root.resolve()
        self._specs = {spec.agent: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise PromptCatalogError("catalog contains duplicate agent entries")

    @property
    def agent_names(self) -> tuple[str, ...]:
        return tuple(spec.agent.value for spec in self._specs.values())

    def load(self, agent: PromptAgent | str) -> PromptTemplate:
        try:
            key = PromptAgent(agent)
        except ValueError as exc:
            raise PromptCatalogError(f"unknown prompt agent: {agent!r}") from exc
        spec = self._specs.get(key)
        if spec is None:
            raise PromptCatalogError(f"prompt is not catalogued for agent: {key.value}")

        relative = PurePosixPath(spec.relative_path)
        path = self._root.joinpath(*relative.parts).resolve()
        try:
            path.relative_to(self._root)
        except ValueError as exc:
            raise PromptIntegrityError("resolved prompt path escaped the catalog root") from exc
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise PromptIntegrityError(f"unable to read catalogued prompt: {path}") from exc
        text = _canonical_text(raw, path)
        if not text.strip():
            raise PromptIntegrityError(f"catalogued prompt is empty: {path}")
        actual_sha256 = _content_sha256(text)
        if not compare_digest(actual_sha256, spec.expected_sha256):
            raise PromptIntegrityError(
                f"prompt SHA-256 mismatch for {spec.agent.value} version {spec.version}"
            )

        placeholders = _PLACEHOLDER.findall(text)
        without_valid_placeholders = _PLACEHOLDER.sub("", text)
        if "{{" in without_valid_placeholders or "}}" in without_valid_placeholders:
            raise PromptIntegrityError("prompt contains malformed template placeholders")
        counts = Counter(placeholders)
        expected = set(spec.required_variables)
        if set(placeholders) != expected or any(counts[name] != 1 for name in expected):
            raise PromptIntegrityError(
                "prompt placeholders must match the catalog exactly and occur once each"
            )

        return PromptTemplate(
            text=text,
            provenance=PromptProvenance(
                agent=spec.agent,
                version=spec.version,
                relative_path=spec.relative_path,
                template_sha256=actual_sha256,
                required_variables=spec.required_variables,
            ),
        )

    def load_all(self) -> tuple[PromptTemplate, ...]:
        return tuple(self.load(spec.agent) for spec in self._specs.values())
