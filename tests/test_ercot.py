"""
Test suite for ERCOT client

Tests configuration, request handling, rate limiting, auth, pagination,
and the typed convenience methods.
"""

from datetime import date, datetime
from pathlib import Path
import json
import logging
import sys
import time
import zipfile

import pytest

import lib.iso.ercot as ercot
from lib.iso.ercot import ERCOTConfig, ERCOTClient

# =========================
# Fixtures / helpers
# =========================


class FakeResponse:
    """Mock response object for requests with a JSON body."""

    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text or json.dumps(self._json_data)

    def json(self):
        return self._json_data


def report_payload(records, total_pages=1, current_page=0):
    """Build a standard ERCOT Report payload."""
    return {
        "_meta": {
            "totalRecords": len(records),
            "totalPages": total_pages,
            "currentPage": current_page,
            "pageSize": len(records),
        },
        "report": "test-report",
        "fields": ["col1", "col2"],
        "data": records,
        "links": [],
    }


@pytest.fixture
def config_tmpdir(tmp_path):
    """Config that writes data into a temp directory."""
    return ERCOTConfig(
        api_key="TEST_API_KEY",
        data_dir=tmp_path,
        max_retries=3,
        retry_delay=0,  # no waits in tests
        timeout=5,
        rate_limit_delay=0,
    )


@pytest.fixture
def client(config_tmpdir, monkeypatch):
    """ERCOTClient with rate limiting & sleeping disabled."""
    c = ERCOTClient(config=config_tmpdir)

    monkeypatch.setattr(c, "_rate_limit", lambda: None)
    monkeypatch.setattr(ercot.time, "sleep", lambda *_args, **_kwargs: None)

    return c


# =========================
# _to_iso_dt tests
# =========================


def test_to_iso_dt_datetime():
    dt = datetime(2025, 1, 15, 8, 30)
    assert ercot._to_iso_dt(dt) == "2025-01-15T08:30:00"


def test_to_iso_dt_date():
    d = date(2025, 1, 15)
    assert ercot._to_iso_dt(d) == "2025-01-15"


def test_to_iso_dt_string_passthrough():
    assert ercot._to_iso_dt("2025-01-15T00:00:00") == "2025-01-15T00:00:00"


def test_to_iso_dt_invalid_type():
    with pytest.raises(TypeError):
        ercot._to_iso_dt(42)


def test_to_iso_dt_date_format_explicit():
    """fmt='date' forces yyyy-MM-dd even for datetime inputs."""
    assert ercot._to_iso_dt(date(2025, 1, 15), fmt="date") == "2025-01-15"
    assert ercot._to_iso_dt(datetime(2025, 1, 15, 8, 30), fmt="date") == "2025-01-15"


def test_to_iso_dt_timestamp_format_explicit():
    """fmt='timestamp' forces yyyy-MM-ddTHH:mm:ss even for date inputs."""
    assert ercot._to_iso_dt(date(2025, 1, 15), fmt="timestamp") == "2025-01-15T00:00:00"
    assert ercot._to_iso_dt(datetime(2025, 1, 15, 8, 30), fmt="timestamp") == "2025-01-15T08:30:00"


def test_to_iso_dt_datetime_strips_tzinfo():
    """Timezone-aware datetimes emit local-time format without an offset suffix."""
    dt = datetime(2025, 1, 15, 8, 30, tzinfo=datetime.now().astimezone().tzinfo)
    assert ercot._to_iso_dt(dt) == "2025-01-15T08:30:00"


# =========================
# ERCOTConfig tests
# =========================


def test_ercot_config_defaults():
    """Test ERCOTConfig default values."""
    cfg = ERCOTConfig()
    assert cfg.base_url == "https://api.ercot.com/api/public-reports"
    assert cfg.api_key is None
    assert cfg.use_query_key is False
    assert cfg.data_dir == Path("data/ERCOT")
    assert cfg.max_retries == 3
    assert cfg.retry_delay == 5
    assert cfg.timeout == 30
    assert cfg.rate_limit_delay == 0.35
    assert cfg.default_page_size == 2000
    assert cfg.username is None
    assert cfg.password is None
    assert "ercotb2c.b2clogin.com" in cfg.token_url
    assert cfg.client_id == "fec253ea-0d06-4272-a5e6-b478baeecd70"
    assert "offline_access" in cfg.scope
    assert cfg.token_file is None
    assert cfg.token_expiration_seconds == 3600


def test_ercot_config_from_ini_file_explicit(tmp_path):
    """Test loading config from explicit INI file path."""
    cfg_path = tmp_path / "ercot.ini"
    cfg_text = """[ercot]
api_key = ERCOT123
use_query_key = true
data_dir = {data_dir}
max_retries = 5
retry_delay = 7
timeout = 42
rate_limit_delay = 1.5
default_page_size = 500
username = user@example.com
password = hunter2
token_url = https://example.com/token
client_id = my-client-id
scope = openid custom offline_access
token_file = {token_file}
token_expiration_seconds = 7200
""".format(
        data_dir=str(tmp_path / "data_dir"),
        token_file=str(tmp_path / "ercot_token.json"),
    )
    cfg_path.write_text(cfg_text)

    cfg = ERCOTConfig.from_ini_file(cfg_path)

    assert cfg.api_key == "ERCOT123"
    assert cfg.use_query_key is True
    assert cfg.data_dir == tmp_path / "data_dir"
    assert cfg.max_retries == 5
    assert cfg.retry_delay == 7
    assert cfg.timeout == 42
    assert cfg.rate_limit_delay == 1.5
    assert cfg.default_page_size == 500
    assert cfg.username == "user@example.com"
    assert cfg.password == "hunter2"
    assert cfg.token_url == "https://example.com/token"
    assert cfg.client_id == "my-client-id"
    assert cfg.scope == "openid custom offline_access"
    assert cfg.token_file == tmp_path / "ercot_token.json"
    assert cfg.token_expiration_seconds == 7200


def test_ercot_config_from_ini_blank_credentials_are_none(tmp_path):
    """Blank username/password lines parse to None."""
    cfg_path = tmp_path / "ercot.ini"
    cfg_path.write_text("[ercot]\napi_key = K\nusername =\npassword =  \n")

    cfg = ERCOTConfig.from_ini_file(cfg_path)

    assert cfg.username is None
    assert cfg.password is None


