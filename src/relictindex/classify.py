"""Pure classification helpers: given path/name/context, decide what kind of
record a file represents. No filesystem access happens here.
"""
from __future__ import annotations

import os

from . import config

RECORD_TYPES = (
    "project", "tool", "component", "skill", "agent",
    "configuration", "documentation", "multimedia",
)


def is_project_marker_present(filenames: list[str], had_git_dir: bool) -> bool:
    return had_git_dir or any(f in config.PROJECT_MARKER_FILES for f in filenames)


def classify_file(
    *,
    name: str,
    ext: str,
    parent_dirname: str,
    is_executable: bool,
    has_shebang: bool,
    is_manifest: bool,
    is_skill_md: bool,
    is_agent_md: bool,
) -> str:
    lower = name.lower()
    if is_skill_md:
        return "skill"
    if is_agent_md:
        return "agent"
    if lower in config.DOC_FILENAMES_LOWER or ext in (".md", ".mdx", ".rst") and not is_manifest:
        return "documentation"
    if ext in config.MULTIMEDIA_EXTENSIONS:
        return "multimedia"
    if is_manifest:
        return "configuration"
    if lower in {
        "dockerfile", "makefile", "cmakelists.txt", ".gitignore", ".dockerignore",
        "docker-compose.yml", "docker-compose.yaml", ".editorconfig",
    } or lower.endswith((".cfg", ".conf", ".ini")) or (
        ext in (".toml", ".yaml", ".yml", ".json") and not is_manifest
    ):
        return "configuration"
    if (is_executable and has_shebang) or parent_dirname in {"bin", "scripts", "tools", "cli"}:
        return "tool"
    if ext in config.CODE_EXTENSIONS:
        return "component"
    return "configuration" if ext in {".env", ""} else "component"


def detect_language(ext: str) -> str | None:
    return config.LANGUAGE_BY_EXTENSION.get(ext)


def is_skill_markdown(name: str, path_parts: tuple[str, ...]) -> bool:
    return name == "SKILL.md" or ("skills" in path_parts and name.lower() == "skill.md")


def is_agent_markdown(name: str, path_parts: tuple[str, ...]) -> bool:
    return name.endswith(".md") and "agents" in path_parts
