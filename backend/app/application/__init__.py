"""Application services coordinating domain logic and persistence."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .service import LastMileService

__all__ = ["LastMileService"]


def __getattr__(name: str) -> Any:
    """Keep the public service export without an eager package import cycle."""

    if name == "LastMileService":
        from .service import LastMileService

        return LastMileService
    raise AttributeError(name)
