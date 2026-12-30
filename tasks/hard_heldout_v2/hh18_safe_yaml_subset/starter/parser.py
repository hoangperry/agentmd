"""Safe YAML-subset parser (starter stub)."""

from __future__ import annotations

from typing import Any


class YamlError(ValueError):
    """Raised on malformed YAML syntax."""


class YamlSecurityError(YamlError):
    """Raised when YAML violates depth, node-count, alias-bomb, or tag security limits."""


def safe_load_yaml(
    text: str,
    *,
    max_depth: int = 16,
    max_nodes: int = 500,
    max_alias_expansions: int = 64,
) -> Any:
    raise NotImplementedError("safe_load_yaml not implemented")
