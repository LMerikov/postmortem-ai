"""Secrets are masked before the model, the cache and the database. All values are fake."""
import importlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.redaction import MASK, redact_secrets  # noqa: E402

# Built by concatenation so secret scanners do not flag the test file.
FAKE = "Fake" + "Value123"
LONG = "a1B2" * 10


@pytest.mark.parametrize("line", [
    f"password={FAKE}",
    f"PGPASSWORD={FAKE} psql -h db",
    f'{{"user": "ana", "password": "{FAKE} with spaces"}}',
    f"api_key: {FAKE}",
    f"AWS_SECRET_ACCESS_KEY={FAKE}",
    f"client_secret='{FAKE}'",
    f"GET /cb?access_token={FAKE}&state=1",
    f"mysqldump --password {FAKE} shop",
    f"Authorization: Bearer {FAKE}",
    f"authorization=Basic {FAKE}==",
    f"sent header Bearer {LONG}",
    f"Cookie: session={FAKE}; theme=dark",
    f"postgresql://admin:{FAKE}@db.internal:5432/shop",
    f"redis://:{FAKE}@cache:6379",
])
def test_masks_values_in_context(line):
    result = redact_secrets(line)
    assert FAKE not in result and LONG not in result
    assert MASK in result


@pytest.mark.parametrize("line", [
    f"la clave es {FAKE} y fue rechazada",
    f"the password is {FAKE}",
    f"la contraseña es {FAKE}.",
    f"La contrasena era: {FAKE}",
    f"the password for the admin user was {FAKE}",
    f"la clave de la base de datos es {FAKE}",
    f"la clave secreta es {FAKE}",
    f"contraseña: {FAKE}",
    f"the API key is {FAKE}",
    f"my token is '{FAKE}', please check",
])
def test_masks_secrets_written_in_a_sentence(line):
    result = redact_secrets(line)
    assert FAKE not in result and MASK in result
    assert redact_secrets(result) == result


def test_keeps_the_sentence_punctuation():
    assert redact_secrets(f"La contraseña es {FAKE}.") == f"La contraseña es {MASK}."


@pytest.mark.parametrize("line,word", [
    ("la clave es hunter", "hunter"),
    ("the token is canguro", "canguro"),
    ("the password is swordfish", "swordfish"),
    ("la contraseña del admin es canguro", "canguro"),
])
def test_masks_a_single_word_secret_written_in_a_sentence(line, word):
    """A plain word is a secret too: it carries no digits, so the old heuristic skipped it."""
    result = redact_secrets(line)
    assert word not in result and MASK in result
    assert redact_secrets(result) == result


@pytest.mark.parametrize("line", [
    "ERROR auth: the token is malformed, rejecting request",
    "WARN the password is being rotated by vault",
    "the token is still valid",
    "session token is stale",
    "token is throttled",
    "the token is expiring",
    "the token is refreshing",
    "the secret is pending",
    "la clave es secreta",
    "la contraseña es nueva",
])
def test_leaves_credential_state_words_alone(line):
    """A word that describes the state of a credential is not its value (#90 review)."""
    assert redact_secrets(line) == line


@pytest.mark.parametrize("line", [
    "the token is HS256",
    "el token es HS256",
    "the response body is UTF-8",
    "the digest is SHA256",
    'the token is "HS256"',
    "the key is base64",
])
def test_leaves_algorithm_and_encoding_names_alone(line):
    """Algorithm and encoding names are not secrets even though they contain digits."""
    assert redact_secrets(line) == line


@pytest.mark.parametrize("line", [
    "the password reset flow failed",
    "the password is incorrect",
    "the token is expired, retrying",
    "the secret was not found in vault",
    "la contraseña es incorrecta",
    "la clave primaria está duplicada",
    "la clave es la configuración del pool",
    "el token era inválido",
    "the api key is required.",
    "la clave: revisar el balanceador",
    "secretary is Ana2 today",
])
def test_leaves_ordinary_sentences_alone(line):
    assert redact_secrets(line) == line


