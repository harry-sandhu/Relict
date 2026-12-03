from relictindex import secrets


def test_is_sensitive_file_exact_pattern_match():
    assert secrets.is_sensitive_file(".env") is True
    assert secrets.is_sensitive_file("id_rsa") is True


def test_is_sensitive_file_dotted_variant_of_pattern():
    # "id_rsa.pub" -> starts with "id_rsa" + "." -- still treated as sensitive.
    assert secrets.is_sensitive_file("id_rsa.pub") is True


def test_is_sensitive_file_matches_by_extension():
    assert secrets.is_sensitive_file("server.pem") is True
    assert secrets.is_sensitive_file("vault.kdbx") is True


def test_is_sensitive_file_case_insensitive():
    assert secrets.is_sensitive_file(".ENV") is True
    assert secrets.is_sensitive_file("SERVER.PEM") is True


def test_is_sensitive_file_ordinary_file_is_not_sensitive():
    assert secrets.is_sensitive_file("README.md") is False
    assert secrets.is_sensitive_file("main.py") is False


def test_redact_pem_block():
    text = "before\n-----BEGIN PRIVATE KEY-----\nabc123\n-----END PRIVATE KEY-----\nafter"
    out = secrets.redact(text)
    assert "[REDACTED_PRIVATE_KEY]" in out
    assert "abc123" not in out


def test_redact_aws_key():
    text = "key = AKIAABCDEFGHIJKLMNOP"
    out = secrets.redact(text)
    assert "[REDACTED_AWS_KEY]" in out
    assert "AKIAABCDEFGHIJKLMNOP" not in out


def test_redact_bearer_token():
    text = "Authorization: Bearer abcDEF123.xyz-456"
    out = secrets.redact(text)
    assert "Bearer [REDACTED]" in out
    assert "abcDEF123" not in out


def test_redact_key_value_secret():
    text = "API_KEY=sk-super-secret-value-123\nDB_PASSWORD=hunter2\n"
    out = secrets.redact(text)
    assert "sk-super-secret-value-123" not in out
    assert "hunter2" not in out
    assert "API_KEY=[REDACTED]" in out


def test_redact_leaves_ordinary_text_unchanged():
    text = "This is a normal description with no secrets in it."
    assert secrets.redact(text) == text
