"""Lightweight, regex/parser-based extraction of metadata from manifests and
docs. Nothing here executes code, installs anything, or runs a build tool --
it only reads text that the scanner already decided was safe to read, and
returns structured hints. All results are best-effort and may be partial;
callers must not assume completeness.
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field


@dataclass
class ManifestInfo:
    name: str | None = None
    description: str | None = None
    dependencies: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    confidence: str = "medium"


def parse_package_json(text: str) -> ManifestInfo | None:
    try:
        data = json.loads(text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    deps = list(data.get("dependencies", {}) or {})
    deps += list(data.get("devDependencies", {}) or {})
    entries = []
    main = data.get("main")
    if isinstance(main, str):
        entries.append(main)
    bin_field = data.get("bin")
    if isinstance(bin_field, str):
        entries.append(bin_field)
    elif isinstance(bin_field, dict):
        entries.extend(str(v) for v in bin_field.values())
    scripts = data.get("scripts", {}) or {}
    capabilities = [f"npm run {k}" for k in scripts] if isinstance(scripts, dict) else []
    return ManifestInfo(
        name=data.get("name"),
        description=data.get("description"),
        dependencies=sorted(set(deps)),
        entry_points=entries,
        capabilities=capabilities,
        confidence="high",
    )


def parse_pyproject_toml(text: str) -> ManifestInfo | None:
    try:
        data = tomllib.loads(text)
    except Exception:
        return None
    proj = data.get("project", {}) if isinstance(data, dict) else {}
    deps = list(proj.get("dependencies", []) or [])
    name = proj.get("name")
    description = proj.get("description")
    entries = []
    scripts = proj.get("scripts", {}) or {}
    if isinstance(scripts, dict):
        entries.extend(f"{k} -> {v}" for k, v in scripts.items())
    if not name:
        # Poetry-style [tool.poetry]
        poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data, dict) else {}
        name = poetry.get("name")
        description = description or poetry.get("description")
        poetry_deps = poetry.get("dependencies", {}) or {}
        deps += [d for d in poetry_deps if d.lower() != "python"]
    return ManifestInfo(
        name=name, description=description, dependencies=sorted(set(deps)),
        entry_points=entries, confidence="high",
    )


def parse_requirements_txt(text: str) -> ManifestInfo | None:
    deps = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        name = re.split(r"[=<>~!\[; ]", line, maxsplit=1)[0].strip()
        if name:
            deps.append(name)
    if not deps:
        return None
    return ManifestInfo(dependencies=sorted(set(deps)), confidence="high")


def parse_cargo_toml(text: str) -> ManifestInfo | None:
    try:
        data = tomllib.loads(text)
    except Exception:
        return None
    pkg = data.get("package", {}) if isinstance(data, dict) else {}
    deps = list(data.get("dependencies", {}) or {})
    return ManifestInfo(
        name=pkg.get("name"), description=pkg.get("description"),
        dependencies=sorted(set(deps)), confidence="high",
    )


def parse_go_mod(text: str) -> ManifestInfo | None:
    name = None
    deps = []
    m = re.search(r"^module\s+(\S+)", text, re.M)
    if m:
        name = m.group(1)
    for m in re.finditer(r"^\s*([\w./-]+)\s+v[\d.]+\S*", text, re.M):
        dep = m.group(1)
        if dep not in ("go",):
            deps.append(dep)
    return ManifestInfo(name=name, dependencies=sorted(set(deps)), confidence="high")


def parse_composer_json(text: str) -> ManifestInfo | None:
    try:
        data = json.loads(text)
    except Exception:
        return None
    deps = list(data.get("require", {}) or {})
    return ManifestInfo(
        name=data.get("name"), description=data.get("description"),
        dependencies=sorted(set(deps)), confidence="high",
    )


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


def parse_markdown_frontmatter(text: str) -> dict[str, str]:
    """Minimal YAML-subset frontmatter parser: flat ``key: value`` pairs only,
    good enough for Claude skill/agent SKILL.md / agent .md headers."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" not in line or line.strip().startswith("#"):
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and not key.startswith(" "):
            out[key] = value
    return out


def extract_readme_description(text: str, max_len: int = 400) -> str | None:
    """First non-heading, non-empty paragraph of a README, as a short description."""
    lines = text.splitlines()
    para: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if para:
                break
            continue
        if stripped.startswith("#") or stripped.startswith("!["):
            continue
        if stripped.startswith(("[![", "[!")):
            continue
        para.append(stripped)
    desc = " ".join(para).strip()
    if not desc:
        return None
    return desc[:max_len]


def detect_shebang(first_line: str) -> str | None:
    if first_line.startswith("#!"):
        return first_line[2:].strip()
    return None


MANIFEST_PARSERS = {
    "package.json": parse_package_json,
    "pyproject.toml": parse_pyproject_toml,
    "requirements.txt": parse_requirements_txt,
    "Cargo.toml": parse_cargo_toml,
    "go.mod": parse_go_mod,
    "composer.json": parse_composer_json,
}
