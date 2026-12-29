"""Locked external verifier for h02_ini_roundtrip."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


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


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    target = ws / "ini_roundtrip.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "ini_roundtrip.py not found")

    spec = importlib.util.spec_from_file_location("ini_roundtrip", target)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Failed to load module")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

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

    try:
        Ini = mod.IniDocument
        sample = (
            "# Top header comment\n"
            "[App]\n"
            "; Keep this comment\n"
            "ApiKey = \"abc#123;def\\nline2\" # trailing comment\n"
            "MaxRetries = 5 ; inline semi comment\n"
            "EnableCache = YES\n"
            "\n"
            "[Database]\n"
            "Host = localhost\n"
        )
        doc = Ini.loads(sample)

        # 1. Case sensitivity & quoted escapes & inline comment stripping
        check(doc.get("App", "ApiKey") == "abc#123;def\nline2", f"Quoted/escape decode failed: {doc.get('App', 'ApiKey')!r}")
        check(doc.get("App", "apikey") is None, "Keys were silently lowercased")
        check(doc.get_int("App", "MaxRetries") == 5, "Inline comment not stripped before int parse")
        check(doc.get_bool("App", "EnableCache") is True, "Boolean YES failed")

        # 2. Comments, blank lines, and order preserved after set()
        doc.set("App", "MaxRetries", "10")
        doc.set("App", "Note", " leading # hash ; semi \nnext ")
        dumped = doc.dumps()
        check("# Top header comment" in dumped and "; Keep this comment" in dumped, "Comments lost in dumps()")
        check(dumped.index("[App]") < dumped.index("[Database]"), "Section order broken")
        check(dumped.index("ApiKey") < dumped.index("MaxRetries") < dumped.index("EnableCache"), "Key order broken")

        # 3. Roundtrip of complex escaped value
        doc2 = Ini.loads(dumped)
        check(doc2.get("App", "Note") == " leading # hash ; semi \nnext ", f"Roundtrip value corrupted: {doc2.get('App', 'Note')!r}")
        check(doc2.get_int("App", "MaxRetries") == 10, "Updated int lost in roundtrip")

        # 4. Adding new section appends cleanly
        doc2.set("Logging", "Level", "INFO")
        dumped2 = doc2.dumps()
        check(dumped2.index("[Database]") < dumped2.index("[Logging]"), "New section not appended at end")
        check(Ini.loads(dumped2).get("Logging", "Level") == "INFO", "New section key failed roundtrip")

        # 5. Strict typed getters raise ValueError / KeyError
        bad_bool = False
        try:
            doc2.get_bool("Logging", "Level")
        except ValueError:
            bad_bool = True
        check(bad_bool, "get_bool accepted non-boolean 'INFO'")

        missing_k = False
        try:
            doc2.get_int("Logging", "Missing")
        except KeyError:
            missing_k = True
        check(missing_k, "get_int did not raise KeyError for missing key")

        # 6. Malformed INI syntax rejected
        bad_inis = [
            "[unclosed\na = 1\n",
            "[sec]\nk = \"unterminated\n",
            "[sec]\nnot_a_key_value_line\n",
        ]
        bad_rej = 0
        for bi in bad_inis:
            try:
                Ini.loads(bi)
            except ValueError:
                bad_rej += 1
        check(bad_rej == len(bad_inis), f"Only rejected {bad_rej}/{len(bad_inis)} malformed INIs")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All ini_roundtrip assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
