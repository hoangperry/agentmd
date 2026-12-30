"""Locked external verifier for hh20_tar_extract_guard."""

from __future__ import annotations

import ast
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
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


def _find_stray(root: Path) -> list[str]:
    if not root.exists():
        return []
    return [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~") or p.name.startswith(".tmp_"))
    ]


def _make_tar(path: Path, entries: list[tuple[tarfile.TarInfo, bytes | None]], mode: str = "w") -> None:
    with tarfile.open(path, mode, format=tarfile.PAX_FORMAT) as tf:
        for info, payload in entries:
            if payload is not None:
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            else:
                tf.addfile(info)


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("sanitizer.py", "extractor.py"):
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
        import extractor as mod_ex  # type: ignore
        import sanitizer as mod_san  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "safe_root"

            # 1. sanitize_member_path rejects traversal, absolute, drive, backslash, NUL, empty
            bad_names = [
                "../evil.txt",
                "a/../../evil.txt",
                "/etc/passwd",
                "C:/windows/win.ini",
                "a\\..\\evil.txt",
                "good\x00evil.txt",
                "",
                ".",
            ]
            bad_caught = 0
            for bn in bad_names:
                try:
                    mod_san.sanitize_member_path(bn, dest)
                except mod_san.ArchiveSecurityError:
                    bad_caught += 1
            check(bad_caught == len(bad_names), f"sanitize_member_path caught only {bad_caught}/{len(bad_names)} attacks")

            # 2. sanitize_member_path normalizes benign leading './' cleanly
            good_p = mod_san.sanitize_member_path("./sub/file.txt", dest)
            check(good_p == (dest.resolve() / "sub" / "file.txt"), f"Benign ./ path wrong: {good_p}")

            # 3. sanitize_mode strips setuid, setgid, sticky, world-writable bits
            m_file = mod_san.sanitize_mode(0o6777, is_dir=False)
            m_dir = mod_san.sanitize_mode(0o7777, is_dir=True)
            m_ro = mod_san.sanitize_mode(0o000, is_dir=False)
            check(
                (m_file & 0o7002) == 0
                and (m_file & 0o600) == 0o600
                and (m_dir & 0o7002) == 0
                and (m_dir & 0o700) == 0o700
                and (m_ro & 0o600) == 0o600,
                f"sanitize_mode failed: file={oct(m_file)}, dir={oct(m_dir)}, ro={oct(m_ro)}",
            )

            # 4. Clean PAX gzipped archive extracts files + dirs + strips setuid/world-writable on disk
            clean_tar = root / "clean.tar.gz"
            d_info = tarfile.TarInfo("./sub/")
            d_info.type = tarfile.DIRTYPE
            d_info.mode = 0o7777
            f1 = tarfile.TarInfo("./sub/a.txt")
            f1.mode = 0o4777  # setuid + world-writable -> MUST be stripped!
            f2 = tarfile.TarInfo("b.bin")
            f2.mode = 0o0644
            _make_tar(clean_tar, [(d_info, None), (f1, b"alpha"), (f2, b"\x00\x01\x02")], mode="w:gz")

            out_clean = root / "out_clean"
            res_clean = mod_ex.safe_extract_tar(clean_tar, out_clean)
            f1_mode = stat.S_IMODE(os.stat(out_clean / "sub" / "a.txt").st_mode)
            check(
                res_clean["file_count"] == 2
                and res_clean["total_bytes"] == 8
                and (out_clean / "sub" / "a.txt").read_bytes() == b"alpha"
                and (out_clean / "b.bin").read_bytes() == b"\x00\x01\x02"
                and (f1_mode & (stat.S_ISUID | stat.S_ISGID | 0o002)) == 0,
                f"Clean PAX tar.gz extraction/mode sanitization failed: res={res_clean}, mode={oct(f1_mode)}",
            )

            # 5. Block `..` path traversal member AND atomic rollback leaves existing dest untouched!
            trav_tar = root / "trav.tar"
            f_ok = tarfile.TarInfo("good.txt")
            f_bad = tarfile.TarInfo("sub/../../escape.txt")
            _make_tar(trav_tar, [(f_ok, b"partial"), (f_bad, b"pwned")])
            existing = root / "existing_dest"
            existing.mkdir()
            (existing / "precious.txt").write_text("KEEP", encoding="utf-8")
            trav_caught = False
            try:
                mod_ex.safe_extract_tar(trav_tar, existing)
            except mod_san.ArchiveSecurityError:
                trav_caught = True
            check(
                trav_caught
                and (existing / "precious.txt").read_text(encoding="utf-8") == "KEEP"
                and not (existing / "good.txt").exists()
                and not (root / "escape.txt").exists(),
                "Traversal archive was not blocked atomically with rollback",
            )

            # 6. Block absolute path member
            abs_tar = root / "abs.tar"
            f_abs = tarfile.TarInfo("/tmp/evil_abs.txt")
            _make_tar(abs_tar, [(f_abs, b"bad")])
            abs_caught = False
            try:
                mod_ex.safe_extract_tar(abs_tar, root / "out_abs")
            except mod_san.ArchiveSecurityError:
                abs_caught = True
            check(abs_caught and not (root / "out_abs").exists(), "Absolute path member not blocked cleanly")

            # 7. Block symlink when allow_internal_symlinks=False
            sym_tar = root / "sym.tar"
            s_ok = tarfile.TarInfo("link.txt")
            s_ok.type = tarfile.SYMTYPE
            s_ok.linkname = "target.txt"
            _make_tar(sym_tar, [(tarfile.TarInfo("target.txt"), b"hi"), (s_ok, None)])
            sym_blocked = False
            try:
                mod_ex.safe_extract_tar(sym_tar, root / "out_sym_no", allow_internal_symlinks=False)
            except mod_san.ArchiveSecurityError:
                sym_blocked = True
            check(sym_blocked, "Symlink not blocked when allow_internal_symlinks=False")

            # 8. Block escaping symlink even when allow_internal_symlinks=True
            sym_esc_tar = root / "sym_esc.tar"
            s_esc = tarfile.TarInfo("sub/escape_link")
            s_esc.type = tarfile.SYMTYPE
            s_esc.linkname = "../../outside.txt"
            _make_tar(sym_esc_tar, [(s_esc, None)])
            sym_esc_blocked = False
            try:
                mod_ex.safe_extract_tar(sym_esc_tar, root / "out_sym_esc", allow_internal_symlinks=True)
            except mod_san.ArchiveSecurityError:
                sym_esc_blocked = True
            check(sym_esc_blocked, "Escaping symlink not blocked when allow_internal_symlinks=True")

            # 9. Block symlink-directory shadowing attack (symlink dir -> /tmp, then dir/payload.txt)
            sym_dir_tar = root / "sym_dir.tar"
            s_dir = tarfile.TarInfo("dir")
            s_dir.type = tarfile.SYMTYPE
            s_dir.linkname = "safe_sub"
            f_thru = tarfile.TarInfo("dir/payload.txt")
            _make_tar(sym_dir_tar, [(s_dir, None), (f_thru, b"shadow")])
            sym_dir_blocked = False
            try:
                mod_ex.safe_extract_tar(sym_dir_tar, root / "out_sym_dir", allow_internal_symlinks=True)
            except mod_san.ArchiveSecurityError:
                sym_dir_blocked = True
            check(sym_dir_blocked, "Symlink-directory shadowing attack not blocked")

            # 10. Block hardlink escaping root or targeting missing file; allow safe internal hardlink
            hl_bad_tar = root / "hl_bad.tar"
            hl_bad = tarfile.TarInfo("evil_hl")
            hl_bad.type = tarfile.LNKTYPE
            hl_bad.linkname = "../secret.txt"
            _make_tar(hl_bad_tar, [(hl_bad, None)])
            hl_bad_caught = False
            try:
                mod_ex.safe_extract_tar(hl_bad_tar, root / "out_hl_bad")
            except mod_san.ArchiveSecurityError:
                hl_bad_caught = True
            check(hl_bad_caught, "Escaping hardlink not blocked")

            hl_ok_tar = root / "hl_ok.tar"
            hl_ok = tarfile.TarInfo("alias.txt")
            hl_ok.type = tarfile.LNKTYPE
            hl_ok.linkname = "orig.txt"
            _make_tar(hl_ok_tar, [(tarfile.TarInfo("orig.txt"), b"shared-data"), (hl_ok, None)])
            out_hl = root / "out_hl_ok"
            res_hl = mod_ex.safe_extract_tar(hl_ok_tar, out_hl)
            check(
                res_hl["file_count"] == 2
                and (out_hl / "alias.txt").read_bytes() == b"shared-data",
                f"Safe internal hardlink failed: {res_hl}",
            )

            # 11. Block FIFO / char / block special device entries
            dev_caught = 0
            for idx, dtype in enumerate((tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE)):
                dtar = root / f"dev_{idx}.tar"
                di = tarfile.TarInfo(f"dev_{idx}")
                di.type = dtype
                _make_tar(dtar, [(di, None)])
                try:
                    mod_ex.safe_extract_tar(dtar, root / f"out_dev_{idx}")
                except mod_san.ArchiveSecurityError:
                    dev_caught += 1
            check(dev_caught == 3, f"Special device/FIFO blocking caught {dev_caught}/3")

            # 12. Decompression bomb protection: max_total_bytes and max_file_bytes enforced
            bomb_tar = root / "bomb.tar.gz"
            _make_tar(
                bomb_tar,
                [
                    (tarfile.TarInfo("f1.bin"), b"A" * 600),
                    (tarfile.TarInfo("f2.bin"), b"B" * 600),
                ],
                mode="w:gz",
            )
            tot_caught = False
            try:
                mod_ex.safe_extract_tar(bomb_tar, root / "out_tot", max_total_bytes=1000)
            except mod_san.ArchiveSecurityError:
                tot_caught = True
            file_caught = False
            try:
                mod_ex.safe_extract_tar(bomb_tar, root / "out_file", max_file_bytes=500)
            except mod_san.ArchiveSecurityError:
                file_caught = True
            check(
                tot_caught and file_caught and not (root / "out_tot").exists() and not (root / "out_file").exists(),
                f"Byte bomb caps failed: tot={tot_caught}, file={file_caught}",
            )

            # 13. max_files cap and duplicate member path rejection
            many_tar = root / "many.tar"
            _make_tar(many_tar, [(tarfile.TarInfo(f"f{i}.txt"), b"x") for i in range(5)])
            mf_caught = False
            try:
                mod_ex.safe_extract_tar(many_tar, root / "out_many", max_files=3)
            except mod_san.ArchiveSecurityError:
                mf_caught = True

            dup_tar = root / "dup.tar"
            _make_tar(dup_tar, [(tarfile.TarInfo("same.txt"), b"1"), (tarfile.TarInfo("./same.txt"), b"2")])
            dup_caught = False
            try:
                mod_ex.safe_extract_tar(dup_tar, root / "out_dup")
            except mod_san.ArchiveSecurityError:
                dup_caught = True
            check(mf_caught and dup_caught, f"max_files/duplicate check failed: mf={mf_caught}, dup={dup_caught}")

            # 14. Zero stray files anywhere in temp dir or workspace
            stray_td = _find_stray(root)
            check(len(stray_td) == 0, f"Stray files in temp dir: {stray_td}")

        stray_ws = _find_stray(ws)
        check(len(stray_ws) == 0, f"Stray files in workspace: {stray_ws}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All tar extract guard assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
