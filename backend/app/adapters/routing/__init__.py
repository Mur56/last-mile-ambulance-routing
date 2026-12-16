"""Routing adapters with deterministic fail-closed fallbacks."""

from .osrm import Coordinate, OSRMClient, OSRMRoute

__all__ = ["Coordinate", "OSRMClient", "OSRMRoute"]
