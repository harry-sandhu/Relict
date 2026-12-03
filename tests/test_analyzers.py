from relictindex import analyzers


# ---- parse_package_json ----

def test_parse_package_json_full_manifest():
    text = (
        '{"name": "img-tool", "description": "Image CLI", '
        '"dependencies": {"sharp": "^0.33.0"}, "devDependencies": {"eslint": "^9"}, '
        '"main": "index.js", "bin": {"img": "./cli.js"}, "scripts": {"build": "tsc", "test": "jest"}}'
    )
    info = analyzers.parse_package_json(text)
    assert info.name == "img-tool"
    assert info.description == "Image CLI"
    assert info.dependencies == ["eslint", "sharp"]
    assert "index.js" in info.entry_points
    assert "./cli.js" in info.entry_points
    assert "npm run build" in info.capabilities
    assert info.confidence == "high"


def test_parse_package_json_string_bin():
    text = '{"name": "x", "bin": "./cli.js"}'
    info = analyzers.parse_package_json(text)
    assert info.entry_points == ["./cli.js"]


def test_parse_package_json_invalid_json_returns_none():
    assert analyzers.parse_package_json("{not json") is None


def test_parse_package_json_non_object_returns_none():
    assert analyzers.parse_package_json("[1, 2, 3]") is None


def test_parse_package_json_missing_optional_fields():
    info = analyzers.parse_package_json("{}")
    assert info.name is None
    assert info.dependencies == []
    assert info.entry_points == []
    assert info.capabilities == []


# ---- parse_pyproject_toml ----

def test_parse_pyproject_toml_pep621():
    text = (
        '[project]\nname = "relict"\ndescription = "An index"\n'
        'dependencies = ["requests", "click"]\n'
        '[project.scripts]\nrelict = "relictindex.cli:main"\n'
    )
    info = analyzers.parse_pyproject_toml(text)
    assert info.name == "relict"
    assert info.description == "An index"
    assert "requests" in info.dependencies
    assert "relict -> relictindex.cli:main" in info.entry_points


def test_parse_pyproject_toml_poetry_style_fallback():
    text = (
        '[tool.poetry]\nname = "poetry-proj"\ndescription = "Poetry-managed"\n'
        '[tool.poetry.dependencies]\npython = "^3.11"\nrequests = "^2.0"\n'
    )
    info = analyzers.parse_pyproject_toml(text)
    assert info.name == "poetry-proj"
    assert info.description == "Poetry-managed"
    assert "requests" in info.dependencies
    assert "python" not in info.dependencies


def test_parse_pyproject_toml_invalid_returns_none():
    assert analyzers.parse_pyproject_toml("not [ valid toml") is None


def test_parse_pyproject_toml_empty_project_table():
    info = analyzers.parse_pyproject_toml("[tool.other]\nx = 1\n")
    assert info.name is None
    assert info.dependencies == []


# ---- parse_requirements_txt ----

def test_parse_requirements_txt_parses_names_and_skips_comments():
    text = (
        "# a comment\n"
        "numpy==1.26.0\n"
        "\n"
        "scipy>=1.10,<2.0\n"
        "-e git+https://example.com/x.git\n"
        "requests[socks]\n"
    )
    info = analyzers.parse_requirements_txt(text)
    assert set(info.dependencies) == {"numpy", "scipy", "requests"}


def test_parse_requirements_txt_empty_returns_none():
    assert analyzers.parse_requirements_txt("# just a comment\n\n") is None


# ---- parse_cargo_toml ----

def test_parse_cargo_toml_basic():
    text = (
        '[package]\nname = "my-rust-tool"\ndescription = "A rust tool"\n'
        '[dependencies]\nserde = "1.0"\ntokio = "1"\n'
    )
    info = analyzers.parse_cargo_toml(text)
    assert info.name == "my-rust-tool"
    assert set(info.dependencies) == {"serde", "tokio"}


def test_parse_cargo_toml_invalid_returns_none():
    assert analyzers.parse_cargo_toml("not valid [[[ toml") is None


# ---- parse_go_mod ----

