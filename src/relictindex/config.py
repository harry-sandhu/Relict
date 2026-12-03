"""Default configuration for Relict: scan roots, exclusions, safety limits.

All of these can be overridden by a user config file at ``~/.relict/config.toml``
or a ``relict.toml`` in the project root. Nothing here is executed against
discovered code -- it only controls which paths the read-only scanner visits.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
RELICT_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = RELICT_PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "relict.db"
USER_CONFIG_PATHS = [HOME / ".relict" / "config.toml", RELICT_PROJECT_ROOT / "relict.toml"]

# Directories never descended into, matched by basename anywhere in the tree.
DEFAULT_EXCLUDED_DIR_NAMES = {
    "node_modules", "bower_components", ".git", ".hg", ".svn",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    "venv", ".venv", "env", ".env.d", "virtualenv",
    "dist", "build", "out", "target", ".next", ".nuxt", ".svelte-kit",
    "coverage", ".nyc_output",
    ".cache", ".npm", ".yarn", ".pnpm-store", ".cargo", ".rustup",
    ".gradle", ".m2", ".ivy2",
    ".local", ".wine", ".wine-test", ".android", ".vscode-server", ".cursor-server",
    "Pods", "DerivedData", ".terraform",
    "site-packages", "dist-packages", "vendor",
    "Steam", ".steam", ".minecraft",
    "Games", "Videos", "Pictures", "Music", "Downloads",
    "$RECYCLE.BIN", "lost+found",
}

# Hidden directories (basename starts with ".") that ARE descended into.
# Everything else starting with "." is skipped by default -- most dotdirs are
# app caches/state, not developer-authored content, and some hold credentials.
ALLOWED_HIDDEN_DIR_NAMES = {".claude", ".github"}

# Only these direct children of a ".claude" directory (home or per-project)
# are scanned. Everything else there is Claude Code's own session/runtime
# data -- conversation transcripts, shell-env dumps, shell history snapshots,
# per-file edit-history backups, telemetry -- not developer-authored content,
# and risky to open even read-only (shell snapshots and session-env in
# particular can hold exported secrets). This matches the brief's own scope:
# "skills, agents, commands, hooks, and relevant configuration files," not
# "everything under .claude".
CLAUDE_DIR_INCLUDE_SUBDIRS = {"skills", "agents", "commands", "hooks", "plugins", "plans"}
CLAUDE_DIR_INCLUDE_FILES = {"settings.json", "settings.local.json", "CLAUDE.md"}

# Absolute paths (after expanding ~) excluded outright, plus virtual filesystems.
DEFAULT_EXCLUDED_ABS_PATHS = {
    "/proc", "/sys", "/dev", "/run",
}

# File extensions treated as multimedia: metadata-only, content never opened.
IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".tif", ".webp", ".heic",
    ".heif", ".svg", ".ico", ".psd", ".raw", ".cr2", ".nef", ".arw", ".avif",
}
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v", ".mpg",
    ".mpeg", ".3gp",
    # NOTE: ".ts" (MPEG transport stream) is deliberately NOT listed here --
    # it collides with the far more common TypeScript source extension on a
    # developer machine. An actual .ts video will be read up to
    # MAX_TEXT_READ_BYTES for binary detection (never decoded as video) and
    # classified from its extension as a generic component instead of
    # multimedia. See docs/TROUBLESHOOTING.md.
}
AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma",
}
MULTIMEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

# Files whose *contents* must never be read, regardless of extension.
SENSITIVE_FILENAME_PATTERNS = (
    ".env", ".env.local", ".env.production", ".env.development", ".env.test",
    "credentials.json", "credentials.yaml", "credentials.yml",
    ".npmrc", ".netrc", ".pgpass",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "known_hosts", "authorized_keys",
    ".claude.json", "history.jsonl",  # may hold OAuth tokens / conversation history
)
SENSITIVE_EXTENSIONS = {".pem", ".key", ".pfx", ".p12", ".crt", ".asc", ".gpg", ".kdbx"}

# Windows has no POSIX executable permission bit (os.lstat().st_mode always
# reports a fixed mode there), so executability is inferred from extension
# instead on that platform. See scanner.py's is_executable detection.
WINDOWS_EXECUTABLE_EXTENSIONS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".msi"}

# Secret-shaped substrings redacted from any text that IS read (belt & suspenders).
SECRET_PATTERN_HINTS = (
    "api_key", "apikey", "api-key", "secret", "password", "passwd", "token",
    "private_key", "access_key", "client_secret", "aws_secret", "bearer ",
)

CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".go", ".rs", ".c", ".h", ".cpp", ".hpp", ".cc", ".cxx",
    ".java", ".kt", ".kts", ".php", ".rb", ".sh", ".bash", ".zsh", ".fish",
    ".lua", ".sql", ".swift", ".m", ".mm", ".scala", ".pl", ".r", ".jl",
    ".vue", ".svelte", ".yaml", ".yml", ".toml", ".json", ".md", ".mdx", ".rst",
}

LANGUAGE_BY_EXTENSION = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".go": "Go", ".rs": "Rust", ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++",
    ".cc": "C++", ".cxx": "C++", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".php": "PHP", ".rb": "Ruby", ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell",
    ".fish": "Shell", ".lua": "Lua", ".sql": "SQL", ".swift": "Swift",
    ".scala": "Scala", ".pl": "Perl", ".r": "R", ".jl": "Julia",
    ".vue": "Vue", ".svelte": "Svelte", ".yaml": "YAML", ".yml": "YAML",
    ".toml": "TOML", ".json": "JSON", ".md": "Markdown", ".mdx": "Markdown",
    ".rst": "reStructuredText",
}

PROJECT_MARKER_FILES = {
    "package.json", "pyproject.toml", "setup.py", "setup.cfg", "Cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json",
    "Gemfile", "CMakeLists.txt", "Makefile", ".git",
}

DOC_FILENAMES_LOWER = {"readme.md", "readme", "readme.txt", "readme.rst"}

# Safety limits
MAX_TEXT_READ_BYTES = 300_000        # cap on bytes read from any single file for analysis
MAX_HASH_BYTES = 25_000_000          # don't hash files larger than this (perf, not safety)
MAX_WALK_DEPTH = 40                  # guard against pathological recursion
FOLLOW_SYMLINKS = False              # never follow symlinks during traversal


@dataclass
class ScanScope:
    roots: list[str] = field(default_factory=lambda: [str(HOME)])
    excluded_dir_names: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDED_DIR_NAMES))
    excluded_abs_paths: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDED_ABS_PATHS))
    extra_excluded_paths: set[str] = field(default_factory=set)


def load_scope() -> ScanScope:
    scope = ScanScope()
    for cfg_path in USER_CONFIG_PATHS:
        if cfg_path.is_file():
            try:
                data = tomllib.loads(cfg_path.read_text(errors="replace"))
            except Exception:
                continue
            scan_cfg = data.get("scan", {})
            if "roots" in scan_cfg:
                scope.roots = [os.path.expanduser(r) for r in scan_cfg["roots"]]
            if "exclude_dirs" in scan_cfg:
                scope.excluded_dir_names |= set(scan_cfg["exclude_dirs"])
            if "exclude_paths" in scan_cfg:
                scope.extra_excluded_paths |= {os.path.expanduser(p) for p in scan_cfg["exclude_paths"]}
            break
    return scope
