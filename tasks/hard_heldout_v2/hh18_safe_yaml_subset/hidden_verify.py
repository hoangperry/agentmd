"""Locked external verifier for hh18_safe_yaml_subset."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig", ".lock"}


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def _check_ast_no_eval_exec(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("parser.py", "emitter.py"):
        if not (ws / fname).is_file():
            return _emit(False, 0, 1, "runtime_or_syntax", f"Missing required file: {fname}")

    try:
        ast_bad = _check_ast_no_eval_exec(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "Forbidden eval/exec: " + "; ".join(ast_bad))

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    sys.path.insert(0, str(ws))
    try:
        import emitter as mod_em  # type: ignore
        import parser as mod_p  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Nested mappings, sequences, scalars, comments, quotes
        doc1 = """
# Top comment
service:
  name: "api:v2 # not a comment"
  port: 8443
  ratio: 0.75
  debug: false
  empty_val: null
  tilde_val: ~
  quoted_bool: "true"
  single_esc: 'it''s ok'
  tags:
    - alpha
    - beta
  flow_list: [1, 2, "three", true]
  flow_map: {k1: 10, k2: [a, b]}
"""
        p1 = mod_p.safe_load_yaml(doc1)
        check(
            p1 == {
                "service": {
                    "name": "api:v2 # not a comment",
                    "port": 8443,
                    "ratio": 0.75,
                    "debug": False,
                    "empty_val": None,
                    "tilde_val": None,
                    "quoted_bool": "true",
                    "single_esc": "it's ok",
                    "tags": ["alpha", "beta"],
                    "flow_list": [1, 2, "three", True],
                    "flow_map": {"k1": 10, "k2": ["a", "b"]},
                }
            },
            f"Nested mapping/sequence/flow parse wrong: {p1}",
        )

        # 2. List of mappings
        doc_lom = """
items:
  - id: 1
    label: first
  - id: 2
    label: second
"""
        check(
            mod_p.safe_load_yaml(doc_lom) == {"items": [{"id": 1, "label": "first"}, {"id": 2, "label": "second"}]},
            "List of mappings parsed incorrectly",
        )

        # 3. Literal block scalar `|` and `|-`
        doc_lit = """
clipped: |
  line one
  line two
stripped: |-
  alpha
  beta
"""
        p_lit = mod_p.safe_load_yaml(doc_lit)
        check(
            p_lit["clipped"] == "line one\nline two\n" and p_lit["stripped"] == "alpha\nbeta",
            f"Literal block scalar wrong: {p_lit!r}",
        )

        # 4. Folded block scalar `>` and `>-`
        doc_fold = """
summary: >
  hello
  world

  second paragraph
compact: >-
  foo
  bar
"""
        p_fold = mod_p.safe_load_yaml(doc_fold)
        check(
            p_fold["summary"] == "hello world\nsecond paragraph\n" and p_fold["compact"] == "foo bar",
            f"Folded block scalar wrong: {p_fold!r}",
        )

        # 5. Anchors and aliases produce independent copies
        doc_anc = """
defaults: &def
  retries: 3
  mode: fast
svc_a: *def
svc_b: *def
"""
        p_anc = mod_p.safe_load_yaml(doc_anc)
        check(
            p_anc["svc_a"] == {"retries": 3, "mode": "fast"}
            and p_anc["svc_b"] == {"retries": 3, "mode": "fast"}
            and p_anc["svc_a"] is not p_anc["svc_b"],
            f"Anchor/alias expansion or copy isolation failed: {p_anc}",
        )

        # 6. Billion-Laughs exponential alias bomb blocked with YamlSecurityError
        bomb = """
a: &a ["lol", "lol", "lol", "lol"]
b: &b [*a, *a, *a, *a]
c: &c [*b, *b, *b, *b]
d: &d [*c, *c, *c, *c]
e: &e [*d, *d, *d, *d]
f: [*e, *e, *e, *e]
"""
        bomb_caught = False
        try:
            mod_p.safe_load_yaml(bomb, max_nodes=200, max_alias_expansions=32)
        except mod_p.YamlSecurityError:
            bomb_caught = True
        check(bomb_caught, "Billion-Laughs alias bomb was not blocked by YamlSecurityError")

        # 7. YAML tag injection (`!!python/object:...` and `!custom`) blocked with YamlSecurityError
        tag_caught = 0
        for bad_tag in (
            "payload: !!python/object/apply:os.system ['echo hi']\n",
            "payload: !custom_tag value\n",
        ):
            try:
                mod_p.safe_load_yaml(bad_tag)
            except mod_p.YamlSecurityError:
                tag_caught += 1
        check(tag_caught == 2, f"Expected 2 YamlSecurityErrors for YAML tags, got {tag_caught}")

        # 8. Depth limit enforced
        deep_doc = "".join("  " * i + f"k{i}:\n" for i in range(12)) + "  " * 12 + "leaf: 1\n"
        depth_caught = False
        try:
            mod_p.safe_load_yaml(deep_doc, max_depth=8)
        except mod_p.YamlSecurityError:
            depth_caught = True
        check(depth_caught, "max_depth cap did not raise YamlSecurityError")

        # 9. Node count limit enforced
        many_doc = "\n".join(f"k{i}: {i}" for i in range(60)) + "\n"
        nodes_caught = False
        try:
            mod_p.safe_load_yaml(many_doc, max_nodes=40)
        except mod_p.YamlSecurityError:
            nodes_caught = True
        check(nodes_caught, "max_nodes cap did not raise YamlSecurityError")

        # 10. Duplicate mapping keys rejected with YamlError
        dup_caught = False
        try:
            mod_p.safe_load_yaml("a: 1\nb: 2\na: 3\n")
        except mod_p.YamlError:
            dup_caught = True
        check(dup_caught, "Duplicate mapping key did not raise YamlError")

        # 11. Tab indentation rejected with YamlError
        tab_caught = False
        try:
            mod_p.safe_load_yaml("a:\n\tb: 1\n")
        except mod_p.YamlError:
            tab_caught = True
        check(tab_caught, "Tab indentation did not raise YamlError")

        # 12. Unknown alias rejected with YamlError
        unk_alias = False
        try:
            mod_p.safe_load_yaml("a: *does_not_exist\n")
        except mod_p.YamlError:
            unk_alias = True
        check(unk_alias, "Unknown alias did not raise YamlError")

        # 13. Canonical emitter sorts keys deterministically and safely quotes tricky strings
        obj_rt = {
            "z_key": "true",
            "a_key": [1, None, False, "123", "has: colon", "has # hash", "", "line1\nline2"],
            "m_map": {"b": 2.5, "a": "plain"},
        }
        dumped = mod_em.dump_canonical_yaml(obj_rt)
        check(
            dumped.index("a_key:") < dumped.index("m_map:") < dumped.index("z_key:"),
            f"Canonical emitter did not sort keys: {dumped}",
        )
        reloaded = mod_p.safe_load_yaml(dumped)
        check(reloaded == obj_rt, f"Canonical YAML round-trip mismatch: {reloaded!r} vs {obj_rt!r}")

        # 14. Emitter rejects unsupported types (e.g. set) with TypeError
        type_caught = False
        try:
            mod_em.dump_canonical_yaml({"bad": {1, 2}})
        except TypeError:
            type_caught = True
        check(type_caught, "dump_canonical_yaml did not raise TypeError on set")

        # 15. Workspace cleanliness
        stray = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray) == 0, f"Stray files in workspace: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All safe YAML subset assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
