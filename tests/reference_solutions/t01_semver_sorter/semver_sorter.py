"""Reference solution for t01_semver_sorter."""

from __future__ import annotations

import re
from functools import cmp_to_key

_CORE_NUM_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_IDENT_RE = re.compile(r"^[0-9A-Za-z-]+$")
_DIGITS_RE = re.compile(r"^[0-9]+$")


def parse_semver(version: str) -> dict:
    if not isinstance(version, str) or not version:
        raise ValueError("SemVer must be a non-empty string")
    if version != version.strip() or any(ch.isspace() for ch in version):
        raise ValueError(f"Whitespace not allowed in SemVer: {version!r}")

    build: tuple[str, ...] = ()
    rest = version
    if "+" in rest:
        rest, build_str = rest.split("+", 1)
        if not build_str:
            raise ValueError(f"Empty build metadata: {version!r}")
        build_parts = build_str.split(".")
        for part in build_parts:
            if not part or not _IDENT_RE.match(part):
                raise ValueError(f"Invalid build identifier {part!r} in {version!r}")
        build = tuple(build_parts)

    prerelease: tuple[int | str, ...] = ()
    if "-" in rest:
        core_str, pre_str = rest.split("-", 1)
        if not pre_str:
            raise ValueError(f"Empty prerelease: {version!r}")
        pre_items: list[int | str] = []
        for part in pre_str.split("."):
            if not part or not _IDENT_RE.match(part):
                raise ValueError(f"Invalid prerelease identifier {part!r} in {version!r}")
            if _DIGITS_RE.match(part):
                if len(part) > 1 and part.startswith("0"):
                    raise ValueError(f"Leading zero in numeric prerelease {part!r} in {version!r}")
                pre_items.append(int(part))
            else:
                pre_items.append(part)
        prerelease = tuple(pre_items)
    else:
        core_str = rest

    core_parts = core_str.split(".")
    if len(core_parts) != 3:
        raise ValueError(f"Expected MAJOR.MINOR.PATCH in {version!r}")
    for part in core_parts:
        if not _CORE_NUM_RE.match(part):
            raise ValueError(f"Invalid core numeric component {part!r} in {version!r}")

    major, minor, patch = int(core_parts[0]), int(core_parts[1]), int(core_parts[2])
    return {
        "major": major,
        "minor": minor,
        "patch": patch,
        "prerelease": prerelease,
        "build": build,
        "raw": version,
    }


def _compare_prerelease(pa: tuple[int | str, ...], pb: tuple[int | str, ...]) -> int:
    if not pa and not pb:
        return 0
    if not pa:
        return 1
    if not pb:
        return -1

    for a_id, b_id in zip(pa, pb):
        a_is_int = isinstance(a_id, int)
        b_is_int = isinstance(b_id, int)
        if a_is_int and b_is_int:
            if a_id != b_id:
                return -1 if a_id < b_id else 1
        elif a_is_int and not b_is_int:
            return -1
        elif not a_is_int and b_is_int:
            return 1
        else:
            if a_id != b_id:
                return -1 if str(a_id) < str(b_id) else 1

    if len(pa) != len(pb):
        return -1 if len(pa) < len(pb) else 1
    return 0


def compare_semver(a: str, b: str) -> int:
    pa = parse_semver(a)
    pb = parse_semver(b)
    core_a = (pa["major"], pa["minor"], pa["patch"])
    core_b = (pb["major"], pb["minor"], pb["patch"])
    if core_a != core_b:
        return -1 if core_a < core_b else 1
    return _compare_prerelease(pa["prerelease"], pb["prerelease"])


def sort_semvers(
    versions: list[str],
    *,
    reverse: bool = False,
    skip_invalid: bool = False,
) -> list[str]:
    valid: list[str] = []
    for item in versions:
        try:
            parse_semver(item)
            valid.append(item)
        except ValueError:
            if not skip_invalid:
                raise
    return sorted(valid, key=cmp_to_key(compare_semver), reverse=reverse)
