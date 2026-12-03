"""Read-only filesystem walker and per-file inspector.

Hard safety rules enforced here:
  * Symlinks are never followed (directories) and never opened (files) --
    only their own lstat metadata is recorded.
  * Multimedia files (image/video/audio, by extension) are NEVER opened.
    Only os.lstat() metadata is used.
  * Sensitive files (.env, private keys, credential stores) are NEVER opened.
  * Nothing under this module ever writes, moves, deletes, or executes a
    discovered file.
"""
from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from . import analyzers, classify, config, secrets
from .config import ScanScope


def _is_windows() -> bool:
    """Indirection so tests can simulate Windows without mutating the real
    os.name, which pytest's own internals (and pathlib generally) also read --
    monkeypatching os.name directly can crash test *reporting* itself if the
    patched test fails for any reason, on some Python/pytest versions."""
    return os.name == "nt"


@dataclass
class DirEntry:
    path: str
    is_project_root: bool = True


@dataclass
class FileEntry:
    path: str
    project_root: str | None


@dataclass
class Inspected:
    fields: dict
    warnings: list[str] = field(default_factory=list)
    raw_text: str | None = None  # kept only transiently for hashing/dedup by caller


def should_exclude_dir(dirpath: str, dirname: str, scope: ScanScope) -> bool:
    full = os.path.join(dirpath, dirname)
    if full in scope.excluded_abs_paths or full in scope.extra_excluded_paths:
        return True
    for abs_excl in scope.excluded_abs_paths:
        if full == abs_excl or full.startswith(abs_excl.rstrip("/") + "/"):
            return True
    if dirname in scope.excluded_dir_names:
        return True
    if dirname.startswith(".") and dirname not in config.ALLOWED_HIDDEN_DIR_NAMES:
        return True
    if os.path.basename(dirpath) == ".claude" and dirname not in config.CLAUDE_DIR_INCLUDE_SUBDIRS:
        return True
    return False


def walk(scope: ScanScope, roots: list[str] | None = None, stats: dict | None = None):
    """Yield DirEntry (for newly discovered project roots) and FileEntry objects.
    Never follows symlinked directories; never descends past MAX_WALK_DEPTH."""
    for root in roots or scope.roots:
        root = os.path.abspath(os.path.expanduser(root))
        if not os.path.isdir(root):
            continue
        yield from _walk_one(root, scope, stats if stats is not None else {})


def _walk_one(root: str, scope: ScanScope, stats: dict):
    project_root_for: dict[str, str | None] = {}
    base_depth = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
        if depth > config.MAX_WALK_DEPTH:
            dirnames[:] = []
            continue

        had_git = ".git" in dirnames

        kept = []
        for d in dirnames:
            if should_exclude_dir(dirpath, d, scope):
                continue
            full = os.path.join(dirpath, d)
            try:
                if os.path.islink(full):
                    continue
            except OSError:
                continue
            kept.append(d)
        stats["dirs_excluded"] = stats.get("dirs_excluded", 0) + (len(dirnames) - len(kept))
        dirnames[:] = kept

        parent = os.path.dirname(dirpath)
        inherited = project_root_for.get(parent)
        has_marker = classify.is_project_marker_present(filenames, had_git)
        this_root = dirpath if has_marker else inherited
        project_root_for[dirpath] = this_root

        if has_marker:
            yield DirEntry(path=dirpath)

        in_claude_root = os.path.basename(dirpath) == ".claude"
        for filename in filenames:
            if in_claude_root and filename not in config.CLAUDE_DIR_INCLUDE_FILES:
                continue
            yield FileEntry(path=os.path.join(dirpath, filename), project_root=this_root)


def _looks_binary(sample: bytes) -> bool:
    if b"\x00" in sample:
        return True
    if not sample:
        return False
    text_chars = bytes(range(32, 127)) + b"\n\r\t\f\b"
    nontext = sum(1 for b in sample if b not in text_chars)
    return (nontext / len(sample)) > 0.30


