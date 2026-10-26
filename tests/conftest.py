import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from relictindex import db as db_mod
from relictindex.config import ScanScope


@pytest.fixture
def fake_home(tmp_path: Path) -> Path:
    """Builds a small synthetic developer tree: a python project, a node
    project, a Claude skill, an excluded node_modules dir, a sensitive .env,
    fake (non-decodable) image/video files, and a symlink pointing outside
    the tree. Nothing here touches the real filesystem outside tmp_path."""
    home = tmp_path / "home"
    home.mkdir()

    py_proj = home / "projects" / "denoiser"
    py_proj.mkdir(parents=True)
    (py_proj / "pyproject.toml").write_text(
        '[project]\nname = "audio-denoiser"\n'
        'description = "Removes background noise from audio clips."\n'
        'dependencies = ["numpy", "scipy"]\n'
    )
    (py_proj / "README.md").write_text("# audio-denoiser\n\nRemoves background noise from audio clips using spectral gating.\n")
    (py_proj / "denoise.py").write_text("#!/usr/bin/env python3\nimport numpy\n\ndef denoise():\n    pass\n")
    os.chmod(py_proj / "denoise.py", 0o755)
    (py_proj / ".env").write_text("API_KEY=sk-super-secret-value-123\nDB_PASSWORD=hunter2\n")

    node_proj = home / "projects" / "img-tool"
    node_proj.mkdir(parents=True)
    (node_proj / "package.json").write_text(
        '{"name": "img-tool", "description": "Image resizing CLI", '
        '"dependencies": {"sharp": "^0.33.0"}, "bin": "./cli.js", '
        '"scripts": {"build": "tsc"}}'
    )
    (node_proj / "cli.js").write_text("#!/usr/bin/env node\nconsole.log('resize');\n")

    nm = node_proj / "node_modules" / "sharp"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("module.exports = {};\n")

    skills = home / ".claude" / "skills" / "audio-denoising"
    skills.mkdir(parents=True)
    (skills / "SKILL.md").write_text(
        "---\nname: audio-denoising\ndescription: Removes background noise from audio recordings.\n---\n\nBody text.\n"
    )

    media = home / "projects" / "denoiser" / "assets"
    media.mkdir()
    (media / "waveform.png").write_bytes(b"\xff\xd8\xff\xe0NOT_A_REAL_JPEG_JUST_GARBAGE_BYTES\x00\x01\x02")
    (media / "demo.mp4").write_bytes(os.urandom(256))

    outside = tmp_path / "outside_secret"
    outside.mkdir()
    (outside / "do_not_index.txt").write_text("should never be reached")
    link = home / "projects" / "escape_link"
    try:
        link.symlink_to(outside)
    except OSError:
        pass

    return home


@pytest.fixture
def scope_for(fake_home: Path) -> ScanScope:
    return ScanScope(roots=[str(fake_home)])


@pytest.fixture
def test_db(tmp_path: Path):
    conn = db_mod.connect(tmp_path / "test.db")
    yield conn
    conn.close()
