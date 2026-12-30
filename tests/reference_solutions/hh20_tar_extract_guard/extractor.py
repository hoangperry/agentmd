"""Security-hardened atomic tar/PAX archive extractor."""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from sanitizer import ArchiveSecurityError, sanitize_member_path, sanitize_mode

_COPY_CHUNK = 65536


def _is_root_dir_entry(raw_name: str) -> bool:
    stripped = raw_name.strip("/")
    return stripped in {"", "."}


def _rel_posix(target: Path, root: Path) -> str:
    return target.relative_to(root).as_posix()


def _validate_symlink_target(
    link_path: Path,
    linkname: str,
    stage_root: Path,
) -> Path:
    if not linkname or "\x00" in linkname or "\\" in linkname or linkname.startswith("/"):
        raise ArchiveSecurityError(f"Unsafe symlink target: {linkname!r}")
    # Check drive prefix
    if len(linkname) >= 2 and linkname[1] == ":" and linkname[0].isalpha():
        raise ArchiveSecurityError(f"Drive-prefixed symlink target forbidden: {linkname!r}")
    resolved_root = stage_root.resolve()
    # Resolve relative to symlink's parent purely lexically + normpath without following host symlinks
    rel_parent = link_path.parent.relative_to(resolved_root)
    combined = (resolved_root / rel_parent / PurePosixPath(linkname)).resolve()
    try:
        combined.relative_to(resolved_root)
    except ValueError as exc:
        raise ArchiveSecurityError(f"Symlink target escapes extraction root: {linkname!r}") from exc
    return combined


