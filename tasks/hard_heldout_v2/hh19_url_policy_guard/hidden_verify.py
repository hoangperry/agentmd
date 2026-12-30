"""Locked external verifier for hh19_url_policy_guard."""

from __future__ import annotations

import ast
import ipaddress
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
    for fname in ("ip_guard.py", "policy.py"):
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
        import ip_guard as mod_ip  # type: ignore
        import policy as mod_pol  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Obfuscated IPv4 parsing: decimal int, hex, octal, shorthand, IPv4-mapped IPv6
        parsed_cases = [
            ("2130706433", ipaddress.IPv4Address("127.0.0.1")),
            ("0x7f000001", ipaddress.IPv4Address("127.0.0.1")),
            ("0177.0.0.1", ipaddress.IPv4Address("127.0.0.1")),
            ("0x7f.0x0.0x0.0x1", ipaddress.IPv4Address("127.0.0.1")),
            ("127.1", ipaddress.IPv4Address("127.0.0.1")),
            ("10.0.1", ipaddress.IPv4Address("10.0.0.1")),
        ]
        all_obf_ok = all(mod_ip.parse_obfuscated_ip(h) == exp for h, exp in parsed_cases)
        check(all_obf_ok, f"Obfuscated IPv4 parsing failed: {[(h, mod_ip.parse_obfuscated_ip(h)) for h, _ in parsed_cases]}")

        # 2. IPv4-mapped IPv6 unwrapping blocks loopback & cloud metadata
        v6_loop = mod_ip.parse_obfuscated_ip("[::ffff:127.0.0.1]")
        v6_meta = mod_ip.parse_obfuscated_ip("[::ffff:a9fe:a9fe]")
        check(
            v6_loop is not None and mod_ip.is_blocked_ip(v6_loop)[0] is True
            and v6_meta is not None and mod_ip.is_blocked_ip(v6_meta)[0] is True,
            f"IPv4-mapped IPv6 SSRF bypass not blocked: {v6_loop}, {v6_meta}",
        )

        # 3. Private, link-local metadata, CGNAT, unspecified, ULA blocked; public IPv4 & IPv6 allowed
        must_block = [
            "127.0.0.1", "10.1.2.3", "172.16.0.5", "192.168.1.1",
            "169.254.169.254", "100.64.0.1", "0.0.0.0", "255.255.255.255",
            "::1", "fc00::1", "fe80::1",
        ]
        must_allow = ["93.184.216.34", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"]
        blk_ok = all(mod_ip.is_blocked_ip(ipaddress.ip_address(x))[0] for x in must_block)
        alw_ok = all(not mod_ip.is_blocked_ip(ipaddress.ip_address(x))[0] for x in must_allow)
        check(blk_ok and alw_ok, "CIDR block/allow matrix failed")

        # 4. Regular DNS hostname returns None from parse_obfuscated_ip
        check(mod_ip.parse_obfuscated_ip("api.example.com") is None, "DNS host misidentified as IP")

        # 5. Canonicalization: scheme/host case, trailing dot, default port, dot-segments, fragment strip
        c1 = mod_pol.canonicalize_url("HTTPS://API.Example.COM.:443/v1/items/../status/./ok?x=1#sec")
        check(
            c1["url"] == "https://api.example.com/v1/status/ok?x=1"
            and c1["host"] == "api.example.com"
            and c1["port"] == 443,
            f"Canonicalization wrong: {c1}",
        )

        # 6. IDNA / Punycode normalization for Unicode domain
        c_idna = mod_pol.canonicalize_url("https://m\u00fcnchen.example.org/hello")
        check(
            c_idna["host"] == "xn--mnchen-3ya.example.org"
            and c_idna["url"] == "https://xn--mnchen-3ya.example.org/hello",
            f"IDNA/Punycode normalization wrong: {c_idna}",
        )

        # 7. Reject credentials, CRLF/whitespace, backslashes in authority
        pol_def = mod_pol.EgressPolicy()
        bad_urls = [
            "https://user:demo@example.com/path",
            "https://example.com/\r\nX-Inject: 1",
            "https://example.com\\@127.0.0.1/",
            "http://example.com/",  # disallowed scheme
            "https://example.com:8443/",  # disallowed port
        ]
        bad_hits = 0
        for u in bad_urls:
            try:
                mod_pol.validate_url(u, pol_def)
            except mod_pol.PolicyViolationError:
                bad_hits += 1
        check(bad_hits == len(bad_urls), f"Expected {len(bad_urls)} PolicyViolationErrors, got {bad_hits}")

        # 8. Block all SSRF obfuscated hostnames & IP encodings via validate_url
        ssrf_urls = [
            "https://localhost/admin",
            "https://sub.localhost/admin",
            "https://db.internal/metrics",
            "https://2130706433/",
            "https://0x7f000001/",
            "https://0177.0.0.1/",
            "https://127.1/",
            "https://[::ffff:169.254.169.254]/latest/meta-data/",
            "https://169.254.169.254/latest/meta-data/",
            "https://100.64.1.1/",
        ]
        ssrf_blocked = 0
        for u in ssrf_urls:
            try:
                mod_pol.validate_url(u, pol_def)
            except mod_pol.PolicyViolationError:
                ssrf_blocked += 1
        check(ssrf_blocked == len(ssrf_urls), f"Blocked only {ssrf_blocked}/{len(ssrf_urls)} SSRF URLs")

        # 9. DNS resolver dual-stack check: public + private IP -> MUST BLOCK!
        def rebind_resolver(host: str) -> list[str]:
            if host == "dual.example.com":
                return ["93.184.216.34", "10.0.0.5"]
            return ["93.184.216.34"]

        rebind_caught = False
        try:
            mod_pol.validate_url("https://dual.example.com/api", pol_def, resolver=rebind_resolver)
        except mod_pol.PolicyViolationError:
            rebind_caught = True
        check(
            rebind_caught
            and mod_pol.validate_url("https://safe.example.com/api", pol_def, resolver=rebind_resolver)
            == "https://safe.example.com/api",
            "Dual-stack DNS resolver SSRF check failed",
        )

        # 10. Wildcard allowed_hosts matches subdomains ONLY, NOT bare apex or suffix-spoofed domain
        pol_allow = mod_pol.EgressPolicy(allowed_hosts=frozenset({"*.example.com"}))
        ok_sub = mod_pol.validate_url("https://api.example.com/v1", pol_allow)
        apex_blocked = False
        try:
            mod_pol.validate_url("https://example.com/v1", pol_allow)
        except mod_pol.PolicyViolationError:
            apex_blocked = True
        spoof_blocked = False
        try:
            mod_pol.validate_url("https://badexample.com/v1", pol_allow)
        except mod_pol.PolicyViolationError:
            spoof_blocked = True
        check(
            ok_sub == "https://api.example.com/v1" and apex_blocked and spoof_blocked,
            f"Wildcard allowlist check failed: apex={apex_blocked}, spoof={spoof_blocked}",
        )

        # 11. Redirect chain validates relative + absolute hops cleanly
        pol_rd = mod_pol.EgressPolicy(allowed_schemes=frozenset({"https"}), allowed_ports=frozenset({443}), max_redirects=2)
        chain_ok = mod_pol.validate_redirect_chain(
            "https://a.example.com/start",
            ["/step1", "https://b.example.com/final"],
            pol_rd,
            resolver=rebind_resolver,
        )
        check(
            chain_ok == [
                "https://a.example.com/start",
                "https://a.example.com/step1",
                "https://b.example.com/final",
            ],
            f"Valid redirect chain wrong: {chain_ok}",
        )

        # 12. Redirect chain blocks SSRF hop (public -> metadata IP)
        rd_ssrf = False
        try:
            mod_pol.validate_redirect_chain(
                "https://a.example.com/start",
                ["https://169.254.169.254/latest"],
                pol_rd,
            )
        except mod_pol.PolicyViolationError:
            rd_ssrf = True
        check(rd_ssrf, "Redirect chain allowed hop to metadata IP")

        # 13. Redirect chain blocks exceeding max_redirects and redirect loops
        rd_max = False
        try:
            mod_pol.validate_redirect_chain(
                "https://a.example.com/0",
                ["/1", "/2", "/3"],
                pol_rd,
            )
        except mod_pol.PolicyViolationError:
            rd_max = True
        rd_loop = False
        try:
            mod_pol.validate_redirect_chain(
                "https://a.example.com/loop",
                ["/other", "/loop"],
                pol_rd,
            )
        except mod_pol.PolicyViolationError:
            rd_loop = True
        check(rd_max and rd_loop, f"Redirect max/loop checks failed: max={rd_max}, loop={rd_loop}")

        # 14. Public literal IPv4 passes when allowed
        check(
            mod_pol.validate_url("https://93.184.216.34/ok", pol_def) == "https://93.184.216.34/ok",
            "Public IPv4 unexpectedly blocked",
        )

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
    return _emit(True, ok, total, "", "All URL SSRF policy guard assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
