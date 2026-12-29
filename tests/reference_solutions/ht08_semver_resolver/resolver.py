"""Reference implementation: deterministic backtracking SemVer dependency resolver."""

from __future__ import annotations

from constraints import Constraint, Version, parse_constraint, parse_version


class ResolutionError(ValueError):
    def __init__(
        self,
        package: str,
        constraints: list[tuple[str, str]],
        message: str = "",
    ) -> None:
        self.package = package
        self.constraints = list(constraints)
        detail = ", ".join(f"{req} requires {c}" for req, c in self.constraints)
        super().__init__(message or f"Resolution conflict for '{package}': {detail}")


def resolve(
    root_deps: dict[str, str],
    registry: dict[str, dict[str, dict[str, str]]],
) -> dict[str, str]:
    parsed_reg: dict[str, list[tuple[Version, str, dict[str, tuple[str, Constraint]]]]] = {}
    for pkg, ver_map in registry.items():
        entries: list[tuple[Version, str, dict[str, tuple[str, Constraint]]]] = []
        for ver_str, deps in ver_map.items():
            v = parse_version(ver_str)
            parsed_deps = {d: (cs, parse_constraint(cs)) for d, cs in deps.items()}
            entries.append((v, ver_str, parsed_deps))
        # Highest version first for deterministic highest-compatible tie-breaking
        entries.sort(key=lambda item: item[0], reverse=True)
        parsed_reg[pkg] = entries

    init_constraints: dict[str, list[tuple[str, str, Constraint]]] = {}
    for pkg in sorted(root_deps):
        cs = root_deps[pkg]
        init_constraints[pkg] = [("root", cs, parse_constraint(cs))]

    deepest_conflict: tuple[int, str, list[tuple[str, str]]] | None = None

    def record_conflict(depth: int, pkg: str, reqs: list[tuple[str, str, Constraint]]) -> None:
        nonlocal deepest_conflict
        summary = [(r, c_str) for r, c_str, _ in reqs]
        if deepest_conflict is None or depth >= deepest_conflict[0]:
            deepest_conflict = (depth, pkg, summary)

    def backtrack(
        assigned: dict[str, tuple[Version, str]],
        constraints: dict[str, list[tuple[str, str, Constraint]]],
        depth: int,
    ) -> dict[str, str] | None:
        # Check all currently assigned packages still satisfy all constraints
        for pkg, (ver, _) in assigned.items():
            reqs = constraints.get(pkg, [])
            for _, _, c_obj in reqs:
                if not c_obj.matches(ver):
                    record_conflict(depth, pkg, reqs)
                    return None

        # Find unassigned packages in deterministic alphabetical order
        unassigned = sorted(p for p in constraints if p not in assigned)
        if not unassigned:
            return {pkg: ver_str for pkg, (_, ver_str) in sorted(assigned.items())}

        # Pick next unassigned package (fail-fast: if any unassigned has 0 candidates, detect immediately)
        for pkg in unassigned:
            reqs = constraints[pkg]
            if pkg not in parsed_reg:
                record_conflict(depth + 1, pkg, reqs)
                return None
            cands = [e for e in parsed_reg[pkg] if all(c_obj.matches(e[0]) for _, _, c_obj in reqs)]
            if not cands:
                record_conflict(depth + 1, pkg, reqs)
                return None

        target = unassigned[0]
        reqs = constraints[target]
        candidates = [e for e in parsed_reg[target] if all(c_obj.matches(e[0]) for _, _, c_obj in reqs)]

        for ver, ver_str, deps in candidates:
            new_assigned = dict(assigned)
            new_assigned[target] = (ver, ver_str)

            new_constraints = {k: list(v) for k, v in constraints.items()}
            requester = f"{target}@{ver_str}"
            for dep_pkg, (dep_cs, dep_cobj) in deps.items():
                new_constraints.setdefault(dep_pkg, []).append((requester, dep_cs, dep_cobj))

            solution = backtrack(new_assigned, new_constraints, depth + 1)
            if solution is not None:
                return solution

        return None

    result = backtrack({}, init_constraints, 0)
    if result is not None:
        return result

    if deepest_conflict is not None:
        _, pkg, req_list = deepest_conflict
        raise ResolutionError(pkg, req_list)
    first_pkg = sorted(root_deps)[0] if root_deps else ""
    raise ResolutionError(first_pkg, [("root", root_deps.get(first_pkg, ""))])