@pytest.mark.parametrize("token", [
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "ghp_" + LONG,
    "github_pat_" + LONG,
    "sk-ant-" + LONG,
    "gsk_" + LONG,
    "sk_live_" + LONG,
    "xoxb-" + "1234567890-abcdef",
    "AIza" + "x" * 35,
    "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0In0" + ".sig-nature",
])
def test_masks_known_token_formats_anywhere(token):
    assert redact_secrets(f"request failed for {token} at gateway") == f"request failed for {MASK} at gateway"


def test_masks_private_key_blocks():
    begin, end = "-----BEGIN RSA " + "PRIVATE KEY-----", "-----END RSA " + "PRIVATE KEY-----"
    assert redact_secrets(f"before\n{begin}\nMIIEfake\n{end}\nafter") == f"before\n{MASK}\nafter"
    assert redact_secrets(f"before\n{begin}\nMIIEfake cut off") == f"before\n{MASK}"


def test_keeps_the_surrounding_context():
    line = f"ERROR db: connect postgresql://admin:{FAKE}@db:5432/shop failed"
    assert redact_secrets(line) == f"ERROR db: connect postgresql://admin:{MASK}@db:5432/shop failed"


@pytest.mark.parametrize("line", [
    'FATAL: password authentication failed for user "admin"',
    "ERROR Token expired for session",
    "tokens_input: 812, max_tokens=4096",
    "bearer authentication is required",
    "GET https://api.example.com:8443/health 200",
    "password=null token=None secret=false",
    "password=******",
    "SecretName: payments-tls",
    "2026-01-01T03:10:13 ERROR checkout 503 upstream timeout",
])
def test_leaves_ordinary_log_lines_alone(line):
    assert redact_secrets(line) == line


def test_is_idempotent():
    once = redact_secrets(f"password={FAKE} Authorization: Bearer {LONG}")
    assert redact_secrets(once) == once


@pytest.mark.parametrize("chunk", ["a", "password", "eyJ", "://a:", "token=", "bearer ", "-----BEGIN ",
                                   "password is ", "la clave de ", "clave de a ", "token   "])
def test_large_hostile_input_stays_fast(chunk):
    start = time.perf_counter()
    redact_secrets(chunk * (100_000 // len(chunk)))
    assert time.perf_counter() - start < 2


def test_example_logs_are_left_untouched():
    """The shipped example logs hold no secrets, so masking them must be a no-op."""
    root = Path(__file__).resolve().parents[2]
    paths = sorted((root / "examples" / "logs").glob("*.log"))
    assert paths, "example logs not found"
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert redact_secrets(text) == text, path.name


@pytest.mark.parametrize("stream", [False, True])
def test_analyze_route_never_passes_secrets_on(tmp_path, monkeypatch, stream):
    db = tmp_path / "t.db"
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(db))
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False
    import routes.analyze as analyze_route

    seen = []
    postmortem = {"title": "Pool exhausted", "severity": "P1", "summary": "s"}

    def fake_analyze(content, language="es"):
        seen.append(content)
        return postmortem

    def fake_stream(content, language="es"):
        seen.append(content)
        yield json.dumps({"status": "complete", "postmortem": postmortem})

    monkeypatch.setattr(analyze_route, "analyze_logs", fake_analyze)
    monkeypatch.setattr(analyze_route, "analyze_logs_stream", fake_stream)
    logs = f"2026-01-01 ERROR payment-service timeout password={FAKE}\n2026-01-01 ERROR checkout 503\n" * 5

    resp = app_module.app.test_client().post(
        "/api/analyze", json={"content": logs, "stream": stream},
        headers={"X-Client-Id": "alice-0000000000000000"},
    )
    resp.get_data()

    assert resp.status_code == 200
    assert seen and FAKE not in seen[0] and MASK in seen[0]
    with sqlite3.connect(db) as conn:
        dump = "\n".join(conn.iterdump())
    assert "postmortem_cache" in dump
    assert FAKE.lower() not in dump.lower()
