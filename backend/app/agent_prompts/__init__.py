"""Versioned, integrity-checked prompts for the five proposal-only agents.

This package is intentionally not connected to the operational agent runtime.
It supplies reviewable prompt artifacts for future provider adapters without
granting an LLM any mutation or actuation capability.
"""

from .catalog import (
    DEFAULT_PROMPT_SPECS,
    PromptAgent,
    PromptCatalog,
    PromptCatalogError,
    PromptIntegrityError,
    PromptProvenance,
    PromptRenderError,
    PromptSpec,
    PromptTemplate,
    RenderedPrompt,
)

__all__ = [
    "DEFAULT_PROMPT_SPECS",
    "PromptAgent",
    "PromptCatalog",
    "PromptCatalogError",
    "PromptIntegrityError",
    "PromptProvenance",
    "PromptRenderError",
    "PromptSpec",
    "PromptTemplate",
    "RenderedPrompt",
]