def test_parse_go_mod_extracts_module_and_deps():
    text = (
        "module github.com/example/tool\n\n"
        "go 1.21\n\n"
        "require (\n"
        "\tgithub.com/foo/bar v1.2.3\n"
        "\tgithub.com/baz/qux v0.0.1\n"
        ")\n"
    )
    info = analyzers.parse_go_mod(text)
    assert info.name == "github.com/example/tool"
    assert "github.com/foo/bar" in info.dependencies
    assert "github.com/baz/qux" in info.dependencies
    assert "go" not in info.dependencies


def test_parse_go_mod_no_module_line():
    # The require-block format (one "path vX.Y.Z" pair per line) is what the
    # regex actually targets; a module-less snippet should still find deps.
    info = analyzers.parse_go_mod("require (\n\tgithub.com/foo/bar v1.0.0\n)\n")
    assert info.name is None
    assert "github.com/foo/bar" in info.dependencies


# ---- parse_composer_json ----

def test_parse_composer_json_basic():
    text = '{"name": "vendor/pkg", "description": "A PHP lib", "require": {"php": ">=8.1", "monolog/monolog": "^3.0"}}'
    info = analyzers.parse_composer_json(text)
    assert info.name == "vendor/pkg"
    assert set(info.dependencies) == {"php", "monolog/monolog"}


def test_parse_composer_json_invalid_returns_none():
    assert analyzers.parse_composer_json("{not json") is None


# ---- parse_markdown_frontmatter ----

def test_parse_markdown_frontmatter_basic():
    text = '---\nname: audio-denoising\ndescription: "Removes noise"\n---\n\nBody.\n'
    fm = analyzers.parse_markdown_frontmatter(text)
    assert fm == {"name": "audio-denoising", "description": "Removes noise"}


def test_parse_markdown_frontmatter_no_frontmatter_returns_empty():
    assert analyzers.parse_markdown_frontmatter("# Just a heading\n\nBody.\n") == {}


def test_parse_markdown_frontmatter_skips_comment_and_malformed_lines():
    text = "---\n# comment line\nname: foo\nmalformed-no-colon\nempty:\n---\nbody\n"
    fm = analyzers.parse_markdown_frontmatter(text)
    assert fm == {"name": "foo"}


def test_parse_markdown_frontmatter_strips_quotes():
    text = "---\nname: 'quoted-value'\n---\n"
    fm = analyzers.parse_markdown_frontmatter(text)
    assert fm["name"] == "quoted-value"


# ---- extract_readme_description ----

def test_extract_readme_description_skips_headings_and_images():
    text = (
        "# My Project\n\n"
        "![badge](https://example.com/badge.svg)\n\n"
        "[![ci](https://example.com/ci.svg)](https://example.com)\n\n"
        "This is the real description paragraph spanning\n"
        "multiple lines of text.\n\n"
        "A second paragraph that should not be included.\n"
    )
    desc = analyzers.extract_readme_description(text)
    assert desc == "This is the real description paragraph spanning multiple lines of text."


def test_extract_readme_description_truncates_to_max_len():
    long_para = "word " * 200
    text = f"# Title\n\n{long_para}\n"
    desc = analyzers.extract_readme_description(text, max_len=50)
    assert len(desc) == 50


def test_extract_readme_description_no_body_returns_none():
    assert analyzers.extract_readme_description("# Only a heading\n") is None


def test_extract_readme_description_empty_text_returns_none():
    assert analyzers.extract_readme_description("") is None


# ---- detect_shebang ----

def test_detect_shebang_present():
    assert analyzers.detect_shebang("#!/usr/bin/env python3") == "/usr/bin/env python3"


def test_detect_shebang_absent():
    assert analyzers.detect_shebang("import os") is None


def test_detect_shebang_empty_string():
    assert analyzers.detect_shebang("") is None


# ---- MANIFEST_PARSERS registry ----

def test_manifest_parsers_registry_covers_expected_filenames():
    expected = {"package.json", "pyproject.toml", "requirements.txt", "Cargo.toml", "go.mod", "composer.json"}
    assert set(analyzers.MANIFEST_PARSERS.keys()) == expected
    for fn in analyzers.MANIFEST_PARSERS.values():
        assert callable(fn)
