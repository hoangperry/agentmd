"""Reference implementation: precedence-ordered HTTP router with 405 Allow detection."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from request import Request, Response

_INT_RE = re.compile(r"^-?\d+$")
_TYPED_PARAM_RE = re.compile(r"^<int:([A-Za-z_][A-Za-z0-9_]*)>$")
_STR_PARAM_RE = re.compile(r"^<([A-Za-z_][A-Za-z0-9_]*)>$")
_WILDCARD_RE = re.compile(r"^\*([A-Za-z_][A-Za-z0-9_]*)$")


@dataclass(frozen=True)
class _Segment:
    kind: str  # "static", "int", "str", "wild"
    rank: int  # 0, 1, 2, 3
    value: str  # literal text or param name


@dataclass(frozen=True)
class _Route:
    method: str
    pattern: str
    segments: tuple[_Segment, ...]
    handler: Callable[[Request], Response]


def _compile_pattern(pattern: str) -> tuple[_Segment, ...]:
    if not isinstance(pattern, str) or not pattern.startswith("/"):
        raise ValueError(f"Route pattern must start with '/': {pattern!r}")
    if pattern == "/":
        return ()
    trimmed = pattern[1:].rstrip("/")
    if not trimmed:
        return ()
    raw_parts = trimmed.split("/")
    segs: list[_Segment] = []
    for idx, part in enumerate(raw_parts):
        if not part:
            raise ValueError(f"Empty segment in route pattern: {pattern!r}")
        m_int = _TYPED_PARAM_RE.match(part)
        m_str = _STR_PARAM_RE.match(part)
        m_wild = _WILDCARD_RE.match(part)
        if m_wild:
            if idx != len(raw_parts) - 1:
                raise ValueError(f"Wildcard segment {part!r} must be final in pattern {pattern!r}")
            segs.append(_Segment("wild", 3, m_wild.group(1)))
        elif m_int:
            segs.append(_Segment("int", 1, m_int.group(1)))
        elif m_str:
            segs.append(_Segment("str", 2, m_str.group(1)))
        else:
            if "<" in part or ">" in part or "*" in part:
                raise ValueError(f"Invalid route segment syntax: {part!r}")
            segs.append(_Segment("static", 0, part))
    return tuple(segs)


def _split_path(path: str) -> list[str]:
    if path == "/":
        return []
    trimmed = path[1:].rstrip("/")
    return trimmed.split("/") if trimmed else []


def _match_segments(
    route_segs: tuple[_Segment, ...],
    path_segs: list[str],
) -> tuple[bool, dict[str, Any], tuple[int, ...]]:
    has_wild = bool(route_segs) and route_segs[-1].kind == "wild"
    if not has_wild:
        if len(route_segs) != len(path_segs):
            return False, {}, ()
    else:
        if len(path_segs) < len(route_segs):
            return False, {}, ()

    params: dict[str, Any] = {}
    ranks: list[int] = []
    for idx, seg in enumerate(route_segs):
        if seg.kind == "wild":
            params[seg.value] = "/".join(path_segs[idx:])
            ranks.append(seg.rank)
            return True, params, tuple(ranks)
        p_seg = path_segs[idx]
        if seg.kind == "static":
            if p_seg != seg.value:
                return False, {}, ()
        elif seg.kind == "int":
            if not _INT_RE.match(p_seg):
                return False, {}, ()
            params[seg.value] = int(p_seg)
        elif seg.kind == "str":
            params[seg.value] = p_seg
        ranks.append(seg.rank)
    return True, params, tuple(ranks)


class Router:
    def __init__(self) -> None:
        self._routes: list[_Route] = []

    def add_route(
        self,
        method: str,
        pattern: str,
        handler: Callable[[Request], Response],
    ) -> None:
        norm_method = str(method).strip().upper()
        if not norm_method:
            raise ValueError("Method must be non-empty")
        segs = _compile_pattern(pattern)
        self._routes.append(_Route(norm_method, pattern, segs, handler))

    def match(
        self,
        method: str,
        path: str,
    ) -> tuple[Callable[[Request], Response] | None, dict[str, Any], list[str]]:
        norm_method = str(method).strip().upper()
        path_segs = _split_path(path)

        best_rank: tuple[int, ...] | None = None
        best_handler: Callable[[Request], Response] | None = None
        best_params: dict[str, Any] = {}
        allowed_methods: set[str] = set()

        for route in self._routes:
            matched, params, rank_key = _match_segments(route.segments, path_segs)
            if not matched:
                continue
            allowed_methods.add(route.method)
            if route.method == norm_method:
                if best_rank is None or rank_key < best_rank:
                    best_rank = rank_key
                    best_handler = route.handler
                    best_params = params

        if best_handler is not None:
            return best_handler, best_params, sorted(allowed_methods)
        return None, {}, sorted(allowed_methods)