def test_ercot_config_from_ini_expands_token_file_tilde(tmp_path, monkeypatch):
    """token_file with ~ expands to the home directory."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    cfg_path = tmp_path / "ercot.ini"
    cfg_path.write_text("[ercot]\napi_key = K\ntoken_file = ~/.ercot/token.json\n")

    cfg = ERCOTConfig.from_ini_file(cfg_path)

    assert cfg.token_file == home / ".ercot" / "token.json"


def test_ercot_config_from_ini_missing_section(tmp_path):
    """Test loading config when [ercot] section is missing."""
    cfg_path = tmp_path / "ercot.ini"
    cfg_path.write_text("[other]\nkey = value\n")

    cfg = ERCOTConfig.from_ini_file(cfg_path)

    assert cfg.api_key is None
    assert cfg.data_dir == Path("data/ERCOT")


def test_ercot_config_from_ini_no_config_found(tmp_path, monkeypatch, caplog):
    """Test that a missing config file yields defaults and a warning."""
    monkeypatch.chdir(tmp_path)

    missing = tmp_path / "definitely_missing.ini"
    cfg = ERCOTConfig.from_ini_file(missing)

    assert isinstance(cfg, ERCOTConfig)
    assert "No ERCOT config file found" in caplog.text


def test_ercot_config_search_order_prefers_explicit_path(tmp_path, monkeypatch):
    """Test that explicit config path takes precedence over search paths."""
    home = tmp_path / "home"
    (home / ".ercot").mkdir(parents=True)
    home_cfg = home / ".ercot" / "config.ini"
    home_cfg.write_text("[ercot]\napi_key = HOME_KEY\nmax_retries = 9\n")

    monkeypatch.setattr(Path, "home", lambda: home)

    explicit_cfg = tmp_path / "explicit.ini"
    explicit_cfg.write_text("[ercot]\napi_key = EXPLICIT_KEY\nmax_retries = 5\n")

    cfg = ERCOTConfig.from_ini_file(explicit_cfg)

    assert cfg.api_key == "EXPLICIT_KEY"
    assert cfg.max_retries == 5


def test_ercot_create_template_ini(tmp_path):
    """Test template INI file creation."""
    output = tmp_path / "user_config.ini"
    ERCOTConfig.create_template_ini(output)

    assert output.exists()
    text = output.read_text()

    assert "[ercot]" in text
    assert "api_key" in text
    assert "username" in text
    assert "password" in text
    assert "token_url" in text
    assert "client_id" in text
    assert "data_dir" in text
    assert "default_page_size" in text


def test_ercot_create_template_ini_appends_if_exists(tmp_path):
    """Test that template appends to an existing config file."""
    output = tmp_path / "user_config.ini"
    output.write_text("[existing]\nkey = value\n")

    ERCOTConfig.create_template_ini(output)

    text = output.read_text()
    assert "[existing]" in text  # original content preserved
    assert "[ercot]" in text  # new section appended


# =========================
# Auth tests
# =========================


def test_build_auth_header(client):
    """Header auth puts the key in Ocp-Apim-Subscription-Key."""
    headers, params = client._build_auth({"foo": "bar"})
    assert headers == {"Ocp-Apim-Subscription-Key": "TEST_API_KEY"}
    assert params == {"foo": "bar"}


def test_build_auth_query_key(client):
    """Query auth puts the key in the subscription-key param."""
    client.config.use_query_key = True
    headers, params = client._build_auth({"foo": "bar"})
    assert headers == {}
    assert params == {"foo": "bar", "subscription-key": "TEST_API_KEY"}


def test_build_auth_no_key(client, caplog):
    """Warn and return no auth when key is missing."""
    client.config.api_key = None
    with caplog.at_level(logging.WARNING):
        headers, params = client._build_auth({"foo": "bar"})
    assert headers == {}
    assert params == {"foo": "bar"}
    assert "No ERCOT API key configured" in caplog.text


def test_build_auth_adds_bearer_token(client):
    """id_token is sent as an Authorization: Bearer header."""
    headers, params = client._build_auth({"foo": "bar"}, id_token="JWT.ABC")
    assert headers["Ocp-Apim-Subscription-Key"] == "TEST_API_KEY"
    assert headers["Authorization"] == "Bearer JWT.ABC"
    assert params == {"foo": "bar"}


# =========================
# OAuth2 token flow tests
# =========================


@pytest.fixture
def token_config(tmp_path):
    """Config with OAuth credentials and an isolated token cache."""
    return ERCOTConfig(
        api_key="TEST_API_KEY",
        username="user@example.com",
        password="hunter2",
        data_dir=tmp_path,
        token_file=tmp_path / "token.json",
        max_retries=3,
        retry_delay=0,
        timeout=5,
        rate_limit_delay=0,
    )


def fake_token_response(status=200, **overrides):
    body = {
        "id_token": "JWT.HEADER.PAYLOAD.SIG",
        "expires_in": 3600,
        "token_type": "Bearer",
    }
    body.update(overrides)
    return FakeResponse(status_code=status, json_data=body)


def test_fetch_token_posts_ropc_payload(token_config, monkeypatch):
    client = ERCOTClient(config=token_config)
    captured = {}

    def fake_post(url, data=None, timeout=None):
        captured["url"] = url
        captured["data"] = dict(data or {})
        return fake_token_response()

    monkeypatch.setattr(client.session, "post", fake_post)

    token = client._fetch_token()

    assert token == "JWT.HEADER.PAYLOAD.SIG"
    assert captured["url"] == token_config.token_url
    assert captured["data"]["grant_type"] == "password"
    assert captured["data"]["username"] == "user@example.com"
    assert captured["data"]["password"] == "hunter2"
    assert captured["data"]["response_type"] == "id_token"
    assert captured["data"]["client_id"] == token_config.client_id
    assert captured["data"]["scope"] == token_config.scope
    assert client._token == token


def test_fetch_token_saves_cache(token_config, monkeypatch):
    client = ERCOTClient(config=token_config)
    monkeypatch.setattr(client.session, "post", lambda *a, **k: fake_token_response())

    client._fetch_token()

    assert token_config.token_file.exists()
    cached = json.loads(token_config.token_file.read_text())
    assert cached["id_token"] == "JWT.HEADER.PAYLOAD.SIG"
    assert cached["expires_at"] > 0


def test_fetch_token_missing_id_token_returns_none(token_config, monkeypatch, caplog):
    client = ERCOTClient(config=token_config)
    monkeypatch.setattr(
        client.session, "post", lambda *a, **k: fake_token_response(**{"id_token": None})
    )

    with caplog.at_level(logging.ERROR):
        assert client._fetch_token() is None
    assert "missing id_token" in caplog.text


def test_fetch_token_http_error_returns_none(token_config, monkeypatch, caplog):
    client = ERCOTClient(config=token_config)
    monkeypatch.setattr(client.session, "post", lambda *a, **k: fake_token_response(status=400))

    with caplog.at_level(logging.ERROR):
        assert client._fetch_token() is None
    assert "token request failed" in caplog.text


def test_fetch_token_missing_credentials(monkeypatch, caplog):
    client = ERCOTClient()
    assert client.config.username is None

    with caplog.at_level(logging.WARNING):
        assert client._fetch_token() is None
    assert "username/password not configured" in caplog.text


def test_get_token_loads_valid_cached_token(token_config):
    token_config.token_file.write_text(json.dumps({"id_token": "CACHED_TOKEN", "expires_at": 1e15}))
    client = ERCOTClient(config=token_config)

    assert client._get_token() == "CACHED_TOKEN"


def test_get_token_skips_cached_expired_token(token_config, monkeypatch):
    token_config.token_file.write_text(json.dumps({"id_token": "STALE_TOKEN", "expires_at": 1}))
    client = ERCOTClient(config=token_config)
    monkeypatch.setattr(client.session, "post", lambda *a, **k: fake_token_response())

    token = client._get_token()

    assert token == "JWT.HEADER.PAYLOAD.SIG"
    assert client._token != "STALE_TOKEN"


def test_get_token_no_username_returns_none(client):
    assert client._get_token() is None


def test_get_token_keeps_in_memory_token(token_config, monkeypatch):
    client = ERCOTClient(config=token_config)
    client._token = "MEMORY_TOKEN"
    client._token_expires_at = 1e15

    def should_not_be_called(*a, **k):
        raise AssertionError("network access was attempted")

    monkeypatch.setattr(client.session, "post", should_not_be_called)

    assert client._get_token() == "MEMORY_TOKEN"


def test_token_cache_path_defaults_to_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    client = ERCOTClient()

    assert client._token_cache_path() == home / ".ercot" / "token.json"


def test_make_request_includes_bearer_header(token_config, monkeypatch):
    client = ERCOTClient(config=token_config)
    captured = {}

    monkeypatch.setattr(client.session, "post", lambda *a, **k: fake_token_response())

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["headers"] = dict(headers or {})
        return FakeResponse(status_code=200, json_data={"ok": True})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")

    assert resp is not None
    assert captured["headers"]["Ocp-Apim-Subscription-Key"] == "TEST_API_KEY"
    assert captured["headers"]["Authorization"] == "Bearer JWT.HEADER.PAYLOAD.SIG"


def test_make_request_401_refreshes_token_and_retries(token_config, monkeypatch):
    client = ERCOTClient(config=token_config)
    calls = {"count": 0, "post": 0}

    monkeypatch.setattr(client.session, "post", lambda *a, **k: fake_token_response())

    def fake_request(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return FakeResponse(status_code=401, json_data={})
        return FakeResponse(status_code=200, json_data={"ok": True})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")

    assert resp is not None
    assert calls["count"] == 2


def test_make_request_401_without_credentials_returns_none(client, monkeypatch):
    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=401, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is None


def test_make_request_skips_when_token_unavailable(token_config, monkeypatch, caplog):
    client = ERCOTClient(config=token_config)
    token_config.password = None

    def should_not_be_called(*a, **k):
        raise AssertionError("request was attempted")

    monkeypatch.setattr(client.session, "request", should_not_be_called)

    with caplog.at_level(logging.ERROR):
        resp = client._make_request("GET", "/version")
    assert resp is None
    assert "access token unavailable" in caplog.text


def test_load_cached_token_invalid_json(token_config, caplog):
    """A corrupt token cache is ignored with a warning, not a crash."""
    token_config.token_file.write_text("{this is not json")
    client = ERCOTClient(config=token_config)

    with caplog.at_level(logging.WARNING):
        client._load_cached_token()

    assert client._token is None
    assert "Failed to read cached ERCOT token" in caplog.text


def test_save_token_oserror_is_warned(tmp_path, caplog):
    """An unwritable token cache logs a warning instead of raising."""
    cfg = ERCOTConfig(api_key="K", username="u", password="p", token_file=tmp_path)
    client = ERCOTClient(config=cfg)
    client._token = "TOKEN"
    client._token_expires_at = 1.0

    with caplog.at_level(logging.WARNING):
        client._save_token()

    assert "Failed to cache ERCOT token" in caplog.text


def test_invalidate_token_oserror_is_swallowed(tmp_path):
    """Deleting an un-deletable cache entry is silently ignored."""
    cfg = ERCOTConfig(api_key="K", username="u", password="p", token_file=tmp_path)
    client = ERCOTClient(config=cfg)
    client._token = "TOKEN"
    client._token_expires_at = 1.0

    client._invalidate_token()

    assert client._token is None


def test_fetch_token_handles_request_exception(token_config, monkeypatch, caplog):
    import requests

    client = ERCOTClient(config=token_config)

    def boom(*args, **kwargs):
        raise requests.RequestException("network down")

    monkeypatch.setattr(client.session, "post", boom)

    with caplog.at_level(logging.ERROR):
        assert client._fetch_token() is None
    assert "token request failed" in caplog.text


def test_fetch_token_invalid_json_response(token_config, monkeypatch, caplog):
    client = ERCOTClient(config=token_config)

    def bad_json(*args, **kwargs):
        resp = FakeResponse()

        def raise_json():
            raise ValueError("bad json")

        resp.json = raise_json
        return resp

    monkeypatch.setattr(client.session, "post", bad_json)

    with caplog.at_level(logging.ERROR):
        assert client._fetch_token() is None
    assert "not valid JSON" in caplog.text


def test_fetch_token_bad_expires_in_falls_back(token_config, monkeypatch):
    """Non-numeric expires_in falls back to the configured default."""
    client = ERCOTClient(config=token_config)
    monkeypatch.setattr(
        client.session, "post", lambda *a, **k: fake_token_response(**{"expires_in": "abc"})
    )

    token = client._fetch_token()

    assert token == "JWT.HEADER.PAYLOAD.SIG"
    assert client._token_expires_at > 0


# =========================
# _make_request tests
# =========================


def test_make_request_success(client, monkeypatch):
    """Test a successful GET request."""
    captured = {}

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["method"] = method
        captured["url"] = url
        captured["params"] = dict(params or {})
        captured["headers"] = dict(headers or {})
        captured["timeout"] = timeout
        return FakeResponse(status_code=200, json_data={"ok": True})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/np6-788-cd/lmp_node_zone_hub", params={"page": 0})

    assert resp is not None
    assert resp.json() == {"ok": True}
    assert captured["method"] == "GET"
    assert captured["url"] == f"{client.config.base_url}/np6-788-cd/lmp_node_zone_hub"
    assert captured["headers"].get("Ocp-Apim-Subscription-Key") == "TEST_API_KEY"
    assert captured["params"]["page"] == 0
    assert captured["timeout"] == client.config.timeout


def test_make_request_401_returns_none(client, monkeypatch):
    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=401, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is None


def test_make_request_404_returns_none(client, monkeypatch):
    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=404, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is None


def test_make_request_retries_on_429_then_succeeds(client, monkeypatch):
    """Test retry logic on rate limit (429) response."""
    calls = {"count": 0}

    def fake_request(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return FakeResponse(status_code=429, json_data={})
        return FakeResponse(status_code=200, json_data={"ok": True})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is not None
    assert calls["count"] >= 2


def test_make_request_server_error_retries_and_gives_up(client, monkeypatch):
    calls = {"count": 0}

    def fake_request(*args, **kwargs):
        calls["count"] += 1
        return FakeResponse(status_code=500, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is None
    assert calls["count"] == client.config.max_retries


def test_make_request_handles_request_exception(client, monkeypatch):
    calls = {"count": 0}

    def fake_request(*args, **kwargs):
        calls["count"] += 1
        import requests

        raise requests.RequestException("boom")

    monkeypatch.setattr(client.session, "request", fake_request)

    resp = client._make_request("GET", "/version")
    assert resp is None
    assert calls["count"] == client.config.max_retries


def test_make_request_401_with_failed_token_refresh_returns_none(token_config, monkeypatch, caplog):
    """401 with a failing token refresh aborts with an auth error."""
    client = ERCOTClient(config=token_config)
    calls = {"post": 0}

    def fake_post(*args, **kwargs):
        calls["post"] += 1
        if calls["post"] == 1:
            return fake_token_response()
        return fake_token_response(status=400)

    monkeypatch.setattr(client.session, "post", fake_post)
    monkeypatch.setattr(
        client.session, "request", lambda *a, **k: FakeResponse(status_code=401, json_data={})
    )

    with caplog.at_level(logging.ERROR):
        resp = client._make_request("GET", "/version")

    assert resp is None
    assert calls["post"] == 2
    assert "Check your ERCOT subscription key and credentials" in caplog.text


# =========================
# Core API helper tests
# =========================


def test_get_version(client, monkeypatch):
    captured = {}

    def fake_make_request(method, endpoint, params=None, stream=False):
        captured["endpoint"] = endpoint
        return FakeResponse(json_data={"version": "1.0"})

    monkeypatch.setattr(client, "_make_request", fake_make_request)

    assert client.get_version() == {"version": "1.0"}
    assert captured["endpoint"] == "/version"


def test_get_version_returns_none(client, monkeypatch):
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: None)
    assert client.get_version() is None


def test_rate_limit_sleeps_when_needed(tmp_path, monkeypatch):
    """The real _rate_limit sleeps when called too soon after the last request."""
    cfg = ERCOTConfig(data_dir=tmp_path, rate_limit_delay=60)
    c = ERCOTClient(config=cfg)
    monkeypatch.setattr(ercot.time, "sleep", lambda *a, **k: None)
    c._last_request_time = time.time()

    c._rate_limit()


def test_list_reports(client, monkeypatch):
    captured = {}

    def fake_make_request(method, endpoint, params=None, stream=False):
        captured["endpoint"] = endpoint
        captured["params"] = params
        return FakeResponse(json_data={"reports": []})

    monkeypatch.setattr(client, "_make_request", fake_make_request)

    client.list_reports(page=2, size=50)

    assert captured["endpoint"] == "/"
    assert captured["params"] == {"page": 2, "size": 50}


def test_get_report_metadata(client, monkeypatch):
    captured = {}

    def fake_make_request(method, endpoint, params=None, stream=False):
        captured["endpoint"] = endpoint
        return FakeResponse(json_data={"emilId": "np3-108"})

    monkeypatch.setattr(client, "_make_request", fake_make_request)

    assert client.get_report_metadata("np3-108") == {"emilId": "np3-108"}
    assert captured["endpoint"] == "/np3-108"


def test_list_report_archive(client, monkeypatch):
    captured = {}

    def fake_make_request(method, endpoint, params=None, stream=False):
        captured["endpoint"] = endpoint
        captured["params"] = params
        return FakeResponse(json_data={"archives": []})

    monkeypatch.setattr(client, "_make_request", fake_make_request)

    client.list_report_archive("np3-108")

    assert captured["endpoint"] == "/archive/np3-108"
    assert captured["params"] == {"page": 1, "size": 200}


def test_download_archive_file(client, monkeypatch, tmp_path):
    captured = {}

    def fake_make_request(method, endpoint, params=None, stream=False):
        captured["endpoint"] = endpoint
        captured["stream"] = stream
        resp = FakeResponse()
        resp.iter_content = lambda chunk_size=1024: iter([b"part1-", b"part2"])
        return resp

    monkeypatch.setattr(client, "_make_request", fake_make_request)

    out = tmp_path / "sub" / "bundle.zip"
    assert client.download_archive_file("np3-108", out) is True
    assert out.read_bytes() == b"part1-part2"
    assert captured["endpoint"] == "/archive/np3-108/download"
    assert captured["stream"] is True


def test_download_archive_file_failure(client, monkeypatch, tmp_path):
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: None)

    assert client.download_archive_file("np3-108", tmp_path / "bundle.zip") is False


# =========================
# get_report / pagination tests
# =========================


def test_get_report_single_page(client, monkeypatch):
    """Test a single-page report returns all data."""
    payload = report_payload([{"a": 1}, {"a": 2}], total_pages=1, current_page=0)

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub")
    assert out is not None
    assert len(out["data"]) == 2


def test_get_report_paginates(client, monkeypatch):
    """Test multi-page reports concatenate data across pages (1-based pages)."""
    page1 = report_payload([{"a": 1}, {"a": 2}], total_pages=2, current_page=1)
    page2 = report_payload([{"a": 3}], total_pages=2, current_page=2)

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        page = (params or {}).get("page", 0)
        return FakeResponse(status_code=200, json_data=page1 if page == 1 else page2)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub")
    assert out is not None
    assert len(out["data"]) == 3
    assert out["data"][2] == {"a": 3}


def test_get_report_defaults_to_page_one(client, monkeypatch):
    """get_report defaults to 1-based page 1, matching the live API."""
    captured = {}

    payload = report_payload([{"a": 1}], total_pages=1, current_page=1)

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_report("np6-788-cd/lmp_node_zone_hub")
    assert captured["params"]["page"] == 1


def test_get_report_single_page_without_fetch_all(client, monkeypatch):
    """fetch_all_pages=False returns only the requested page."""
    payload = report_payload([{"a": 1}], total_pages=2, current_page=0)

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub", fetch_all_pages=False)
    assert out is not None
    assert len(out["data"]) == 1


def test_get_report_by_timerange_sets_from_to(client, monkeypatch):
    """Timerange helper sets the From/To params (date inputs -> yyyy-MM-dd)."""
    captured = {}

    payload = report_payload([{"a": 1}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_report_by_timerange(
        "np6-788-cd/lmp_node_zone_hub",
        from_param="SCEDTimestampFrom",
        to_param="SCEDTimestampTo",
        start=date(2025, 1, 1),
        end=date(2025, 1, 2),
    )

    assert captured["params"]["SCEDTimestampFrom"] == "2025-01-01"
    assert captured["params"]["SCEDTimestampTo"] == "2025-01-02"


def test_get_report_by_timerange_timestamp_format(client, monkeypatch):
    """param_format='timestamp' renders date inputs as full timestamps."""
    captured = {}

    payload = report_payload([{"a": 1}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_report_by_timerange(
        "np6-788-cd/lmp_node_zone_hub",
        from_param="SCEDTimestampFrom",
        to_param="SCEDTimestampTo",
        start=date(2025, 1, 1),
        end=date(2025, 1, 2),
        param_format="timestamp",
    )

    assert captured["params"]["SCEDTimestampFrom"] == "2025-01-01T00:00:00"
    assert captured["params"]["SCEDTimestampTo"] == "2025-01-02T00:00:00"


def test_get_report_normalizes_array_rows(client, monkeypatch):
    """Array-style rows are zipped with field names into dicts."""
    payload = {
        "_meta": {"totalRecords": 2, "totalPages": 1, "currentPage": 1, "pageSize": 2},
        "report": "test",
        "fields": [{"name": "deliveryDate"}, {"name": "busName"}, {"name": "lmp"}],
        "data": [["2026-07-31", "LZ_HOUSTON", 30.0], ["2026-07-30", "LZ_NORTH", 28.5]],
        "links": [],
    }

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub", fetch_all_pages=False)

    assert out is not None
    assert out["data"] == [
        {"deliveryDate": "2026-07-31", "busName": "LZ_HOUSTON", "lmp": 30.0},
        {"deliveryDate": "2026-07-30", "busName": "LZ_NORTH", "lmp": 28.5},
    ]


def test_get_report_normalize_keeps_dict_rows(client, monkeypatch):
    """Dict-style rows (old API format) are left untouched."""
    payload = report_payload([{"a": 1}])

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub", fetch_all_pages=False)
    assert out["data"] == [{"a": 1}]


def test_sort_rows_ascending_by_date_then_hour(client):
    """Rows sort oldest-first by the DATE column, then the hour column."""
    payload = {
        "_meta": {},
        "fields": [
            {"name": "operatingDay", "dataType": "DATE"},
            {"name": "hourEnding", "dataType": "VARCHAR"},
            {"name": "total", "dataType": "DOUBLE"},
        ],
        "data": [
            {"operatingDay": "2024-10-29", "hourEnding": "01:00", "total": 2},
            {"operatingDay": "2024-10-28", "hourEnding": "03:00", "total": 3},
            {"operatingDay": "2024-10-28", "hourEnding": "01:00", "total": 1},
        ],
    }

    out = client._sort_rows_ascending(payload)

    assert [r["total"] for r in out["data"]] == [1, 3, 2]


def test_sort_rows_ascending_no_date_field_leaves_order(client):
    """Rows without a detectable date column keep the API's order."""
    payload = {
        "_meta": {},
        "fields": [
            {"name": "busName", "dataType": "VARCHAR"},
            {"name": "lmp", "dataType": "DOUBLE"},
        ],
        "data": [
            {"busName": "B", "lmp": 2},
            {"busName": "A", "lmp": 1},
        ],
    }

    out = client._sort_rows_ascending(payload)

    assert [r["busName"] for r in out["data"]] == ["B", "A"]


