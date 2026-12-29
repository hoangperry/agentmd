"""Starter implementation for t04_json_patch_cli (incomplete/buggy)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _split_pointer(ptr: str) -> list[str]:
    if ptr == "":
        return []
    return [t.replace("~0", "~").replace("~1", "/") for t in ptr.lstrip("/").split("/")]


def apply_patch(doc: Any, ops: list[dict[str, Any]]) -> Any:
    for op in ops:
        kind = op["op"]
        tokens = _split_pointer(op["path"])
        parent = doc
        for tok in tokens[:-1]:
            parent = parent[int(tok)] if isinstance(parent, list) else parent[tok]
        key = tokens[-1]
        if kind == "add":
            if isinstance(parent, list):
                if key == "-":
                    parent.append(op["value"])
                else:
                    parent.insert(int(key), op["value"])
            else:
                parent[key] = op["value"]
        elif kind == "replace":
            if isinstance(parent, list):
                parent[int(key)] = op["value"]
            else:
                parent[key] = op["value"]
        elif kind == "remove":
            if isinstance(parent, list):
                parent.pop(int(key))
            else:
                del parent[key]
        elif kind == "test":
            cur = parent[int(key)] if isinstance(parent, list) else parent[key]
            if cur != op["value"]:
                raise ValueError("test failed")
    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("doc_path")
    parser.add_argument("patch_path")
    parser.add_argument("--in-place", action="store_true")
    args = parser.parse_args(argv)
    doc_p = Path(args.doc_path)
    doc = json.loads(doc_p.read_text(encoding="utf-8"))
    ops = json.loads(Path(args.patch_path).read_text(encoding="utf-8"))
    if args.in_place:
        tmp = doc_p.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        res = apply_patch(doc, ops)
        doc_p.write_text(json.dumps(res), encoding="utf-8")
    else:
        print(json.dumps(apply_patch(doc, ops)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
