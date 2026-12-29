"""Starter implementation for t01_semver_sorter (incomplete/buggy)."""

from __future__ import annotations


def parse_semver(version: str) -> dict:
    if not isinstance(version, str) or not version:
        raise ValueError("Invalid version")
    core = version.split("+", 1)[0]
    parts = core.split("-", 1)
    nums = parts[0].split(".")
    if len(nums) != 3:
        raise ValueError("Expected major.minor.patch")
    major, minor, patch = (int(x) for x in nums)
    prerelease = tuple(parts[1].split(".")) if len(parts) == 2 else ()
    build = tuple(version.split("+", 1)[1].split(".")) if "+" in version else ()
    return {
        "major": major,
        "minor": minor,
        "patch": patch,
        "prerelease": prerelease,
        "build": build,
        "raw": version,
    }


def compare_semver(a: str, b: str) -> int:
    pa = parse_semver(a)
    pb = parse_semver(b)
    ka = (pa["major"], pa["minor"], pa["patch"], pa["prerelease"])
    kb = (pb["major"], pb["minor"], pb["patch"], pb["prerelease"])
    return -1 if ka < kb else (1 if ka > kb else 0)


def sort_semvers(
    versions: list[str],
    *,
    reverse: bool = False,
    skip_invalid: bool = False,
) -> list[str]:
    from functools import cmp_to_key

    return sorted(versions, key=cmp_to_key(compare_semver), reverse=reverse)
