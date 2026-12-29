"""Reference solution for t04_json_patch_cli."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

_ARRAY_INDEX_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")


def _parse_pointer(ptr: Any) -> list[str]:
    if not isinstance(ptr, str):
        raise ValueError("JSON Pointer must be a string")
    if ptr == "":
        return []
    if not ptr.startswith("/"):
        raise ValueError(f"Non-empty JSON Pointer must start with '/': {ptr!r}")
    return [tok.replace("~1", "/").replace("~0", "~") for tok in ptr[1:].split("/")]


def _parse_array_index(token: str, length: int, *, allow_end: bool = False) -> int:
    if token == "-" and allow_end:
        return length
    if not _ARRAY_INDEX_RE.match(token):
        raise ValueError(f"Invalid array index token: {token!r}")
    idx = int(token)
    upper = length if allow_end else length - 1
    if idx < 0 or idx > upper:
        raise ValueError(f"Array index {idx} out of bounds for length {length}")
    return idx


def _json_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    return a == b


def _resolve_parent(doc: Any, tokens: list[str]) -> tuple[Any, str]:
    cur = doc
    for tok in tokens[:-1]:
        if isinstance(cur, list):
            idx = _parse_array_index(tok, len(cur), allow_end=False)
            cur = cur[idx]
        elif isinstance(cur, dict):
            if tok not in cur:
                raise ValueError(f"Missing intermediate key: {tok!r}")
            cur = cur[tok]
        else:
            raise ValueError(f"Cannot traverse into non-container at {tok!r}")
    return cur, tokens[-1]


def _get_value(doc: Any, tokens: list[str]) -> Any:
    if not tokens:
        return doc
    parent, key = _resolve_parent(doc, tokens)
    if isinstance(parent, list):
        idx = _parse_array_index(key, len(parent), allow_end=False)
        return parent[idx]
    if isinstance(parent, dict):
        if key not in parent:
            raise ValueError(f"Missing target key: {key!r}")
        return parent[key]
    raise ValueError("Cannot index non-container")


def _op_add(doc: Any, tokens: list[str], value: Any) -> Any:
    val = copy.deepcopy(value)
    if not tokens:
        return val
    parent, key = _resolve_parent(doc, tokens)
    if isinstance(parent, list):
        idx = _parse_array_index(key, len(parent), allow_end=True)
        parent.insert(idx, val)
    elif isinstance(parent, dict):
        parent[key] = val
    else:
        raise ValueError("Cannot add to non-container")
    return doc


def _op_remove(doc: Any, tokens: list[str]) -> tuple[Any, Any]:
    if not tokens:
        raise ValueError("Cannot remove root document")
    parent, key = _resolve_parent(doc, tokens)
    if isinstance(parent, list):
        idx = _parse_array_index(key, len(parent), allow_end=False)
        removed = parent.pop(idx)
        return doc, removed
    if isinstance(parent, dict):
        if key not in parent:
            raise ValueError(f"Cannot remove missing key: {key!r}")
        removed = parent.pop(key)
        return doc, removed
    raise ValueError("Cannot remove from non-container")


def _op_replace(doc: Any, tokens: list[str], value: Any) -> Any:
    val = copy.deepcopy(value)
    if not tokens:
        return val
    parent, key = _resolve_parent(doc, tokens)
    if isinstance(parent, list):
        idx = _parse_array_index(key, len(parent), allow_end=False)
        parent[idx] = val
    elif isinstance(parent, dict):
        if key not in parent:
            raise ValueError(f"Cannot replace missing key: {key!r}")
        parent[key] = val
    else:
        raise ValueError("Cannot replace in non-container")
    return doc


def apply_patch(doc: Any, ops: list[dict[str, Any]]) -> Any:
    if not isinstance(ops, list):
        raise ValueError("Patch must be a list of operations")
    work = copy.deepcopy(doc)
    for op in ops:
        if not isinstance(op, dict) or "op" not in op or "path" not in op:
            raise ValueError("Each operation must be an object with 'op' and 'path'")
        kind = op["op"]
        tokens = _parse_pointer(op["path"])

        if kind == "add":
            if "value" not in op:
                raise ValueError("'add' requires 'value'")
            work = _op_add(work, tokens, op["value"])
        elif kind == "remove":
            work, _ = _op_remove(work, tokens)
        elif kind == "replace":
            if "value" not in op:
                raise ValueError("'replace' requires 'value'")
            work = _op_replace(work, tokens, op["value"])
        elif kind == "move":
            if "from" not in op:
                raise ValueError("'move' requires 'from'")
            from_tokens = _parse_pointer(op["from"])
            if len(tokens) > len(from_tokens) and tokens[: len(from_tokens)] == from_tokens:
                raise ValueError("Cannot move a location into a proper child of itself")
            if from_tokens == tokens:
                _get_value(work, from_tokens)
                continue
            work, moved_val = _op_remove(work, from_tokens)
            work = _op_add(work, tokens, moved_val)
        elif kind == "test":
            if "value" not in op:
                raise ValueError("'test' requires 'value'")
            actual = _get_value(work, tokens)
            if not _json_equal(actual, op["value"]):
                raise ValueError(f"test failed at {op['path']!r}")
        else:
            raise ValueError(f"Unsupported op: {kind!r}")
    return work


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".jpatch_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="json_patch_cli.py")
    parser.add_argument("doc_path")
    parser.add_argument("patch_path")
    parser.add_argument("--in-place", action="store_true")
    args = parser.parse_args(argv)

    try:
        doc_path = Path(args.doc_path)
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
        ops = json.loads(Path(args.patch_path).read_text(encoding="utf-8"))
        patched = apply_patch(doc, ops)
        serialized = json.dumps(patched, indent=2, sort_keys=True) + "\n"
        if args.in_place:
            _atomic_write(doc_path, serialized)
        else:
            print(serialized, end="")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