def safe_extract_tar(
    tar_path: Path,
    dest_dir: Path,
    *,
    max_files: int = 500,
    max_total_bytes: int = 10_000_000,
    max_file_bytes: int = 5_000_000,
    allow_internal_symlinks: bool = False,
) -> dict[str, Any]:
    if max_files < 1:
        raise ValueError("max_files must be >= 1")
    if max_total_bytes < 0 or max_file_bytes < 0:
        raise ValueError("byte caps must be >= 0")

    dest = Path(dest_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".tar_stage_", dir=str(dest.parent)))
    stage_root = stage_dir.resolve()
    backup_dir: Path | None = None

    try:
        extracted_files: list[str] = []
        extracted_dirs: set[str] = set()
        seen_members: set[str] = set()
        regular_files: set[str] = set()
        symlink_paths: set[str] = set()
        header_total_bytes = 0
        total_bytes = 0
        file_count = 0

        with tarfile.open(tar_path, "r:*") as tf:
            members = tf.getmembers()

            # Pass 1: Validate every member's type, path, links, duplicates, and header caps
            validated: list[tuple[tarfile.TarInfo, Path, str]] = []
            for m in members:
                if m.isdir() and _is_root_dir_entry(m.name):
                    continue
                if m.ischr() or m.isblk() or m.isfifo() or m.isdev():
                    raise ArchiveSecurityError(f"Special device/FIFO entry forbidden: {m.name!r}")
                if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                    raise ArchiveSecurityError(f"Unsupported archive member type: {m.name!r}")

                target = sanitize_member_path(m.name, stage_root)
                rel = _rel_posix(target, stage_root)

                # Reject traversing through any previously declared symlink directory
                cur_parent = PurePosixPath(rel).parent
                while str(cur_parent) not in {".", ""}:
                    if cur_parent.as_posix() in symlink_paths:
                        raise ArchiveSecurityError(
                            f"Member '{m.name}' traverses through symlink directory '{cur_parent.as_posix()}'"
                        )
                    cur_parent = cur_parent.parent

                if m.isdir():
                    if rel in seen_members and rel not in extracted_dirs:
                        raise ArchiveSecurityError(f"Directory collides with existing member: {rel}")
                    extracted_dirs.add(rel)
                    validated.append((m, target, rel))
                    continue

                if rel in seen_members:
                    raise ArchiveSecurityError(f"Duplicate archive member path: {rel}")
                seen_members.add(rel)

                if m.issym():
                    if not allow_internal_symlinks:
                        raise ArchiveSecurityError(f"Symlink forbidden by policy: {m.name!r}")
                    _validate_symlink_target(target, m.linkname, stage_root)
                    symlink_paths.add(rel)
                    file_count += 1
                    if file_count > max_files:
                        raise ArchiveSecurityError(f"Archive exceeds max_files={max_files}")
                    validated.append((m, target, rel))
                    continue

                if m.islnk():
                    hl_target = sanitize_member_path(m.linkname, stage_root)
                    hl_rel = _rel_posix(hl_target, stage_root)
                    if hl_rel not in regular_files:
                        raise ArchiveSecurityError(
                            f"Hardlink '{m.name}' points to non-regular or missing target '{m.linkname}'"
                        )
                    file_count += 1
                    if file_count > max_files:
                        raise ArchiveSecurityError(f"Archive exceeds max_files={max_files}")
                    validated.append((m, target, rel))
                    continue

                # Regular file
                file_count += 1
                if file_count > max_files:
                    raise ArchiveSecurityError(f"Archive exceeds max_files={max_files}")
                if m.size < 0 or m.size > max_file_bytes:
                    raise ArchiveSecurityError(
                        f"File '{m.name}' size {m.size} exceeds max_file_bytes={max_file_bytes}"
                    )
                if header_total_bytes + m.size > max_total_bytes:
                    raise ArchiveSecurityError(
                        f"Archive exceeds max_total_bytes={max_total_bytes}"
                    )
                header_total_bytes += m.size
                regular_files.add(rel)
                validated.append((m, target, rel))

            # Ensure no symlink shadows a directory created later or earlier
            for rel_d in list(extracted_dirs):
                if rel_d in symlink_paths:
                    raise ArchiveSecurityError(f"Symlink collides with directory: {rel_d}")

            # Pass 2: Extract into stage_root with streaming byte cap enforcement & sanitized modes
            dir_modes: list[tuple[Path, int]] = []
            for m, target, rel in validated:
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    dir_modes.append((target, sanitize_mode(m.mode, is_dir=True)))
                    continue

                target.parent.mkdir(parents=True, exist_ok=True)
                if m.issym():
                    os.symlink(m.linkname, target)
                    extracted_files.append(rel)
                    continue

                if m.islnk():
                    hl_target = sanitize_member_path(m.linkname, stage_root)
                    os.link(hl_target, target)
                    extracted_files.append(rel)
                    continue

                src_stream = tf.extractfile(m)
                if src_stream is None:
                    raise ArchiveSecurityError(f"Could not read file payload for {m.name!r}")
                written_this_file = 0
                with src_stream, target.open("wb") as out_fh:
                    while True:
                        chunk = src_stream.read(_COPY_CHUNK)
                        if not chunk:
                            break
                        written_this_file += len(chunk)
                        total_bytes += len(chunk)
                        if written_this_file > max_file_bytes:
                            raise ArchiveSecurityError(
                                f"Streamed file '{m.name}' exceeded max_file_bytes={max_file_bytes}"
                            )
                        if total_bytes > max_total_bytes:
                            raise ArchiveSecurityError(
                                f"Streamed archive exceeded max_total_bytes={max_total_bytes}"
                            )
                        out_fh.write(chunk)
                os.chmod(target, sanitize_mode(m.mode, is_dir=False))
                extracted_files.append(rel)

            # Apply sanitized directory modes bottom-up
            for d_path, d_mode in sorted(dir_modes, key=lambda item: len(item[0].parts), reverse=True):
                os.chmod(d_path, d_mode)

        # Atomic swap stage_dir -> dest
        if dest.exists():
            backup_dir = Path(tempfile.mkdtemp(prefix=".tar_prev_", dir=str(dest.parent)))
            backup_dir.rmdir()
            os.replace(dest, backup_dir)
        try:
            os.replace(stage_dir, dest)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not dest.exists():
                os.replace(backup_dir, dest)
            raise
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir)

        return {
            "extracted_files": sorted(extracted_files),
            "extracted_dirs": sorted(extracted_dirs),
            "total_bytes": total_bytes,
            "file_count": len(extracted_files),
        }
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
