"""Stable application errors rendered as RFC 9457 problem details."""

from __future__ import annotations


class ApplicationError(Exception):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status_code: int = 409,
        extra: dict[str, object] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code
        self.extra = extra or {}


def not_found(resource: str) -> ApplicationError:
    return ApplicationError(
        f"{resource.upper()}_NOT_FOUND",
        f"The requested {resource.replace('_', ' ')} was not found.",
        status_code=404,
    )


def version_conflict(current: int) -> ApplicationError:
    return ApplicationError(
        "RESOURCE_VERSION_CONFLICT",
        "The resource changed after the client snapshot was created.",
        status_code=409,
        extra={"current_version": current},
    )