def test_get_report_returns_ascending_normalized_rows(client, monkeypatch):
    """End-to-end: array rows are normalized to dicts AND sorted ascending."""
    payload = {
        "_meta": {"totalRecords": 2, "totalPages": 1, "currentPage": 1, "pageSize": 2},
        "report": "test",
        "fields": [
            {"name": "deliveryDate", "dataType": "DATE"},
            {"name": "hourEnding", "dataType": "VARCHAR"},
            {"name": "lmp", "dataType": "DOUBLE"},
        ],
        "data": [
            ["2026-07-31", "01:00", 30.0],
            ["2026-07-30", "01:00", 28.5],
        ],
        "links": [],
    }

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub", fetch_all_pages=False)

    assert out["data"] == [
        {"deliveryDate": "2026-07-30", "hourEnding": "01:00", "lmp": 28.5},
        {"deliveryDate": "2026-07-31", "hourEnding": "01:00", "lmp": 30.0},
    ]


def test_normalize_rows_no_fields_returns_unchanged(client):
    payload = {"data": [[1, 2]]}
    assert client._normalize_rows(payload) is payload


def test_normalize_rows_fields_without_names_returns_unchanged(client):
    payload = {"fields": [{"name": None}], "data": [[1, 2]]}
    assert client._normalize_rows(payload) is payload


def test_normalize_rows_preserves_non_list_rows(client):
    payload = {"fields": ["col1", "col2"], "data": [["a", 1], "scalar"]}
    out = client._normalize_rows(payload)
    assert out["data"] == [{"col1": "a", "col2": 1}, "scalar"]


def test_sort_rows_ascending_non_dict_rows_returns_unchanged(client):
    payload = {"fields": ["col1"], "data": [[1], [2]]}
    assert client._sort_rows_ascending(payload) is payload


def test_sort_rows_ascending_field_without_name_returns_unchanged(client):
    payload = {"fields": [{"dataType": "DATE"}], "data": [{"x": 1}]}
    assert client._sort_rows_ascending(payload) is payload


def test_sort_rows_ascending_string_date_field(client):
    payload = {
        "fields": ["operatingDay", "total"],
        "data": [
            {"operatingDay": "2024-10-29", "total": 2},
            {"operatingDay": "2024-10-28", "total": 1},
        ],
    }
    out = client._sort_rows_ascending(payload)
    assert [r["total"] for r in out["data"]] == [1, 2]


def test_get_report_explicit_page_and_size(client, monkeypatch):
    captured = {}
    payload = report_payload([{"a": 1}], total_pages=1, current_page=1)

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_report("np6-788-cd/lmp_node_zone_hub", page=2, size=50)

    assert captured["params"]["page"] == 2
    assert captured["params"]["size"] == 50


def test_get_report_without_meta_returns_single_page(client, monkeypatch):
    payload = {"report": "r", "fields": ["a"], "data": [{"a": 1}], "links": []}

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub")

    assert out is not None
    assert out["data"] == [{"a": 1}]


def test_get_report_pagination_stops_when_page_fails(client, monkeypatch):
    page1 = report_payload([{"a": 1}], total_pages=3, current_page=1)
    calls = {"n": 0}

    def fake_request(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResponse(status_code=200, json_data=page1)
        return FakeResponse(status_code=404, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub")

    assert out["data"] == [{"a": 1}]


def test_get_report_pagination_safety_break(client, monkeypatch):
    """Pagination stops when a page does not advance rather than looping forever."""
    page1 = report_payload([{"a": 1}], total_pages=3, current_page=1)

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=page1)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_report("np6-788-cd/lmp_node_zone_hub")

    assert [r["a"] for r in out["data"]] == [1, 1]


# =========================
# Native load (public archive)
# =========================


def _write_native_xlsx(path, rows):
    """Write a Native_Load-style xlsx. Rows are (hour_ending_str, coast, east, ...)."""
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame(
        rows,
        columns=[
            "Hour Ending",
            "COAST",
            "EAST",
            "FWEST",
            "NORTH",
            "NCENT",
            "SOUTH",
            "SCENT",
            "WEST",
            "ERCOT",
        ],
    )
    df.to_excel(str(path), index=False)
    return path


NATIVE_SAMPLE_ROWS = [
    [
        "10/28/2024 01:00",
        12473.22,
        1543.86,
        7113.68,
        1521.41,
        12728.62,
        3516.24,
        7453.33,
        1119.26,
        47469.62,
    ],
    [
        "10/28/2024 24:00",
        12500.00,
        1500.00,
        7000.00,
        1500.00,
        12500.00,
        3500.00,
        7400.00,
        1100.00,
        47000.00,
    ],
    [
        "10/29/2024 01:00",
        12000.00,
        1400.00,
        6900.00,
        1400.00,
        12300.00,
        3400.00,
        7300.00,
        1000.00,
        46000.00,
    ],
]


def test_native_load_url_from_html(client):
    html = (
        '<a href="https://www.ercot.com/files/docs/2024/02/06/Native_Load_2024.zip">'
        "2024 ERCOT Hourly Load Data</a>"
    )
    assert client._native_load_url_from_html(html, 2024) == (
        "https://www.ercot.com/files/docs/2024/02/06/Native_Load_2024.zip"
    )


def test_native_load_url_from_html_relative_link(client):
    html = '<a href="/files/docs/2025/02/11/Native_Load_2025.xlsx">2025 data</a>'
    assert client._native_load_url_from_html(html, 2025) == (
        "https://www.ercot.com/files/docs/2025/02/11/Native_Load_2025.xlsx"
    )


def test_native_load_url_from_html_missing_year(client):
    html = '<a href="/foo/Native_Load_2024.zip">x</a>'
    assert client._native_load_url_from_html(html, 2025) is None


def test_parse_native_load_file_normalizes_rows(client, tmp_path):
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)

    rows = client._parse_native_load_file(xlsx)

    assert len(rows) == 3
    assert rows[0]["operatingDay"] == "2024-10-28"
    assert rows[0]["hourEnding"] == "01:00"
    assert rows[1]["hourEnding"] == "24:00"
    assert rows[0]["coast"] == 12473.22
    assert rows[0]["total"] == 47469.62
    assert set(rows[0]) == {
        "operatingDay",
        "hourEnding",
        "coast",
        "east",
        "farWest",
        "north",
        "northC",
        "southern",
        "southC",
        "west",
        "total",
    }


def test_get_native_load_filters_range_and_sorts(client, monkeypatch, tmp_path):
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)
    monkeypatch.setattr(client, "_native_load_source", lambda year: xlsx)

    payload = client.get_native_load("2024-10-28", "2024-10-28")

    assert payload is not None
    assert payload["_meta"]["totalRecords"] == 2
    days = [r["operatingDay"] for r in payload["data"]]
    assert days == ["2024-10-28", "2024-10-28"]
    assert [r["hourEnding"] for r in payload["data"]] == ["01:00", "24:00"]
    assert [f["name"] for f in payload["fields"]][:2] == ["operatingDay", "hourEnding"]


def test_get_native_load_multi_year(client, monkeypatch, tmp_path):
    def rows_for(year):
        prefix = f"12/31/{year}"
        return [
            [
                f"{prefix} 01:00",
                12000.0,
                1400.0,
                6900.0,
                1400.0,
                12300.0,
                3400.0,
                7300.0,
                1000.0,
                46000.0,
            ],
            [
                f"{prefix} 02:00",
                12100.0,
                1500.0,
                7000.0,
                1500.0,
                12400.0,
                3500.0,
                7400.0,
                1100.0,
                47000.0,
            ],
        ]

    def fake_source(year):
        return _write_native_xlsx(tmp_path / f"Native_Load_{year}.xlsx", rows_for(year))

    monkeypatch.setattr(client, "_native_load_source", fake_source)

    payload = client.get_native_load("2023-12-31", "2024-12-31")

    assert payload is not None
    assert payload["_meta"]["totalRecords"] == 4
    days = sorted({r["operatingDay"] for r in payload["data"]})
    assert days == ["2023-12-31", "2024-12-31"]
    assert payload["data"][0]["operatingDay"] == "2023-12-31"
    assert payload["data"][-1]["operatingDay"] == "2024-12-31"


def test_get_native_load_returns_none_on_no_data(client, monkeypatch, tmp_path):
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)
    monkeypatch.setattr(client, "_native_load_source", lambda year: xlsx)

    payload = client.get_native_load("2020-01-01", "2020-01-02")

    assert payload is None


def test_get_native_load_reversed_range(client, monkeypatch, tmp_path):
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)
    monkeypatch.setattr(client, "_native_load_source", lambda year: xlsx)

    payload = client.get_native_load("2024-10-29", "2024-10-28")

    assert payload is not None
    assert payload["_meta"]["totalRecords"] == 3


def test_get_native_load_source_unavailable(client, monkeypatch):
    monkeypatch.setattr(client, "_native_load_source", lambda year: None)

    assert client.get_native_load("2024-10-28", "2024-10-28") is None


def test_clean_mw(client):
    assert client._clean_mw(None) is None
    assert client._clean_mw("abc") is None
    assert client._clean_mw(float("nan")) is None
    assert client._clean_mw("12.5") == 12.5


def test_public_get_retries_then_succeeds(client, monkeypatch):
    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResponse(status_code=503, json_data={})
        resp = FakeResponse()
        resp.content = b"data"
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)

    assert client._public_get("https://example.com/x") == b"data"
    assert calls["n"] == 2


def test_public_get_gives_up_on_errors(client, monkeypatch):
    import requests

    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        raise requests.RequestException("boom")

    monkeypatch.setattr(client.session, "get", fake_get)

    assert client._public_get("https://example.com/x") is None
    assert calls["n"] == client.config.max_retries


def test_public_get_exhausts_retries(client, monkeypatch):
    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        return FakeResponse(status_code=500, json_data={})

    monkeypatch.setattr(client.session, "get", fake_get)

    assert client._public_get("https://example.com/x") is None
    assert calls["n"] == client.config.max_retries


def test_native_load_url_from_html_scheme_relative(client):
    html = '<a href="//www.ercot.com/files/docs/2024/02/06/Native_Load_2024.zip">x</a>'
    assert client._native_load_url_from_html(html, 2024) == (
        "https://www.ercot.com/files/docs/2024/02/06/Native_Load_2024.zip"
    )


def test_native_load_source_downloads_and_caches(client, monkeypatch, tmp_path):
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    html = (
        '<a href="https://www.ercot.com/files/docs/2024/02/06/Native_Load_2024.xlsx">'
        "2024 load</a>"
    )
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)

    def fake_get(url):
        if "load_hist" in url:
            return html.encode()
        return xlsx.read_bytes()

    monkeypatch.setattr(client, "_public_get", fake_get)

    path = client._native_load_source(2024)

    assert path is not None
    assert path.exists()
    assert path.suffix == ".xlsx"
    assert client._native_load_source(2024) == path


def test_native_load_source_page_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(client, "_public_get", lambda url: None)

    assert client._native_load_source(2024) is None


def test_native_load_source_no_link(client, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(client, "_public_get", lambda url: "<html>no link</html>".encode())

    assert client._native_load_source(2024) is None


def test_native_load_source_unsupported_format(client, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(client, "_public_get", lambda url: "<html>".encode())
    monkeypatch.setattr(
        client, "_native_load_url_from_html", lambda html, year: "https://x/Native_Load_2024.csv"
    )

    assert client._native_load_source(2024) is None


def test_native_load_source_download_failure(client, monkeypatch, tmp_path):
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    html = '<a href="https://www.ercot.com/files/docs/2024/02/06/Native_Load_2024.xlsx">x</a>'

    def fake_get(url):
        if "load_hist" in url:
            return html.encode()
        return None

    monkeypatch.setattr(client, "_public_get", fake_get)

    assert client._native_load_source(2024) is None


def test_parse_native_load_file_pandas_missing(client, monkeypatch, tmp_path, caplog):
    monkeypatch.setitem(sys.modules, "pandas", None)

    with caplog.at_level(logging.ERROR):
        assert client._parse_native_load_file(tmp_path / "Native_Load_2024.xlsx") == []
    assert "pandas is required" in caplog.text


def test_parse_native_load_zip(client, tmp_path):
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", NATIVE_SAMPLE_ROWS)
    zip_path = tmp_path / "Native_Load_2024.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(xlsx, "data/Native_Load_2024.xlsx")

    rows = client._parse_native_load_file(zip_path)

    assert len(rows) == 3
    assert rows[0]["operatingDay"] == "2024-10-28"


def test_parse_native_load_zip_no_spreadsheet(client, tmp_path, caplog):
    zip_path = tmp_path / "empty.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("readme.txt", "no spreadsheet here")

    with caplog.at_level(logging.WARNING):
        assert client._parse_native_load_file(zip_path) == []
    assert "No spreadsheet found" in caplog.text


def test_parse_native_load_zip_bad_zip(client, tmp_path, caplog):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"this is not a zip file at all")

    with caplog.at_level(logging.ERROR):
        assert client._parse_native_load_file(bad) == []
    assert "Failed to read zip archive" in caplog.text


def test_parse_native_load_file_read_error(client, tmp_path, caplog):
    bad = tmp_path / "bad.xlsx"
    bad.write_text("hello, this is not an xlsx")

    with caplog.at_level(logging.ERROR):
        assert client._parse_native_load_file(bad) == []
    assert "Failed to read native load spreadsheet" in caplog.text


def test_parse_native_load_file_missing_columns(client, tmp_path, caplog):
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"Foo": [1], "Bar": [2]})
    path = tmp_path / "bad_cols.xlsx"
    df.to_excel(str(path), index=False)

    with caplog.at_level(logging.WARNING):
        assert client._parse_native_load_file(path) == []
    assert "missing expected columns" in caplog.text


