"""CLI entrypoint for layered profile/config vault."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from schema import ValidationError, coerce_typed_value, redact_mapping, sensitive_field_names
from vault import VaultStore


def _parse_overrides(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"Invalid override (expected K=V): {item}")
        k, v = item.split("=", 1)
        out[k] = v
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vault-cli")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve")
    p_res.add_argument("--vault", required=True)
    p_res.add_argument("--env", required=True)
    p_res.add_argument("--show-sensitive", action="store_true")
    p_res.add_argument("--override", action="append", default=[])

    p_set = sub.add_parser("set")
    p_set.add_argument("--vault", required=True)
    p_set.add_argument("--env", required=True)
    p_set.add_argument("--key", required=True)
    p_set.add_argument("--value", required=True)
    p_set.add_argument("--type", choices=("str", "int", "bool"), default="str", dest="val_type")

    p_lk = sub.add_parser("lock")
    p_lk.add_argument("--vault", required=True)
    p_lk.add_argument("--env", required=True)
    p_lk.add_argument("--out", required=True)
    p_lk.add_argument("--override", action="append", default=[])

    p_vl = sub.add_parser("verify-lock")
    p_vl.add_argument("--vault", required=True)
    p_vl.add_argument("--env", required=True)
    p_vl.add_argument("--lock", required=True)
    p_vl.add_argument("--override", action="append", default=[])

    p_df = sub.add_parser("diff")
    p_df.add_argument("--vault", required=True)
    p_df.add_argument("--from", required=True, dest="env_from")
    p_df.add_argument("--to", required=True, dest="env_to")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    vdir = Path(args.vault)
    if not vdir.is_dir():
        print(json.dumps({"error": f"Vault directory not found: {vdir}"}), file=sys.stderr)
        return 2

    store = VaultStore(vdir)
    try:
        if args.cmd == "resolve":
            ovr = _parse_overrides(args.override)
            resolved = store.resolve(args.env, overrides=ovr, strict=True)
            if not args.show_sensitive:
                sens = sensitive_field_names(store.load_schema())
                resolved = redact_mapping(resolved, sens)
            print(json.dumps(resolved))
            return 0
        if args.cmd == "set":
            val = coerce_typed_value(args.value, args.val_type)
            store.set_entry(args.env, args.key, val)
            print(json.dumps({"updated": True, "env": args.env, "key": args.key}))
            return 0
        if args.cmd == "lock":
            ovr = _parse_overrides(args.override)
            res = store.export_lockfile(args.env, Path(args.out), overrides=ovr)
            print(json.dumps(res))
            return 0
        if args.cmd == "verify-lock":
            ovr = _parse_overrides(args.override)
            res = store.verify_lockfile(args.env, Path(args.lock), overrides=ovr)
            print(json.dumps(res))
            return 0 if res["ok"] else 1
        if args.cmd == "diff":
            res = store.diff_profiles(args.env_from, args.env_to)
            print(json.dumps(res))
            return 0
    except (ValidationError, KeyError, ValueError, FileNotFoundError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