def inspect_file(path: str, project_root: str | None) -> Inspected:
    warnings: list[str] = []
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()

    try:
        lst = os.lstat(path)
    except OSError as e:
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": "configuration",
            "name": name, "language": None, "extension": ext, "size_bytes": None,
            "mtime": None, "content_hash": None, "description": None,
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "low", "scan_status": "error", "is_executable": 0, "is_symlink": 0,
        }, warnings=[f"stat failed: {e.__class__.__name__}"])

    is_symlink = stat.S_ISLNK(lst.st_mode)
    if is_symlink:
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": "configuration",
            "name": name, "language": None, "extension": ext, "size_bytes": lst.st_size,
            "mtime": lst.st_mtime, "content_hash": None, "description": None,
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "low", "scan_status": "skipped_symlink", "is_executable": 0, "is_symlink": 1,
        }, warnings=["symlink: not followed or opened"])

    if _is_windows():
        # os.lstat().st_mode carries no real permission bits on Windows;
        # infer executability from extension instead.
        is_executable = ext in config.WINDOWS_EXECUTABLE_EXTENSIONS
    else:
        is_executable = bool(lst.st_mode & 0o111)
    size = lst.st_size
    mtime = lst.st_mtime

    if ext in config.MULTIMEDIA_EXTENSIONS:
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": "multimedia",
            "name": name, "language": None, "extension": ext, "size_bytes": size,
            "mtime": mtime, "content_hash": None, "description": None,
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "high", "scan_status": "ok", "is_executable": 0, "is_symlink": 0,
        }, warnings=["multimedia: content never opened, metadata only"])

    if secrets.is_sensitive_file(name):
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": "configuration",
            "name": name, "language": None, "extension": ext, "size_bytes": size,
            "mtime": mtime, "content_hash": None,
            "description": "[content not read: sensitive/credential file]",
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "high", "scan_status": "skipped_sensitive", "is_executable": int(is_executable),
            "is_symlink": 0,
        }, warnings=["sensitive file: content never read"])

    path_parts = Path(path).parts
    is_manifest = name in analyzers.MANIFEST_PARSERS
    is_skill_md = classify.is_skill_markdown(name, path_parts)
    is_agent_md = classify.is_agent_markdown(name, path_parts)

    if size > config.MAX_TEXT_READ_BYTES:
        record_type = classify.classify_file(
            name=name, ext=ext, parent_dirname=os.path.basename(os.path.dirname(path)),
            is_executable=is_executable, has_shebang=False, is_manifest=is_manifest,
            is_skill_md=is_skill_md, is_agent_md=is_agent_md,
        )
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": record_type,
            "name": name, "language": classify.detect_language(ext), "extension": ext,
            "size_bytes": size, "mtime": mtime, "content_hash": None, "description": None,
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "low", "scan_status": "skipped_large", "is_executable": int(is_executable),
            "is_symlink": 0,
        }, warnings=[f"file exceeds {config.MAX_TEXT_READ_BYTES} byte read cap; not analyzed"])

    try:
        with open(path, "rb") as f:
            raw = f.read(config.MAX_TEXT_READ_BYTES)
    except OSError as e:
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": "configuration",
            "name": name, "language": None, "extension": ext, "size_bytes": size,
            "mtime": mtime, "content_hash": None, "description": None,
            "capabilities": [], "dependencies": [], "entry_points": [], "invocation": None,
            "confidence": "low", "scan_status": "skipped_permission", "is_executable": int(is_executable),
            "is_symlink": 0,
        }, warnings=[f"read failed: {e.__class__.__name__}"])

    if _looks_binary(raw):
        record_type = classify.classify_file(
            name=name, ext=ext, parent_dirname=os.path.basename(os.path.dirname(path)),
            is_executable=is_executable, has_shebang=False, is_manifest=is_manifest,
            is_skill_md=is_skill_md, is_agent_md=is_agent_md,
        )
        return Inspected(fields={
            "path": path, "project_root": project_root, "record_type": record_type,
            "name": name, "language": classify.detect_language(ext), "extension": ext,
            "size_bytes": size, "mtime": mtime,
            "content_hash": _hash_bytes(raw) if size <= config.MAX_HASH_BYTES else None,
            "description": None, "capabilities": [], "dependencies": [], "entry_points": [],
            "invocation": None, "confidence": "low", "scan_status": "skipped_binary",
            "is_executable": int(is_executable), "is_symlink": 0,
        }, warnings=["binary content detected; not text-analyzed"])

    text = raw.decode("utf-8", errors="replace")
    first_line = text.splitlines()[0] if text else ""
    has_shebang = bool(analyzers.detect_shebang(first_line))

    record_type = classify.classify_file(
        name=name, ext=ext, parent_dirname=os.path.basename(os.path.dirname(path)),
        is_executable=is_executable, has_shebang=has_shebang, is_manifest=is_manifest,
        is_skill_md=is_skill_md, is_agent_md=is_agent_md,
    )

    description = None
    capabilities: list[str] = []
    dependencies: list[str] = []
    entry_points: list[str] = []
    invocation = None
    confidence = "medium"
    name_override = None

    if is_manifest:
        info = analyzers.MANIFEST_PARSERS[name](text)
        if info:
            description, dependencies, entry_points, capabilities = (
                info.description, info.dependencies, info.entry_points, info.capabilities,
            )
            name_override = info.name
            confidence = info.confidence
    elif is_skill_md or is_agent_md:
        fm = analyzers.parse_markdown_frontmatter(text)
        description = fm.get("description")
        name_override = fm.get("name")
        confidence = "high" if fm else "low"
    elif record_type == "documentation":
        description = analyzers.extract_readme_description(text)
        confidence = "medium" if description else "low"

    if has_shebang:
        interpreter = analyzers.detect_shebang(first_line)
        invocation = f"{interpreter} {path}" if not is_executable else f"./{name}  (or: {interpreter} {path})"
    elif is_executable:
        invocation = f"./{name}"

    if description:
        description = secrets.redact(description)

    content_hash = _hash_bytes(raw) if size <= config.MAX_HASH_BYTES else None

    return Inspected(
        fields={
            "path": path, "project_root": project_root, "record_type": record_type,
            "name": name_override or name, "language": classify.detect_language(ext),
            "extension": ext, "size_bytes": size, "mtime": mtime, "content_hash": content_hash,
            "description": description, "capabilities": capabilities, "dependencies": dependencies,
            "entry_points": entry_points, "invocation": invocation, "confidence": confidence,
            "scan_status": "ok", "is_executable": int(is_executable), "is_symlink": 0,
        },
        warnings=warnings,
        raw_text=text,
    )


def _hash_bytes(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()