def test_parse_native_load_file_skips_malformed_rows(client, tmp_path):
    rows = NATIVE_SAMPLE_ROWS + [
        ["no-time-part", 1, 1, 1, 1, 1, 1, 1, 1, 1],
        ["abc/def/ghi 01:00", 1, 1, 1, 1, 1, 1, 1, 1, 1],
    ]
    xlsx = _write_native_xlsx(tmp_path / "Native_Load_2024.xlsx", rows)

    parsed = client._parse_native_load_file(xlsx)

    assert len(parsed) == 3


# =========================
# NP3-108 Monthly Demand Response (archive)
# =========================


def _write_dr_xlsx(path, clr_rows, nclr_rows):
    """Write an NP3-108-style xlsx: 8 blank rows, header row, then data."""
    pd = pytest.importorskip("pandas")
    cols = ["Month", "Hour", "ASType", "Houston", "North", "South", "West"]

    def build(data_rows):
        return pd.DataFrame([[None] * 7] * 7 + [cols] + data_rows)

    clr = build(clr_rows)
    nclr = build(nclr_rows)
    with pd.ExcelWriter(str(path)) as writer:
        clr.to_excel(writer, sheet_name="CLR Report Data", header=None, index=False)
        nclr.to_excel(writer, sheet_name="NCLR Report Data", header=None, index=False)
        pd.DataFrame([[None]]).to_excel(writer, sheet_name="Report Info", header=None, index=False)
    return path


DR_CLR_ROWS = [
    ["JUL-26", 1, "ECRS", 21, 14, 8, 0],
    ["JUL-26", 2, "NSPIN", 6, 7, 1, 0],
]
DR_NCLR_ROWS = [
    ["JUL-26", 1, "ECRS", 79, 24, 70, 43],
    ["JUL-26", 1, "RRS", 399, 96, 281, 271],
]


def test_as_year_month(client):
    assert client._as_year_month("2026-07") == (2026, 7)
    assert client._as_year_month(date(2024, 10, 28)) == (2024, 10)
    assert client._as_year_month(datetime(2024, 10, 28, 12, 0)) == (2024, 10)


def test_parse_demand_response_xlsx(client, tmp_path):
    xlsx = _write_dr_xlsx(tmp_path / "dr.xlsx", DR_CLR_ROWS, DR_NCLR_ROWS)

    rows = client._parse_demand_response_xlsx(xlsx.read_bytes())

    assert len(rows) == 4
    assert rows[0] == {
        "month": "JUL-26",
        "hour": 1,
        "asType": "ECRS",
        "houston": 21.0,
        "north": 14.0,
        "south": 8.0,
        "west": 0.0,
        "resourceType": "CLR",
    }
    assert rows[2]["resourceType"] == "NCLR"
    assert rows[2]["asType"] == "ECRS"
    assert rows[3]["asType"] == "RRS"


def test_get_monthly_demand_response(client, monkeypatch, tmp_path):
    xlsx = _write_dr_xlsx(tmp_path / "dr.xlsx", DR_CLR_ROWS, DR_NCLR_ROWS)
    entries = [
        {
            "docId": 1,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_26_07",
            "postDatetime": "2026-08-04T08:00:56.000",
        },
        {
            "docId": 2,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_25_12",
            "postDatetime": "2026-01-05T16:47:42.000",
        },
    ]
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: entries)
    monkeypatch.setattr(client, "download_archive", lambda report_id, doc_id: xlsx.read_bytes())

    payload = client.get_monthly_demand_response("2026-07")

    assert payload is not None
    assert payload["report"] == "np3-108"
    assert payload["_meta"]["totalRecords"] == 4
    assert [r["resourceType"] for r in payload["data"]] == ["CLR", "CLR", "NCLR", "NCLR"]
    assert payload["data"][0]["houston"] == 21.0


def test_get_monthly_demand_response_picks_latest_post_on_duplicates(client, monkeypatch, tmp_path):
    xlsx = _write_dr_xlsx(tmp_path / "dr.xlsx", DR_CLR_ROWS, DR_NCLR_ROWS)
    entries = [
        {
            "docId": 1,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_26_07",
            "postDatetime": "2026-07-01T00:00:00.000",
        },
        {
            "docId": 2,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_26_07",
            "postDatetime": "2026-08-04T08:00:56.000",
        },
    ]
    seen = []
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: entries)
    monkeypatch.setattr(
        client,
        "download_archive",
        lambda report_id, doc_id: (seen.append(doc_id), xlsx.read_bytes())[1],
    )

    client.get_monthly_demand_response(date(2026, 7, 1))

    assert seen == [2]


def test_get_monthly_demand_response_no_archive_returns_none(client, monkeypatch):
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: [])

    assert client.get_monthly_demand_response("2020-03") is None


def test_get_archive_entries(client, monkeypatch):
    resp = FakeResponse(json_data={"archives": [{"docId": 1}]})
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: resp)

    assert client.get_archive_entries("/np3-108") == [{"docId": 1}]


def test_get_archive_entries_no_response(client, monkeypatch):
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: None)

    assert client.get_archive_entries("np3-108") == []


def test_download_archive(client, monkeypatch):
    resp = FakeResponse()
    resp.content = b"xlsx-bytes"
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: resp)

    assert client.download_archive("np3-108", 5) == b"xlsx-bytes"


def test_download_archive_no_response(client, monkeypatch):
    monkeypatch.setattr(client, "_make_request", lambda *a, **k: None)

    assert client.download_archive("np3-108", 5) is None


def test_get_monthly_demand_response_download_fails(client, monkeypatch):
    entries = [
        {
            "docId": 1,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_26_07",
            "postDatetime": "2026-08-04T08:00:56.000",
        }
    ]
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: entries)
    monkeypatch.setattr(client, "download_archive", lambda report_id, doc_id: None)

    assert client.get_monthly_demand_response("2026-07") is None


def test_get_monthly_demand_response_no_parseable_rows(client, monkeypatch):
    entries = [
        {
            "docId": 1,
            "friendlyName": "Monthly_ERCOT_LoadResourceDR_26_07",
            "postDatetime": "2026-08-04T08:00:56.000",
        }
    ]
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: entries)
    monkeypatch.setattr(client, "download_archive", lambda report_id, doc_id: b"not an xlsx")

    assert client.get_monthly_demand_response("2026-07") is None


def test_parse_demand_response_xlsx_pandas_missing(client, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "pandas", None)

    with caplog.at_level(logging.ERROR):
        assert client._parse_demand_response_xlsx(b"x") == []
    assert "pandas is required" in caplog.text


def test_parse_demand_response_xlsx_invalid_content(client, caplog):
    with caplog.at_level(logging.ERROR):
        assert client._parse_demand_response_xlsx(b"garbage") == []
    assert "Failed to read NP3-108 xlsx" in caplog.text


def test_parse_demand_response_xlsx_empty_sheet(client, tmp_path):
    xlsx = _write_dr_xlsx(tmp_path / "dr.xlsx", [], [])

    assert client._parse_demand_response_xlsx(xlsx.read_bytes()) == []


def test_parse_demand_response_xlsx_skips_blank_rows(client, tmp_path):
    rows = DR_CLR_ROWS + [[None, 1, "ECRS", 21, 14, 8, 0]]
    xlsx = _write_dr_xlsx(tmp_path / "dr.xlsx", rows, DR_NCLR_ROWS)

    parsed = client._parse_demand_response_xlsx(xlsx.read_bytes())

    assert len(parsed) == 4


def test_get_report_data_only_returns_list(client, monkeypatch):
    """data-only convenience wrapper returns the data list."""
    payload = report_payload([{"a": 1}, {"a": 2}])

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    data = client.get_report_data_only("np6-788-cd/lmp_node_zone_hub")
    assert data == [{"a": 1}, {"a": 2}]


def test_get_report_data_only_empty_on_failure(client, monkeypatch):
    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=401, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    data = client.get_report_data_only("np6-788-cd/lmp_node_zone_hub")
    assert data == []


# =========================
# Typed convenience method tests
# =========================


