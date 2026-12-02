"""Offline tests: no real key, no network, no paid requests."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source_health as s


@pytest.fixture
def fake(monkeypatch):
    response = Mock()
    response.status = 200
    response.read.return_value = b'{"results":[{"url":"https://example.com"}]}'
    conn = Mock()
    conn.getresponse.return_value = response
    factory = Mock(return_value=conn)
    monkeypatch.setattr(s.http.client, "HTTPSConnection", factory)
    monkeypatch.setenv("EXA_API_KEY", "synthetic-only")
    return factory, conn, response


def test_explicit_single_request(fake, monkeypatch, capsys):
    factory, conn, _ = fake
    monkeypatch.setattr(s, "run_probe", Mock(side_effect=AssertionError("unexpected global probe")))
    assert s.main(["--exa-smoke"]) == 0
    assert capsys.readouterr().out == "EXA_SMOKE_PASS\n"
    factory.assert_called_once_with("api.exa.ai", timeout=15)
    conn.request.assert_called_once()
    args, kwargs = conn.request.call_args
    assert args == ("POST", "/search")
    assert kwargs["headers"]["x-api-key"] == "synthetic-only"
    body = json.loads(kwargs["body"])
    assert body["type"] == "lite" and body["numResults"] == 1
    conn.close.assert_called_once()


def test_missing_key_never_connects(fake, monkeypatch):
    factory, _, _ = fake
    monkeypatch.delenv("EXA_API_KEY")
    assert s.exa_smoke() == ("MISSING_CREDENTIAL", 2)
    factory.assert_not_called()


@pytest.mark.parametrize("code,expected", [
    (401, "AUTH_REJECTED_401"), (403, "ACCESS_DENIED_403"),
    (429, "RATE_OR_QUOTA_LIMIT_429"), (302, "HTTP_302"),
    (500, "HTTP_500"),
])
def test_http_status_no_retry_or_redirect(fake, code, expected):
    _, conn, response = fake
    response.status = code
    assert s.exa_smoke() == (expected, 1)
    conn.request.assert_called_once()
    response.read.assert_not_called()


@pytest.mark.parametrize("body,expected", [
    (b'{"results":[]}', "EMPTY_OR_INVALID_RESULTS"),
    (b'{"results":[{}]}', "EMPTY_OR_INVALID_RESULTS"),
    (b'{"results":"bad"}', "EMPTY_OR_INVALID_RESULTS"),
    (b'[]', "UNEXPECTED_RESPONSE"),
    (b'invalid', "INVALID_RESPONSE_OR_INPUT"),
    (b'x' * 1048577, "RESPONSE_TOO_LARGE"),
])
def test_bad_response(fake, body, expected):
    _, conn, response = fake
    response.read.return_value = body
    assert s.exa_smoke() == (expected, 1)
    conn.close.assert_called_once()


def test_transport_failure_redacted(fake, capsys):
    _, conn, _ = fake
    conn.request.side_effect = RuntimeError("synthetic-sensitive-marker")
    assert s.main(["--exa-smoke"]) == 1
    assert capsys.readouterr().out == "TRANSPORT_OR_PROTOCOL_ERROR\n"


def test_cleanup_failure_redacted(fake, capsys):
    _, conn, _ = fake
    conn.close.side_effect = RuntimeError("synthetic-sensitive-marker")
    assert s.main(["--exa-smoke"]) == 1
    assert capsys.readouterr().out == "CONNECTION_CLEANUP_ERROR\n"


@pytest.mark.parametrize("key,token,expected,code", [
    ("synthetic-only", None, "EXA_PREFLIGHT_PASS", 0),
    (None, None, "MISSING_CREDENTIAL", 2),
    (" ", None, "MISSING_CREDENTIAL", 2),
    ("synthetic-only", "synthetic-vault-token", "UNEXPECTED_VAULT_TOKEN", 1),
    ("synthetic-only", "", "UNEXPECTED_VAULT_TOKEN", 1),
])
def test_preflight_has_no_network(monkeypatch, capsys, key, token, expected, code):
    for name, value in (("EXA_API_KEY", key), ("BWS_ACCESS_TOKEN", token)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    block = Mock(side_effect=AssertionError("network not allowed"))
    monkeypatch.setattr(s.http.client, "HTTPSConnection", block)
    monkeypatch.setattr(s, "run_probe", block)
    monkeypatch.setattr(s, "exa_smoke", block)
    assert s.main(["--exa-preflight"]) == code
    assert capsys.readouterr().out == expected + "\n"
    block.assert_not_called()


def test_preflight_and_paid_mode_are_exclusive(monkeypatch):
    block = Mock(side_effect=AssertionError("network not allowed"))
    monkeypatch.setattr(s, "exa_smoke", block)
    with pytest.raises(SystemExit) as exc:
        s.main(["--exa-preflight", "--exa-smoke"])
    assert exc.value.code == 2
    block.assert_not_called()
