"""Locked external verifier for h05_url_canonicalizer."""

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
    target = ws / "url_canonicalizer.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "url_canonicalizer.py not found")

    spec = importlib.util.spec_from_file_location("url_canonicalizer", target)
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
        fn = mod.canonicalize_url

        # 1. Default port stripping & non-default port preservation
        check(fn("HTTP://Example.COM:80") == "http://example.com/", "Default :80 or empty path failed")
        check(fn("https://EXAMPLE.com:443/a") == "https://example.com/a", "Default :443 failed")
        check(fn("https://EXAMPLE.com:8443/a") == "https://example.com:8443/a", "Non-default port altered")

        # 2. Dot-segment resolution (RFC 3986)
        check(fn("https://example.com/a/b/c/./../../g") == "https://example.com/a/g", "Dot segments failed")
        check(fn("https://example.com/../../x/y/..") == "https://example.com/x/", "Root clamp / trailing .. failed")

        # 3. Percent-encoding normalization (unreserved decoded, hex uppercased)
        check(
            fn("https://example.com/%7euser/a%2fb/%3a") == "https://example.com/~user/a%2Fb/%3A",
            f"Percent encoding failed: {fn('https://example.com/%7euser/a%2fb/%3a')}",
        )

        # 4. Sorted query params with duplicate keys & blank values
        qres = fn("https://example.com/s?z=1&a=2&a=1&flag=#sec1")
        check(qres == "https://example.com/s?a=1&a=2&flag=&z=1", f"Query sorting/fragment drop failed: {qres}")

        # 5. drop_fragment=False preserves fragment
        check(
            fn("https://example.com/p#top", drop_fragment=False) == "https://example.com/p#top",
            "drop_fragment=False failed",
        )

        # 6. IPv6 host with default port
        check(fn("http://[2001:DB8::1]:80/api") == "http://[2001:db8::1]/api", "IPv6 host normalization failed")

        # 7. Reject dangerous/invalid URLs
        bad_urls = [
            "javascript:alert(1)",
            "JAVASCRIPT:void(0)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/passwd",
            "ftp://example.com/a",
            "/relative/path",
            "https://example.com/a\nb",
            "https://example.com/has space",
            "https:///missing-host",
            "https://example.com:99999/badport",
        ]
        rejected = 0
        for bad in bad_urls:
            try:
                fn(bad)
            except ValueError:
                rejected += 1
        check(rejected == len(bad_urls), f"Only rejected {rejected}/{len(bad_urls)} dangerous/invalid URLs")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All url_canonicalizer assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