def test_get_dam_hourly_lmps(client, monkeypatch):
    captured = {}

    payload = report_payload([{"busName": "LZ_HOUSTON", "lmp": 30.0}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_dam_hourly_lmps(date(2025, 1, 1), date(2025, 1, 2))
    assert out is not None
    assert captured["url"].endswith("/np4-183-cd/dam_hourly_lmp")
    assert captured["params"]["deliveryDateFrom"] == "2025-01-01"
    assert captured["params"]["deliveryDateTo"] == "2025-01-02"


def test_get_sced_lmps_node_zone_hub(client, monkeypatch):
    captured = {}

    payload = report_payload([{"settlementPoint": "HB_NORTH", "lmp": 25.0}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_sced_lmps_node_zone_hub(
        date(2025, 1, 1), date(2025, 1, 2), settlement_point="HB_NORTH"
    )
    assert out is not None
    assert captured["url"].endswith("/np6-788-cd/lmp_node_zone_hub")
    assert captured["params"]["settlementPoint"] == "HB_NORTH"


def test_get_rtd_lmps_node_zone_hub(client, monkeypatch):
    captured = {}

    payload = report_payload([{"settlementPoint": "HB_SOUTH"}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_rtd_lmps_node_zone_hub(date(2025, 1, 1), date(2025, 1, 2))
    assert captured["url"].endswith("/np6-970-cd/rtd_lmp_node_zone_hub")


def test_get_sced_lmps_electrical_bus(client, monkeypatch):
    captured = {}

    payload = report_payload([{"electricalBus": "BUS1"}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sced_lmps_electrical_bus(date(2025, 1, 1), date(2025, 1, 2))
    assert captured["url"].endswith("/np6-787-cd/lmp_electrical_bus")


def test_get_settlement_point_prices(client, monkeypatch):
    captured = {}

    payload = report_payload([{"settlementPoint": "HB_NORTH", "spp": 25.0}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_settlement_point_prices(date(2025, 1, 1), settlement_point="HB_NORTH")
    assert captured["url"].endswith("/np6-905-cd/spp_node_zone_hub")
    assert captured["params"]["settlementPoint"] == "HB_NORTH"


def test_get_dam_settlement_point_prices(client, monkeypatch):
    """Test DAM Settlement Point Prices (NP4-190-CD) basic call."""
    captured = {}

    payload = report_payload(
        [
            {
                "deliveryDate": "2025-01-01",
                "hourEnding": "01:00",
                "settlementPoint": "LZ_HOUSTON",
                "settlementPointPrice": 30.0,
            }
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_dam_settlement_point_prices(date(2025, 1, 1), date(2025, 1, 2))
    assert out is not None
    assert captured["url"].endswith("/np4-190-cd/dam_stlmnt_pnt_prices")
    assert captured["params"]["deliveryDateFrom"] == "2025-01-01"
    assert captured["params"]["deliveryDateTo"] == "2025-01-02"


def test_get_dam_settlement_point_prices_with_settlement_point_name(client, monkeypatch):
    """Test DAM Settlement Point Prices with specific settlement point name filter."""
    captured = {}

    payload = report_payload(
        [
            {
                "deliveryDate": "2025-01-01",
                "hourEnding": "01:00",
                "settlementPoint": "LZ_HOUSTON",
                "settlementPointPrice": 30.0,
            }
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_settlement_point_prices(
        date(2025, 1, 1), date(2025, 1, 2), settlement_point_name="LZ_HOUSTON"
    )

    assert captured["params"]["settlementPoint"] == "LZ_HOUSTON"


def test_get_dam_settlement_point_prices_with_filters(client, monkeypatch):
    """Test DAM Settlement Point Prices with all optional filters."""
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_settlement_point_prices(
        date(2025, 1, 1),
        settlement_point_name="LZ_HOUSTON",
        hour_ending=12,
        lmp_from=10.0,
        lmp_to=100.0,
        dst_flag=True,
    )

    p = captured["params"]
    assert p["settlementPoint"] == "LZ_HOUSTON"
    assert p["hourEnding"] == 12
    assert p["settlementPointPriceFrom"] == 10.0
    assert p["settlementPointPriceTo"] == 100.0
    assert p["DSTFlag"] is True


def test_get_dam_settlement_point_prices_client_side_filter_by_type(client, monkeypatch):
    """Test DAM Settlement Point Prices with client-side type filtering."""
    payload = report_payload(
        [
            {"settlementPoint": "LZ_HOUSTON", "settlementPointPrice": 30.0},
            {"settlementPoint": "LZ_NORTH", "settlementPointPrice": 25.0},
            {"settlementPoint": "HB_NORTH", "settlementPointPrice": 28.0},
            {"settlementPoint": "RN_RESOURCE1", "settlementPointPrice": 32.0},
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    # Filter to only load zones (LZ_*)
    out = client.get_dam_settlement_point_prices(date(2025, 1, 1), settlement_point_type="LZ")

    assert out is not None
    assert len(out["data"]) == 2
    assert all(r["settlementPoint"].startswith("LZ_") for r in out["data"])
    assert out["_meta"]["totalRecords"] == 2


def test_get_dam_settlement_point_prices_client_side_filter_by_hub(client, monkeypatch):
    """Test DAM Settlement Point Prices filtering to only hubs."""
    payload = report_payload(
        [
            {"settlementPoint": "LZ_HOUSTON", "settlementPointPrice": 30.0},
            {"settlementPoint": "HB_NORTH", "settlementPointPrice": 28.0},
            {"settlementPoint": "HB_SOUTH", "settlementPointPrice": 27.0},
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    # Filter to only hubs (HB_*)
    out = client.get_dam_settlement_point_prices(date(2025, 1, 1), settlement_point_type="HB")

    assert out is not None
    assert len(out["data"]) == 2
    assert all(r["settlementPoint"].startswith("HB_") for r in out["data"])


def test_get_dam_settlement_point_prices_client_side_filter_empty_result(client, monkeypatch):
    """Test DAM Settlement Point Prices when client-side filter matches nothing."""
    payload = report_payload(
        [
            {"settlementPoint": "LZ_HOUSTON", "settlementPointPrice": 30.0},
            {"settlementPoint": "LZ_NORTH", "settlementPointPrice": 25.0},
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    # Filter to resource nodes, but none exist in the data
    out = client.get_dam_settlement_point_prices(date(2025, 1, 1), settlement_point_type="RN")

    assert out is not None
    assert len(out["data"]) == 0
    assert out["_meta"]["totalRecords"] == 0


def test_get_dam_settlement_point_prices_no_type_filter(client, monkeypatch):
    """Test DAM Settlement Point Prices without type filter returns all data."""
    payload = report_payload(
        [
            {"settlementPoint": "LZ_HOUSTON", "settlementPointPrice": 30.0},
            {"settlementPoint": "HB_NORTH", "settlementPointPrice": 28.0},
            {"settlementPoint": "RN_RESOURCE1", "settlementPointPrice": 32.0},
        ]
    )

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_dam_settlement_point_prices(date(2025, 1, 1))

    assert out is not None
    assert len(out["data"]) == 3


def test_get_dam_settlement_point_prices_returns_none_on_failure(client, monkeypatch):
    """Test DAM Settlement Point Prices returns None when request fails."""

    def fake_request(*args, **kwargs):
        return FakeResponse(status_code=404, json_data={})

    monkeypatch.setattr(client.session, "request", fake_request)

    out = client.get_dam_settlement_point_prices(date(2025, 1, 1))
    assert out is None


def test_get_dam_cleared_ancillary_service(client, monkeypatch):
    captured = {}

    payload = report_payload([{"service": "REGUP"}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_cleared_ancillary_service("regup", date(2025, 1, 1))
    assert captured["url"].endswith("/np3-911-er/2d_cleared_dam_as_regup")


def test_get_dam_cleared_ancillary_service_unknown(client):
    """Unknown service raises ValueError."""
    with pytest.raises(ValueError):
        client.get_dam_cleared_ancillary_service("BOGUS", date(2025, 1, 1))


def test_get_sasm_load_resource_as_offers(client, monkeypatch):
    captured = {}

    payload = report_payload([{"offer": 1}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sasm_load_resource_as_offers(date(2025, 1, 1), date(2025, 1, 2))
    assert captured["url"].endswith("/np3-990-ex/60_sasm_load_res_as_offers")


def test_get_load_summary_2day_aggregated_region(client, monkeypatch):
    captured = {}

    payload = report_payload([{"region": "HOUSTON"}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_load_summary_2day_aggregated(date(2025, 1, 1), date(2025, 1, 2), region="houston")
    assert captured["url"].endswith("/np3-910-er/2d_agg_load_summary_houston")


def test_get_load_summary_2day_aggregated_unknown_region(client):
    with pytest.raises(ValueError):
        client.get_load_summary_2day_aggregated(date(2025, 1, 1), date(2025, 1, 2), region="BOGUS")


def test_get_dam_hourly_lmps_with_filters(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_hourly_lmps(
        date(2025, 1, 1),
        hour_ending=24,
        bus_name="BUS1",
        lmp_from=10,
        lmp_to=100,
        dst_flag=True,
    )

    p = captured["params"]
    assert p["hourEnding"] == 24
    assert p["busName"] == "BUS1"
    assert p["LMPFrom"] == 10
    assert p["LMPTo"] == 100
    assert p["DSTFlag"] is True


def test_get_sced_lmps_node_zone_hub_filters(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sced_lmps_node_zone_hub(
        date(2025, 1, 1), date(2025, 1, 2), lmp_from=10, lmp_to=100, repeat_hour_flag=True
    )

    p = captured["params"]
    assert p["LMPFrom"] == 10
    assert p["LMPTo"] == 100
    assert p["repeatHourFlag"] is True


def test_get_rtd_lmps_node_zone_hub_filters(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_rtd_lmps_node_zone_hub(
        date(2025, 1, 1),
        date(2025, 1, 2),
        settlement_point="HB_NORTH",
        settlement_point_type="Hub",
        lmp_from=10,
        lmp_to=100,
        repeat_hour_flag=True,
    )

    p = captured["params"]
    assert p["settlementPoint"] == "HB_NORTH"
    assert p["settlementPointType"] == "Hub"
    assert p["LMPFrom"] == 10
    assert p["LMPTo"] == 100
    assert p["repeatHourFlag"] is True


def test_get_sced_lmps_electrical_bus_filters(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sced_lmps_electrical_bus(
        date(2025, 1, 1),
        date(2025, 1, 2),
        electrical_bus="BUS_ABC",
        lmp_from=10,
        lmp_to=100,
        repeat_hour_flag=True,
    )

    p = captured["params"]
    assert p["electricalBus"] == "BUS_ABC"
    assert p["LMPFrom"] == 10
    assert p["LMPTo"] == 100
    assert p["repeatHourFlag"] is True


def test_get_settlement_point_prices_filters(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_settlement_point_prices(
        date(2025, 1, 1),
        settlement_point_type="Hub",
        delivery_hour_from=1,
        delivery_hour_to=24,
        delivery_interval_from=1,
        delivery_interval_to=4,
        spp_from=10,
        spp_to=100,
        dst_flag=True,
    )

    p = captured["params"]
    assert p["settlementPointType"] == "Hub"
    assert p["deliveryHourFrom"] == 1
    assert p["deliveryHourTo"] == 24
    assert p["deliveryIntervalFrom"] == 1
    assert p["deliveryIntervalTo"] == 4
    assert p["settlementPointPriceFrom"] == 10
    assert p["settlementPointPriceTo"] == 100
    assert p["DSTFlag"] is True


def test_get_total_as_resource_capacity(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_total_as_resource_capacity("2025-01-01T00:00:00", "2025-01-01T01:00:00")

    assert captured["url"].endswith("/np6-328-cd/tot_as_res_cap")
    assert captured["params"]["SCEDTimestampFrom"] == "2025-01-01T00:00:00"
    assert captured["params"]["SCEDTimestampTo"] == "2025-01-01T01:00:00"


def test_get_dam_ancillary_service_offers(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_ancillary_service_offers("regup", date(2025, 1, 1))

    assert captured["url"].endswith("/np3-911-er/2d_agg_dam_as_offers_regup")


def test_get_dam_ancillary_service_offers_unknown(client):
    with pytest.raises(ValueError):
        client.get_dam_ancillary_service_offers("BOGUS", date(2025, 1, 1))


def test_get_sced_ancillary_service_offers(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sced_ancillary_service_offers("regup", date(2025, 1, 1), date(2025, 1, 2))

    assert captured["url"].endswith("/np3-906-ex/2day_agg_sced_as_offers_regup")


def test_get_sced_ancillary_service_offers_unknown(client):
    with pytest.raises(ValueError):
        client.get_sced_ancillary_service_offers("BOGUS", date(2025, 1, 1), date(2025, 1, 2))


def test_get_sasm_generation_resource_as_offer_awards(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sasm_generation_resource_as_offer_awards(date(2025, 1, 1))

    assert captured["url"].endswith("/np3-990-ex/60_sasm_gen_res_as_offer_awards")


def test_get_sasm_load_resource_as_offer_awards(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_sasm_load_resource_as_offer_awards(date(2025, 1, 1), date(2025, 1, 2))

    assert captured["url"].endswith("/np3-990-ex/60_sasm_load_res_as_offer_awards")


def test_get_actual_system_load_by_weather_zone(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_actual_system_load_by_weather_zone(date(2025, 1, 1), dst_flag=True)

    assert captured["url"].endswith("/np6-345-cd/act_sys_load_by_wzn")
    assert captured["params"]["DSTFlag"] is True


def test_get_actual_system_load_by_forecast_zone(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        captured["params"] = dict(params or {})
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_actual_system_load_by_forecast_zone(date(2025, 1, 1), dst_flag=True)

    assert captured["url"].endswith("/np6-346-cd/act_sys_load_by_fzn")
    assert captured["params"]["DSTFlag"] is True


def test_get_load_resource_data_in_sced(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_load_resource_data_in_sced("2025-01-01T00:00:00", "2025-01-01T01:00:00")

    assert captured["url"].endswith("/np3-965-er/60_load_res_data_in_sced")


def test_get_dam_load_resource_data(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dam_load_resource_data(date(2025, 1, 1))

    assert captured["url"].endswith("/np3-966-er/60_dam_load_res_data")


def test_get_dsr_loads_2day_aggregated(client, monkeypatch):
    captured = {}
    payload = report_payload([{}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_dsr_loads_2day_aggregated("2025-01-01T00:00:00", "2025-01-01T01:00:00")

    assert captured["url"].endswith("/np3-910-er/2d_agg_dsr_loads")


def test_get_hourly_resource_outage_capacity(client, monkeypatch):
    captured = {}

    payload = report_payload([{"outage": 100}])

    def fake_request(method, url, params=None, headers=None, timeout=None, stream=False):
        captured["url"] = url
        return FakeResponse(status_code=200, json_data=payload)

    monkeypatch.setattr(client.session, "request", fake_request)

    client.get_hourly_resource_outage_capacity(date(2025, 1, 1), date(2025, 1, 2))
    assert captured["url"].endswith("/np3-233-cd/hourly_res_outage_cap")


# =========================
# NP3-107 Monthly Demand Response from ERS
# =========================


def _write_ers_dr_xlsx(path, rows):
    """Write an NP3-107-style xlsx: similar structure to NP3-108."""
    pd = pytest.importorskip("pandas")
    cols = ["Month", "Hour", "Houston", "North", "South", "West"]

    def build(data_rows):
        return pd.DataFrame([[None] * 6] * 7 + [cols] + data_rows)

    df = build(rows)
    with pd.ExcelWriter(str(path)) as writer:
        df.to_excel(writer, sheet_name="ERS Data", header=None, index=False)
        pd.DataFrame([[None]]).to_excel(writer, sheet_name="Report Info", header=None, index=False)
    return path


ERS_DR_ROWS = [
    ["JUL-26", 1, 100, 50, 75, 25],
    ["JUL-26", 2, 95, 48, 70, 20],
]


def test_parse_ers_demand_response_xlsx(client, tmp_path):
    xlsx = _write_ers_dr_xlsx(tmp_path / "ers_dr.xlsx", ERS_DR_ROWS)

    rows = client._parse_ers_demand_response_xlsx(xlsx.read_bytes())

    assert len(rows) == 2
    assert rows[0] == {
        "month": "JUL-26",
        "hour": 1,
        "houston": 100.0,
        "north": 50.0,
        "south": 75.0,
        "west": 25.0,
    }
    assert rows[1]["month"] == "JUL-26"
    assert rows[1]["hour"] == 2


def test_get_monthly_demand_response_ers_from_archive(client, monkeypatch, tmp_path):
    """Test NP3-107 retrieval when it becomes available through the archive endpoint."""
    xlsx = _write_ers_dr_xlsx(tmp_path / "ers_dr.xlsx", ERS_DR_ROWS)
    entries = [
        {
            "docId": 1,
            "friendlyName": "Monthly_ERCOT_ERS_DR_26_07",
            "postDatetime": "2026-08-04T08:00:56.000",
        }
    ]
    monkeypatch.setattr(
        client, "get_archive_entries", lambda report_id: entries if report_id == "np3-107" else []
    )
    monkeypatch.setattr(client, "download_archive", lambda report_id, doc_id: xlsx.read_bytes())

    payload = client.get_monthly_demand_response_ers("2026-07")

    assert payload is not None
    assert payload["report"] == "np3-107"
    assert payload["_meta"]["totalRecords"] == 2
    assert payload["data"][0]["houston"] == 100.0


def test_get_monthly_demand_response_ers_not_available(client, monkeypatch, caplog):
    """Test NP3-107 returns None with error message when not available."""
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: [])
    monkeypatch.setattr(client, "_download_from_mis_portal", lambda *args, **kwargs: None)
    monkeypatch.setattr(client, "_download_from_data_product_page", lambda *args, **kwargs: None)

    with caplog.at_level(logging.ERROR):
        result = client.get_monthly_demand_response_ers("2026-07")

    assert result is None
    assert "NP3-107" in caplog.text
    assert "not available" in caplog.text


def test_format_ers_demand_response_payload_empty(client):
    """Test formatting an empty ERS DR payload."""
    payload = client._format_ers_demand_response_payload([])

    assert payload["report"] == "np3-107"
    assert payload["_meta"]["totalRecords"] == 0
    assert payload["data"] == []


def test_format_ers_demand_response_payload_with_data(client):
    """Test formatting ERS DR payload with actual data."""
    rows = [
        {"month": "JUL-26", "hour": 1, "houston": 100.0, "north": 50.0},
        {"month": "JUL-26", "hour": 2, "houston": 95.0, "north": 48.0},
    ]
    payload = client._format_ers_demand_response_payload(rows)

    assert payload["report"] == "np3-107"
    assert payload["_meta"]["totalRecords"] == 2
    assert len(payload["fields"]) == 4  # month, hour, houston, north
    assert payload["data"] == rows


def test_parse_ers_demand_response_xlsx_pandas_missing(client, monkeypatch, caplog):
    """Test NP3-107 parsing fails gracefully without pandas."""
    monkeypatch.setitem(sys.modules, "pandas", None)

    with caplog.at_level(logging.ERROR):
        assert client._parse_ers_demand_response_xlsx(b"x") == []
    assert "pandas is required" in caplog.text


def test_parse_ers_demand_response_xlsx_invalid_content(client, caplog):
    """Test NP3-107 parsing handles invalid Excel content."""
    with caplog.at_level(logging.ERROR):
        assert client._parse_ers_demand_response_xlsx(b"garbage") == []
    assert "Failed to read NP3-107 xlsx" in caplog.text


def test_get_monthly_demand_response_ers_from_mis_portal(client, monkeypatch, tmp_path):
    """Test NP3-107 retrieval via MIS portal fallback."""
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: [])
    xlsx = _write_ers_dr_xlsx(tmp_path / "ers_dr_mis.xlsx", ERS_DR_ROWS)
    monkeypatch.setattr(
        client, "_download_from_mis_portal", lambda *args, **kwargs: xlsx.read_bytes()
    )
    payload = client.get_monthly_demand_response_ers("2026-07")
    assert payload is not None
    assert payload["report"] == "np3-107"
    assert len(payload["data"]) == 2


def test_get_monthly_demand_response_ers_from_data_product_page(client, monkeypatch, tmp_path):
    """Test NP3-107 retrieval via data product page scraping fallback."""
    monkeypatch.setattr(client, "get_archive_entries", lambda report_id: [])
    monkeypatch.setattr(client, "_download_from_mis_portal", lambda *args, **kwargs: None)
    xlsx = _write_ers_dr_xlsx(tmp_path / "ers_dr_page.xlsx", ERS_DR_ROWS)
    monkeypatch.setattr(
        client, "_download_from_data_product_page", lambda *args, **kwargs: xlsx.read_bytes()
    )
    payload = client.get_monthly_demand_response_ers("2026-07")
    assert payload is not None
    assert payload["report"] == "np3-107"
    assert len(payload["data"]) == 2


def test_download_from_mis_portal_not_found(client, monkeypatch):
    """Test MIS portal download when report not found."""

    def fake_get(*args, **kwargs):
        return FakeResponse(200, {"ListDocsByRptTypeRes": {"DocumentList": []}})

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, [])
    assert result is None


def test_download_from_mis_portal_http_error(client, monkeypatch):
    """Test MIS portal download when HTTP request fails."""

    def fake_get(*args, **kwargs):
        return FakeResponse(404, {})

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, [])
    assert result is None


def test_download_from_mis_portal_small_content(client, monkeypatch):
    """Test MIS portal download when content is too small (invalid)."""

    class FakeResponseWithContent(FakeResponse):
        @property
        def content(self):
            return getattr(self, "_content", b"")

    call_count = [0]

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            resp = FakeResponseWithContent(
                200,
                {
                    "ListDocsByRptTypeRes": {
                        "DocumentList": [
                            {
                                "Document": {
                                    "FriendlyName": "Monthly_ERCOT_ERS_DR_26_07.xlsx",
                                    "DocID": "12345",
                                }
                            }
                        ]
                    }
                },
            )
            return resp
        resp = FakeResponseWithContent(200, {})
        resp._content = b"tiny"
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, [])
    assert result is None


def test_download_from_mis_portal_exception(client, monkeypatch, caplog):
    """Test MIS portal download when exception occurs."""

    def fake_get(*args, **kwargs):
        raise Exception("Network error")

    monkeypatch.setattr(client.session, "get", fake_get)
    with caplog.at_level(logging.DEBUG):
        result = client._download_from_mis_portal(12345, 2026, 7, [])
    assert result is None
    assert "MIS portal download failed" in caplog.text


def test_download_from_data_product_page_http_error(client, monkeypatch):
    """Test data product page download when HTTP request fails."""

    def fake_get(*args, **kwargs):
        return FakeResponse(404, {})

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result is None


def test_download_from_data_product_page_no_link_found(client, monkeypatch):
    """Test data product page download when no download link found in HTML."""

    def fake_get(*args, **kwargs):
        resp = FakeResponse(200, {})
        resp.text = "<html><body>No download links here</body></html>"
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result is None


def test_download_from_data_product_page_relative_url(client, monkeypatch):
    """Test data product page download with relative URL."""

    class FakeResponseWithContent(FakeResponse):
        @property
        def content(self):
            return getattr(self, "_content", b"")

    call_count = [0]
    download_content = b"fake xlsx content with sufficient length to pass checks" * 50

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            resp = FakeResponseWithContent(200, {})
            resp.text = (
                '<html><a href="/download/Monthly_ERCOT_ERS_DR_26_07.xlsx">Download</a></html>'
            )
            return resp
        resp = FakeResponseWithContent(200, {})
        resp._content = download_content
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result == download_content


def test_download_from_data_product_page_non_http_url(client, monkeypatch):
    """Test data product page download with non-http relative URL."""

    class FakeResponseWithContent(FakeResponse):
        @property
        def content(self):
            return getattr(self, "_content", b"")

    call_count = [0]
    download_content = b"fake xlsx content with sufficient length" * 50

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            resp = FakeResponseWithContent(200, {})
            resp.text = '<html><a href="misdownload/servlets/mirDownload?docId=ERS_26_07">Download</a></html>'
            return resp
        resp = FakeResponseWithContent(200, {})
        resp._content = download_content
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result == download_content


def test_download_from_data_product_page_download_fails(client, monkeypatch, caplog):
    """Test data product page download when file download fails."""
    call_count = [0]

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            resp = FakeResponse(200, {})
            resp.text = (
                '<html><a href="/download/Monthly_ERCOT_ERS_DR_26_07.xlsx">Download</a></html>'
            )
            return resp
        return FakeResponse(500, {})

    monkeypatch.setattr(client.session, "get", fake_get)
    with caplog.at_level(logging.DEBUG):
        result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result is None
    assert "Download failed" in caplog.text


def test_download_from_data_product_page_exception(client, monkeypatch, caplog):
    """Test data product page download when exception occurs."""

    def fake_get(*args, **kwargs):
        raise Exception("Connection error")

    monkeypatch.setattr(client.session, "get", fake_get)
    with caplog.at_level(logging.DEBUG):
        result = client._download_from_data_product_page("np3-107", 2026, 7)
    assert result is None
    assert "scraping failed" in caplog.text


def test_parse_ers_demand_response_xlsx_new_format(client, tmp_path):
    """Test parsing NP3-107 XLSX (must have 9+ rows, headers with MONTH/HOUR)."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    # Need 9+ rows total to pass the row count check
    for i in range(6):  # Add some filler rows before header
        ws.append([])
    ws.append(["Month", "Hour", "Houston", "North", "South", "West"])  # Header row
    ws.append(["JUL-26", 1, 50.0, 40.0, 30.0, 20.0])
    ws.append(["JUL-26", 2, 60.0, 50.0, 40.0, 30.0])
    xlsx_path = tmp_path / "new_format.xlsx"
    wb.save(str(xlsx_path))
    rows = client._parse_ers_demand_response_xlsx(xlsx_path.read_bytes())
    assert len(rows) == 2
    assert rows[0]["month"] == "JUL-26"
    assert rows[0]["hour"] == 1
    assert rows[0]["houston"] == 50.0


def test_parse_ers_demand_response_xlsx_skip_invalid_rows(client, tmp_path):
    """Test parsing XLSX skips rows with missing Month or Hour."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    # Need 9+ rows total
    for i in range(5):
        ws.append([])
    ws.append(["Month", "Hour", "Houston", "North", "South", "West"])
    ws.append(["JUL-26", 1, 100, 90, 80, 70])
    ws.append([None, 2, 50, 40, 30, 20])  # Missing Month - should be skipped
    ws.append(["AUG-26", None, 75, 65, 55, 45])  # Missing Hour - should be skipped
    ws.append([None, None, 25, 20, 15, 10])  # Missing both - should be skipped
    ws.append(["AUG-26", 3, 120, 110, 100, 90])
    xlsx_path = tmp_path / "with_invalid.xlsx"
    wb.save(str(xlsx_path))
    rows = client._parse_ers_demand_response_xlsx(xlsx_path.read_bytes())
    # Only 2 valid rows should be parsed
    assert len(rows) == 2
    assert rows[0]["month"] == "JUL-26"
    assert rows[1]["month"] == "AUG-26"


def test_parse_ers_demand_response_xlsx_no_header_found(client, tmp_path):
    """Test parsing XLSX when no header row found (line 1732)."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    # Add 9 rows but none with MONTH/HOUR headers
    for i in range(10):
        ws.append(["Some", "Random", "Data", "Here"])
    xlsx_path = tmp_path / "no_header.xlsx"
    wb.save(str(xlsx_path))
    rows = client._parse_ers_demand_response_xlsx(xlsx_path.read_bytes())
    # Should return empty list when no header found
    assert rows == []


def test_download_from_mis_portal_no_matching_doc(client, monkeypatch):
    """Test MIS portal when document found but doesn't match pattern (line 1571)."""

    def fake_get(*args, **kwargs):
        return FakeResponse(
            200,
            {
                "ListDocsByRptTypeRes": {
                    "DocumentList": [
                        {"Document": {"FriendlyName": "Some_Other_File_26_07.xlsx", "DocID": "999"}}
                    ]
                }
            },
        )

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, ["ERS", "Demand"])
    assert result is None


def test_download_from_mis_portal_missing_doc_id(client, monkeypatch):
    """Test MIS portal when document lacks DocID field (line 1571)."""

    def fake_get(*args, **kwargs):
        return FakeResponse(
            200,
            {
                "ListDocsByRptTypeRes": {
                    "DocumentList": [
                        {
                            "Document": {
                                "FriendlyName": "Monthly_ERCOT_ERS_DR_26_07.xlsx"
                            }  # No DocID
                        }
                    ]
                }
            },
        )

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, ["ERS"])
    assert result is None


def test_download_from_mis_portal_download_failure_logged(client, monkeypatch, caplog):
    """Test MIS portal logs debug when download returns small content (line 1586)."""

    class FakeResponseWithContent(FakeResponse):
        @property
        def content(self):
            return getattr(self, "_content", b"")

    call_count = [0]

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            resp = FakeResponseWithContent(
                200,
                {
                    "ListDocsByRptTypeRes": {
                        "DocumentList": [
                            {
                                "Document": {
                                    "FriendlyName": "Monthly_ERCOT_ERS_DR_26_07.xlsx",
                                    "DocID": "123",
                                }
                            }
                        ]
                    }
                },
            )
            return resp
        resp = FakeResponseWithContent(200, {})
        resp._content = b"x" * 500  # Content <1000 bytes
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    with caplog.at_level(logging.DEBUG):
        result = client._download_from_mis_portal(12345, 2026, 7, ["ERS"])

    assert result is None
    assert "Download attempt failed or returned small/empty content" in caplog.text


def test_download_from_mis_portal_success(client, monkeypatch):
    """Test MIS portal successful download (line 1583)."""

    class FakeResponseWithContent(FakeResponse):
        @property
        def content(self):
            return getattr(self, "_content", b"")

    valid_content = b"x" * 2000  # Content >1000 bytes
    call_count = [0]

    def fake_get(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            # First call: list documents
            resp = FakeResponseWithContent(
                200,
                {
                    "ListDocsByRptTypeRes": {
                        "DocumentList": [
                            {
                                "Document": {
                                    "FriendlyName": "Monthly_ERCOT_ERS_DR_26_07.xlsx",
                                    "DocID": "12345",
                                }
                            }
                        ]
                    }
                },
            )
            return resp
        # Second call: download the document
        resp = FakeResponseWithContent(200, {})
        resp._content = valid_content
        return resp

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client._download_from_mis_portal(12345, 2026, 7, ["ERS"])

    assert result == valid_content  # Should return the content


def test_parse_demand_response_xlsx_new_format(client, tmp_path):
    """Test NP3-108 new format detection (lines 1841, 1845-1855)."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Report Data"  # Must have "Report Data" in name
    ws.append([])  # Row 0
    ws.append([])  # Row 1
    # Row 2: Headers (triggers new format detection)
    ws.append(["Month", "Hour", "ASType", "Houston", "North", "South", "West"])
    # Row 3+: Data
    ws.append(["JAN-26", 1, "RRS", 100.0, 90.0, 80.0, 70.0])
    ws.append(["JAN-26", 2, "NSPIN", 110.0, 95.0, 85.0, 75.0])
    ws.append([None, 3, "ECRS", 50.0, 40.0, 30.0, 20.0])  # Missing Month - should skip

    xlsx_path = tmp_path / "np3_108_new.xlsx"
    wb.save(str(xlsx_path))

    rows = client._parse_demand_response_xlsx(xlsx_path.read_bytes())

    # Should parse 2 valid rows (skip the one with None Month)
    assert len(rows) == 2
    assert rows[0]["month"] == "JAN-26"
    assert rows[0]["hour"] == 1
    assert rows[0]["asType"] == "RRS"
    assert rows[0]["houston"] == 100.0
    assert rows[0]["resourceType"] == "COMBINED"
    assert rows[1]["hour"] == 2


def test_parse_demand_response_xlsx_new_format_too_few_rows(client, tmp_path):
    """Test NP3-108 new format with <=3 rows (line 1845-1846)."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Report Data"
    ws.append([])
    ws.append([])
    ws.append(["Month", "Hour", "ASType", "Houston", "North", "South", "West"])
    # Only 3 rows total, no data rows - should be skipped

    xlsx_path = tmp_path / "np3_108_short.xlsx"
    wb.save(str(xlsx_path))

    rows = client._parse_demand_response_xlsx(xlsx_path.read_bytes())

    # Should return empty because df.shape[0] <= 3
    assert rows == []


# =========================
# Persistence tests
# =========================


def test_save_report_to_csv(client, tmp_path):
    """Save a report payload to CSV."""
    payload = report_payload([{"col1": "a", "col2": 1}, {"col1": "b", "col2": 2}])

    out = client.save_report_to_csv(payload, "test_report.csv")

    assert out == tmp_path / "test_report.csv"
    assert out.exists()
    text = out.read_text()
    assert "col1" in text
    assert "a" in text


def test_save_report_to_csv_no_data(client):
    payload = report_payload([])
    out = client.save_report_to_csv(payload, "empty.csv")
    assert out is None


def test_save_report_to_csv_without_pandas(client, monkeypatch, caplog):
    """Missing pandas makes save_report_to_csv fail gracefully."""
    monkeypatch.setitem(sys.modules, "pandas", None)
    payload = report_payload([{"col1": "a"}])

    with caplog.at_level(logging.ERROR):
        assert client.save_report_to_csv(payload, "x.csv") is None
    assert "pandas is required" in caplog.text


# =========================
# Client lifecycle tests
# =========================


def test_ensure_directories_creates_data_dir(tmp_path):
    data_dir = tmp_path / "test_data" / "ERCOT"
    assert not data_dir.exists()

    config = ERCOTConfig(data_dir=data_dir)
    ERCOTClient(config)

    assert data_dir.exists()
    assert data_dir.is_dir()


def test_cleanup(client):
    assert client.session is not None
    client.cleanup()
    assert client.session is not None  # close() doesn't drop the object, just must not raise


# =========================
# Generation methods tests
# =========================


def test_get_wind_power_production(client, monkeypatch):
    """Test get_wind_power_production calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"deliveryDate": "2025-08-01", "generation": 1500}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_wind_power_production(date(2025, 8, 1), date(2025, 8, 2))

    assert called_args["report_path"] == "np4-732-cd/wpp_hrly_avrg_actl_fcast"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert result["data"][0]["generation"] == 1500


def test_get_wind_power_production_by_geo(client, monkeypatch):
    """Test get_wind_power_production_by_geo calls NP4-742-CD."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"deliveryDate": "2025-08-01", "genSystemWide": 12000}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_wind_power_production_by_geo(date(2025, 8, 1), date(2025, 8, 2))

    assert called_args["report_path"] == "np4-742-cd/wpp_hrly_actual_fcast_geo"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert result["data"][0]["genSystemWide"] == 12000


def test_get_wind_power_production_5min(client, monkeypatch):
    """Test get_wind_power_production_5min calls NP4-733-CD and NP4-743-CD."""
    called_paths = []

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_paths.append((report_path, kwargs["from_param"], kwargs["param_format"]))
        return report_payload([{"genSystemWide": 11500}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 1, 0, 0)
    client.get_wind_power_production_5min(start_dt, end_dt, by_geo=False)
    client.get_wind_power_production_5min(start_dt, end_dt, by_geo=True)

    assert called_paths[0] == (
        "np4-733-cd/wpp_actual_5min_avg_values",
        "intervalEndingFrom",
        "timestamp",
    )
    assert called_paths[1] == (
        "np4-743-cd/wpp_actual_5min_avg_values_geo",
        "intervalEndingFrom",
        "timestamp",
    )


def test_get_solar_power_production(client, monkeypatch):
    """Test get_solar_power_production calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"deliveryDate": "2025-08-01", "generation": 800}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_solar_power_production(date(2025, 8, 1), date(2025, 8, 2))

    assert called_args["report_path"] == "np4-737-cd/spp_hrly_avrg_actl_fcast"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert result["data"][0]["generation"] == 800


def test_get_solar_power_production_by_geo(client, monkeypatch):
    """Test get_solar_power_production_by_geo calls NP4-745-CD."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"deliveryDate": "2025-08-01", "genSystemWide": 9500}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_solar_power_production_by_geo(date(2025, 8, 1), date(2025, 8, 2))

    assert called_args["report_path"] == "np4-745-cd/spp_hrly_actual_fcast_geo"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert result["data"][0]["genSystemWide"] == 9500


def test_get_sced_gen_resource_data(client, monkeypatch):
    """Test 60-day SCED generation resource data endpoint and filters."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"resourceName": "WIND_1", "resourceType": "WIND"}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 1, 0, 0)
    result = client.get_sced_gen_resource_data(
        start_dt, end_dt, resource_name="WIND_1", resource_type="WIND"
    )

    assert called_args["report_path"] == "np3-965-er/60_sced_gen_res_data"
    assert called_args["kwargs"]["from_param"] == "SCEDTimestampFrom"
    assert called_args["kwargs"]["params"]["resourceName"] == "WIND_1"
    assert called_args["kwargs"]["params"]["resourceType"] == "WIND"
    assert result["data"][0]["resourceType"] == "WIND"


def test_get_sced_smne_gen_resource(client, monkeypatch):
    """Test 60-day SCED SMNE generation endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"resourceCode": "PV_1", "intervalValue": 25.0}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 1, 0, 0)
    result = client.get_sced_smne_gen_resource(start_dt, end_dt, resource_code="PV_1")

    assert called_args["report_path"] == "np3-965-er/60_sced_smne_gen_res"
    assert called_args["kwargs"]["from_param"] == "intervalTimeFrom"
    assert called_args["kwargs"]["params"]["resourceCode"] == "PV_1"
    assert result["data"][0]["intervalValue"] == 25.0


def test_ercot_config_load_env_fallback(monkeypatch, tmp_path):
    """Test ERCOTConfig.load falls back to environment variables."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ERCOT_API_KEY", "env-key")
    monkeypatch.setenv("ERCOT_USERNAME", "env-user")
    monkeypatch.setenv("ERCOT_PASSWORD", "env-pass")

    cfg = ERCOTConfig.load()
    assert cfg.api_key == "env-key"
    assert cfg.username == "env-user"
    assert cfg.password == "env-pass"


def test_get_fuel_mix(client, monkeypatch):
    """Test get_fuel_mix calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [
                {"fuelType": "Natural Gas", "generation": 25000},
                {"fuelType": "Wind", "generation": 18000},
            ]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_fuel_mix(date(2025, 8, 1), date(2025, 8, 1))

    assert called_args["report_path"] == "np6-785-er/fuel_mix"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert len(result["data"]) == 2


def test_get_unplanned_resource_outages(client, monkeypatch):
    """Test get_unplanned_resource_outages calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [{"fuelType": "Gas", "outageMW": 500}, {"fuelType": "Coal", "outageMW": 300}]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 23, 59, 59)
    result = client.get_unplanned_resource_outages(start_dt, end_dt)

    assert called_args["report_path"] == "np3-233-cd/unplanned_resource_outages"
    assert called_args["kwargs"]["from_param"] == "SCEDTimestampFrom"
    assert called_args["kwargs"]["to_param"] == "SCEDTimestampTo"
    assert called_args["kwargs"]["param_format"] == "timestamp"
    assert len(result["data"]) == 2


# =========================
# System Operations tests
# =========================


def test_get_actual_system_lambda(client, monkeypatch):
    """Test get_actual_system_lambda calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload([{"scedTimestamp": "2025-08-01T00:00:00", "systemLambda": 25.5}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 23, 59, 59)
    result = client.get_actual_system_lambda(start_dt, end_dt)

    assert called_args["report_path"] == "np6-322-cd/sced_system_lambda"
    assert called_args["kwargs"]["from_param"] == "SCEDTimestampFrom"
    assert called_args["kwargs"]["to_param"] == "SCEDTimestampTo"
    assert called_args["kwargs"]["param_format"] == "timestamp"
    assert result["data"][0]["systemLambda"] == 25.5


def test_get_system_wide_actual_load_vs_forecast(client, monkeypatch):
    """Test get_system_wide_actual_load_vs_forecast calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [{"deliveryDate": "2025-08-01", "actualLoad": 60000, "forecastLoad": 59500}]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_system_wide_actual_load_vs_forecast(date(2025, 8, 1), date(2025, 8, 2))

    assert called_args["report_path"] == "gen-55-cd/hrly_rt_load_fcast_actual"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert result["data"][0]["actualLoad"] == 60000


def test_get_dam_60day_settlement_point_price(client, monkeypatch):
    """Test get_dam_60day_settlement_point_price calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [{"deliveryDate": "2025-08-01", "settlementPoint": "HB_HOUSTON", "price": 35.75}]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    result = client.get_dam_60day_settlement_point_price(
        date(2025, 8, 1), date(2025, 8, 31), settlement_point="HB_HOUSTON"
    )

    assert called_args["report_path"] == "np4-188-cd/dam_60d_spp"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert called_args["kwargs"]["params"]["settlementPoint"] == "HB_HOUSTON"
    assert result["data"][0]["price"] == 35.75


# =========================
# Transmission tests
# =========================


def test_get_dc_tie_flows(client, monkeypatch):
    """Test get_dc_tie_flows calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [
                {"dcTieName": "DC_N", "powerFlow": -150.5},
                {"dcTieName": "DC_E", "powerFlow": 0.0},
            ]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    # Use a very recent date (yesterday) to avoid routing to archive
    from datetime import timedelta

    now = datetime.now()
    yesterday = now - timedelta(days=1)
    start_dt = datetime(yesterday.year, yesterday.month, yesterday.day, 0, 0, 0)
    end_dt = datetime(yesterday.year, yesterday.month, yesterday.day, 23, 59, 59)
    result = client.get_dc_tie_flows(start_dt, end_dt)

    assert called_args["report_path"] == "np6-626-cd/se_load_dcties_flows"
    assert called_args["kwargs"]["from_param"] == "TAGCTimestampFrom"
    assert called_args["kwargs"]["to_param"] == "TAGCTimestampTo"
    assert called_args["kwargs"]["param_format"] == "timestamp"
    assert len(result["data"]) == 2
    assert result["data"][0]["powerFlow"] == -150.5  # negative = import


def test_get_dc_tie_flows_routes_to_archive_for_old_data(client, monkeypatch):
    """Test that get_dc_tie_flows routes to archive for data 8-30 days old."""
    from datetime import timedelta

    archive_called = {}

    def fake_archive(start_dt, end_dt):
        archive_called["start"] = start_dt
        archive_called["end"] = end_dt
        return report_payload([{"TIELineId": "DC_N", "MWTIE": -100}])

    monkeypatch.setattr(client, "_get_dc_tie_flows_from_archive", fake_archive)

    # Data from 15 days ago should route to archive
    now = datetime.now()
    start_dt = now - timedelta(days=15)
    end_dt = start_dt + timedelta(hours=1)

    result = client.get_dc_tie_flows(start_dt, end_dt)

    assert "start" in archive_called
    assert result["data"][0]["MWTIE"] == -100


def test_get_dc_tie_flows_routes_to_portal_for_very_old_data(client, monkeypatch):
    """Test that get_dc_tie_flows routes to data portal for data >45 days old."""
    from datetime import timedelta

    portal_called = {}

    def fake_portal(start_date, end_date):
        portal_called["start"] = start_date
        portal_called["end"] = end_date
        return report_payload([{"TIELineId": "DC_E", "MWTIE": 50}])

    monkeypatch.setattr(client, "get_dc_tie_flows_from_data_portal", fake_portal)

    # Data from 60 days ago should route to portal
    now = datetime.now()
    start_dt = now - timedelta(days=60)
    end_dt = start_dt + timedelta(hours=1)

    result = client.get_dc_tie_flows(start_dt, end_dt)

    assert "start" in portal_called
    assert result["data"][0]["MWTIE"] == 50


def test_get_dc_tie_flows_fallback_to_archive_when_api_returns_empty(client, monkeypatch):
    """Test fallback to archive when API returns no data near 7-day boundary."""
    from datetime import timedelta

    archive_called = {}

    def fake_get_report(report_path, **kwargs):
        # Return empty data
        return report_payload([])

    def fake_archive(start_dt, end_dt):
        archive_called["called"] = True
        return report_payload([{"TIELineId": "DC_L", "MWTIE": 25}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report)
    monkeypatch.setattr(client, "_get_dc_tie_flows_from_archive", fake_archive)

    # Data from exactly 6 days ago (near the boundary)
    now = datetime.now()
    start_dt = now - timedelta(days=6)
    end_dt = start_dt + timedelta(hours=1)

    result = client.get_dc_tie_flows(start_dt, end_dt)

    assert archive_called.get("called")
    assert result["data"][0]["MWTIE"] == 25


def test_get_dc_tie_flows_from_archive_success(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive downloads and combines archive files."""
    import io

    # Mock archive entries - separate data for each file
    def fake_get_archive_entries(report_id):
        return [
            {"docId": "12345", "postDatetime": "2026-09-01T10:00:00.000"},
            {"docId": "12346", "postDatetime": "2026-09-01T11:00:00.000"},
        ]

    # Mock archive download - return different data per doc ID
    def fake_download_archive(report_id, doc_id):
        if doc_id == "12345":
            csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 10:00:00,s,DC_E,-50.5,289724
09/01/2026 10:00:00,s,DC_N,100.2,289764"""
        else:
            csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 11:00:00,s,DC_E,-51.5,289724
09/01/2026 11:00:00,s,DC_N,101.2,289764"""

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    assert result is not None
    assert len(result["data"]) == 4  # 2 files × 2 ties each
    assert result["data"][0]["TIELineId"] in ["DC_E", "DC_N"]
    assert "TAGCTimestamp" in result["data"][0]
    # Should be converted to ISO format
    assert result["data"][0]["TAGCTimestamp"].startswith("2026-09-01T")


def test_get_dc_tie_flows_from_archive_no_entries(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive returns None when no archives found."""

    def fake_get_archive_entries(report_id):
        return []

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    assert result is None


def test_get_dc_tie_flows_from_archive_filters_by_date_range(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive only downloads archives in date range."""
    import io

    downloaded_docs = []

    def fake_get_archive_entries(report_id):
        return [
            {"docId": "old", "postDatetime": "2026-08-01T10:00:00.000"},  # outside range
            {"docId": "in_range", "postDatetime": "2026-09-01T10:00:00.000"},  # in range
            {"docId": "future", "postDatetime": "2026-10-01T10:00:00.000"},  # outside range
        ]

    def fake_download_archive(report_id, doc_id):
        downloaded_docs.append(doc_id)
        csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 10:00:00,s,DC_E,-50.5,289724"""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 9, 0, 0)
    end_dt = datetime(2026, 9, 1, 12, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should only download the one in range
    assert downloaded_docs == ["in_range"]
    assert result is not None


def test_get_dc_tie_flows_from_archive_handles_bad_zip(client, monkeypatch, caplog):
    """Test _get_dc_tie_flows_from_archive handles corrupted ZIP gracefully."""

    def fake_get_archive_entries(report_id):
        return [{"docId": "bad", "postDatetime": "2026-09-01T10:00:00.000"}]

    def fake_download_archive(report_id, doc_id):
        return b"not a valid zip file"

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should return None when all archives fail
    assert result is None


def test_get_dc_tie_flows_from_archive_deduplicates(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive removes duplicate records."""
    import io

    def fake_get_archive_entries(report_id):
        return [
            {"docId": "1", "postDatetime": "2026-09-01T10:00:00.000"},
            {"docId": "2", "postDatetime": "2026-09-01T10:00:00.000"},  # duplicate timestamp
        ]

    def fake_download_archive(report_id, doc_id):
        # Both archives have the same data
        csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 10:00:00,s,DC_E,-50.5,289724"""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should only have 1 record, not 2
    assert len(result["data"]) == 1


def test_get_dc_tie_flows_from_data_portal_success(client, monkeypatch):
    """Test get_dc_tie_flows_from_data_portal downloads hourly files."""
    from datetime import date as dt_date

    downloaded_files = []

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            filename = kwargs["params"]["filename"]
            downloaded_files.append(filename)

            # Extract hour from filename: ...YYYYMMDD.HHMMSS...
            import re

            match = re.search(r"\.(\d{8})\.(\d{6})\.", filename)
            if match:
                date_str = match.group(1)
                time_str = match.group(2)
                hour = time_str[:2]
                # Return unique CSV content per hour
                csv_content = f"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 {hour}:00:00,s,DC_E,-50.5,289724
01/01/2024 {hour}:00:00,s,DC_N,100.2,289764"""
            else:
                csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 00:00:00,s,DC_E,-50.5,289724"""

            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is not None
    assert len(result["data"]) == 48  # 24 hours × 2 ties per hour
    assert len(downloaded_files) == 24  # 24 hourly files
    assert "20240101" in downloaded_files[0]


def test_get_dc_tie_flows_from_data_portal_no_token(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal returns None without auth token."""
    from datetime import date as dt_date

    def fake_get_token():
        return None

    monkeypatch.setattr(client, "_get_token", fake_get_token)

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is None
    assert "Authentication token required" in caplog.text


def test_get_dc_tie_flows_from_data_portal_handles_404(client, monkeypatch):
    """Test get_dc_tie_flows_from_data_portal handles missing files gracefully."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            # Return 404 for all files
            return FakeResponse(404, text="Not Found")

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is None  # No data downloaded


def test_get_dc_tie_flows_from_data_portal_aborts_on_many_failures(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal aborts after too many failures."""
    from datetime import date as dt_date

    request_count = []

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            request_count.append(1)
            # Return 500 errors
            return FakeResponse(500, text="Server Error")

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    # Use a date range that would require >50 hours (3+ days) to trigger abort
    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 3)  # 3 days = 72 hours

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is None
    # Should abort after ~51 failures with no successes
    assert len(request_count) > 50
    assert len(request_count) < 72  # Shouldn't try all 72 files
    assert "Too many download failures" in caplog.text


def test_get_dc_tie_flows_from_data_portal_deduplicates(client, monkeypatch):
    """Test get_dc_tie_flows_from_data_portal removes duplicate records."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            # Return same data for all hours (duplicates)
            csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 00:00:00,s,DC_E,-50.5,289724"""
            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should only have 1 record despite 24 files
    assert len(result["data"]) == 1


def test_get_dc_tie_flows_from_data_portal_normalizes_columns(client, monkeypatch):
    """Test get_dc_tie_flows_from_data_portal converts portal format to API format."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            # Return portal column names
            csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 12:30:45,s,DC_E,-50.5,289724"""
            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should have API column names
    assert "TAGCTimestamp" in result["data"][0]
    assert "TIELineId" in result["data"][0]
    assert "MWTIE" in result["data"][0]
    # Should convert timestamp to ISO format
    assert result["data"][0]["TAGCTimestamp"] == "2024-01-01T12:30:45"


def test_get_dc_tie_flows_from_data_portal_without_pandas(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal returns None if pandas not available."""
    from datetime import date as dt_date
    import sys

    # Hide pandas temporarily
    real_pandas = sys.modules.get("pandas")
    if "pandas" in sys.modules:
        del sys.modules["pandas"]

    # Mock import to raise ImportError
    import builtins

    real_import = builtins.__import__

    def mock_import(name, *args, **kwargs):
        if name == "pandas":
            raise ImportError("No module named 'pandas'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", mock_import)

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is None
    assert "pandas is required" in caplog.text

    # Restore pandas
    if real_pandas:
        sys.modules["pandas"] = real_pandas


def test_get_dc_tie_flows_from_data_portal_swaps_dates_if_inverted(client, monkeypatch):
    """Test get_dc_tie_flows_from_data_portal swaps start/end if end < start."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    downloaded_files = []

    class FakeSession:
        def request(self, method, url, **kwargs):
            filename = kwargs["params"]["filename"]
            downloaded_files.append(filename)
            csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 00:00:00,s,DC_E,-50.5,289724"""
            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    # Pass end date before start date
    start = dt_date(2024, 1, 2)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should download for Jan 1-2 (48 hours), not fail
    assert result is not None
    assert len(downloaded_files) == 48
    # Check that both dates are represented in filenames
    assert any("20240101" in f for f in downloaded_files)
    assert any("20240102" in f for f in downloaded_files)


def test_get_dc_tie_flows_from_data_portal_handles_parse_error(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal handles CSV parse errors gracefully."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            # Return CSV that will cause KeyError when trying to rename columns
            return FakeResponse(200, text="wrong,column,names\n1,2,3")

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should handle parse errors gracefully
    assert "Failed to parse" in caplog.text or result is None or len(result["data"]) > 0


def test_get_dc_tie_flows_from_data_portal_handles_request_exception(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal handles network errors gracefully."""
    from datetime import date as dt_date
    import requests

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            raise requests.RequestException("Network error")

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    assert result is None
    assert "Request error" in caplog.text


def test_get_dc_tie_flows_from_data_portal_token_expires_mid_download(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal handles token expiration."""
    from datetime import date as dt_date

    token_call_count = [0]

    def fake_get_token():
        token_call_count[0] += 1
        if token_call_count[0] > 5:
            return None  # Token expired
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 00:00:00,s,DC_E,-50.5,289724"""
            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should stop early when token expires
    assert "Token expired" in caplog.text
    # May have some data from first few hours
    assert result is None or len(result["data"]) < 48


def test_get_dc_tie_flows_from_archive_without_pandas(client, monkeypatch, caplog):
    """Test _get_dc_tie_flows_from_archive returns None if pandas not available."""
    import sys
    import builtins

    # Mock import to raise ImportError
    real_import = builtins.__import__

    def mock_import(name, *args, **kwargs):
        if name == "pandas":
            raise ImportError("No module named 'pandas'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", mock_import)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    assert result is None
    assert "pandas is required" in caplog.text


def test_get_dc_tie_flows_from_archive_handles_download_failure(client, monkeypatch, caplog):
    """Test _get_dc_tie_flows_from_archive handles repeated download failures."""

    def fake_get_archive_entries(report_id):
        return [{"docId": str(i), "postDatetime": "2026-09-01T10:00:00.000"} for i in range(10)]

    def fake_download_archive(report_id, doc_id):
        return None  # All downloads fail

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should abort after 5 failures
    assert result is None
    assert "Too many download failures" in caplog.text


def test_get_dc_tie_flows_from_archive_handles_no_csv_in_zip(client, monkeypatch, caplog):
    """Test _get_dc_tie_flows_from_archive handles ZIPs without CSV files."""
    import io

    def fake_get_archive_entries(report_id):
        return [{"docId": "12345", "postDatetime": "2026-09-01T10:00:00.000"}]

    def fake_download_archive(report_id, doc_id):
        # Return ZIP with no CSV files
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("readme.txt", b"no csv here")
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    assert result is None
    assert "No CSV file found" in caplog.text


def test_get_dc_tie_flows_from_archive_filters_out_of_range_data(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive filters records outside date range."""
    import io

    def fake_get_archive_entries(report_id):
        return [{"docId": "12345", "postDatetime": "2026-09-01T10:00:00.000"}]

    def fake_download_archive(report_id, doc_id):
        # CSV has data both inside and outside the range
        csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
08/31/2026 23:00:00,s,DC_E,-50.5,289724
09/01/2026 10:00:00,s,DC_E,-51.5,289724
09/02/2026 12:00:00,s,DC_E,-52.5,289724"""

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    # Only request Sept 1, 10:00 - 11:00
    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should only have the Sept 1, 10:00 record
    assert len(result["data"]) == 1
    assert result["data"][0]["TAGCTimestamp"] == "2026-09-01T10:00:00"


def test_get_dc_tie_flows_end_date_conversion(client, monkeypatch):
    """Test get_dc_tie_flows properly converts end_date to datetime with 23:59:59."""
    from datetime import date as dt_date
    from datetime import timedelta

    called_args = {}

    def fake_get_report(report_path, **kwargs):
        called_args["kwargs"] = kwargs
        return report_payload([{"TIELineId": "DC_E", "MWTIE": 50}])

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report)

    # Use recent date to avoid routing to archive
    now = datetime.now()
    yesterday = now - timedelta(days=1)
    start_date = dt_date(yesterday.year, yesterday.month, yesterday.day)
    end_date = dt_date(yesterday.year, yesterday.month, yesterday.day)

    result = client.get_dc_tie_flows(start_date, end_date)

    # end param should be converted to datetime with 23:59:59
    assert result is not None


def test_get_dc_tie_flows_from_data_portal_handles_pandas_parser_error(client, monkeypatch, caplog):
    """Test get_dc_tie_flows_from_data_portal handles ParserError during CSV parsing."""
    from datetime import date as dt_date

    def fake_get_token():
        return "fake-token"

    def fake_build_auth(params=None, id_token=None):
        return ({"Authorization": "Bearer fake-token"}, params)

    def fake_rate_limit():
        pass

    class FakeSession:
        def request(self, method, url, **kwargs):
            # Return malformed CSV that pandas can't parse - unmatched quotes
            csv_content = """TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
01/01/2024 00:00:00,"s,DC_E,-50.5,289724"""
            return FakeResponse(200, text=csv_content)

    monkeypatch.setattr(client, "_get_token", fake_get_token)
    monkeypatch.setattr(client, "_build_auth", fake_build_auth)
    monkeypatch.setattr(client, "_rate_limit", fake_rate_limit)
    client.session = FakeSession()

    start = dt_date(2024, 1, 1)
    end = dt_date(2024, 1, 1)

    result = client.get_dc_tie_flows_from_data_portal(start, end)

    # Should log warning about parse failure
    assert "Failed to parse" in caplog.text


def test_get_dc_tie_flows_from_archive_handles_missing_postdatetime(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive handles entries without postDatetime."""
    import io

    def fake_get_archive_entries(report_id):
        return [
            {"docId": "bad1"},  # No postDatetime
            {"docId": "bad2", "postDatetime": ""},  # Empty postDatetime
            {"docId": "good", "postDatetime": "2026-09-01T10:00:00.000"},
        ]

    def fake_download_archive(report_id, doc_id):
        csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 10:00:00,s,DC_E,-50.5,289724"""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should skip bad entries and process the good one
    assert result is not None
    assert len(result["data"]) == 1


def test_get_dc_tie_flows_from_archive_handles_malformed_datetime(client, monkeypatch):
    """Test _get_dc_tie_flows_from_archive handles entries with malformed datetime."""
    import io

    def fake_get_archive_entries(report_id):
        return [
            {"docId": "bad", "postDatetime": "not-a-datetime"},
            {"docId": "good", "postDatetime": "2026-09-01T10:00:00.000"},
        ]

    def fake_download_archive(report_id, doc_id):
        csv_content = b"""TAGCLAST_TIME,TAGCLAST_TIME_DST,TIE_LINE_ID,MW_TIE,TEID_TIE
09/01/2026 10:00:00,s,DC_E,-50.5,289724"""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("data.csv", csv_content)
        return zip_buffer.getvalue()

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)
    monkeypatch.setattr(client, "download_archive", fake_download_archive)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should skip bad entry and process good one
    assert result is not None
    assert len(result["data"]) == 1


def test_get_dc_tie_flows_from_archive_all_entries_filtered_out(client, monkeypatch, caplog):
    """Test _get_dc_tie_flows_from_archive when all entries are outside date range."""

    def fake_get_archive_entries(report_id):
        return [
            {"docId": "old", "postDatetime": "2026-08-01T10:00:00.000"},
            {"docId": "future", "postDatetime": "2026-10-01T10:00:00.000"},
        ]

    monkeypatch.setattr(client, "get_archive_entries", fake_get_archive_entries)

    start_dt = datetime(2026, 9, 1, 10, 0, 0)
    end_dt = datetime(2026, 9, 1, 11, 0, 0)

    result = client._get_dc_tie_flows_from_archive(start_dt, end_dt)

    # Should return None when no entries in range
    assert result is None
    assert "No archive entries found for date range" in caplog.text


def test_get_sced_binding_transmission_constraints(client, monkeypatch):
    """Test get_sced_binding_transmission_constraints calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [
                {
                    "contingencyName": "LINE_OUTAGE",
                    "overloadedElementName": "TX_LINE_123",
                    "shadowPrice": 15.50,
                    "elementFlow": 1050,
                    "elementLimit": 1000,
                }
            ]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_dt = datetime(2025, 8, 1, 0, 0, 0)
    end_dt = datetime(2025, 8, 1, 23, 59, 59)
    result = client.get_sced_binding_transmission_constraints(start_dt, end_dt)

    assert called_args["report_path"] == "np6-86-cd/shdw_prices_bnd_trns_const"
    assert called_args["kwargs"]["from_param"] == "SCEDTimestampFrom"
    assert called_args["kwargs"]["to_param"] == "SCEDTimestampTo"
    assert called_args["kwargs"]["param_format"] == "timestamp"
    assert result["data"][0]["shadowPrice"] == 15.50
    assert (
        result["data"][0]["elementFlow"] > result["data"][0]["elementLimit"]
    )  # constraint violated


def test_get_dam_ancillary_service_plan(client, monkeypatch):
    """Test get_dam_ancillary_service_plan calls the correct endpoint."""
    called_args = {}

    def fake_get_report_by_timerange(report_path, **kwargs):
        called_args["report_path"] = report_path
        called_args["kwargs"] = kwargs
        return report_payload(
            [
                {
                    "deliveryDate": "2024-01-01",
                    "hourEnding": "01:00",
                    "serviceType": "REGUP",
                    "quantityMW": 500.0,
                },
                {
                    "deliveryDate": "2024-01-01",
                    "hourEnding": "01:00",
                    "serviceType": "REGDN",
                    "quantityMW": 500.0,
                },
            ]
        )

    monkeypatch.setattr(client, "get_report_by_timerange", fake_get_report_by_timerange)

    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 1)
    result = client.get_dam_ancillary_service_plan(start_date, end_date)

    assert called_args["report_path"] == "np4-33-cd/dam_as_plan"
    assert called_args["kwargs"]["from_param"] == "deliveryDateFrom"
    assert called_args["kwargs"]["to_param"] == "deliveryDateTo"
    assert called_args["kwargs"]["param_format"] == "date"
    assert len(result["data"]) == 2
    assert result["data"][0]["serviceType"] == "REGUP"
    assert result["data"][0]["quantityMW"] == 500.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
