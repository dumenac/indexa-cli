from __future__ import annotations

import stat
from pathlib import Path

import pytest

from indexa_cli.config import (
    ACCOUNT_ENV_VAR,
    BASE_URL_ENV_VAR,
    DEFAULT_BASE_URL,
    TOKEN_ENV_VAR,
    Config,
    ConfigError,
    load_config,
    mask_token,
    normalize_base_url,
    resolve_account,
    resolve_base_url,
    resolve_token,
    save_config,
)


def test_save_and_load_config_sets_restrictive_permissions(tmp_path: Path) -> None:
    cfg_file = tmp_path / "indexa" / "config.toml"
    saved = save_config(
        Config(
            token="tok_secret_123456", default_account="NK1NUTP1", base_url="https://example.test"
        ),
        path=cfg_file,
    )
    assert saved == cfg_file
    assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600

    loaded = load_config(cfg_file)
    assert loaded.token == "tok_secret_123456"
    assert loaded.default_account == "NK1NUTP1"
    assert loaded.base_url == "https://example.test"


def test_load_missing_config_returns_defaults(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg == Config(token=None, default_account=None, base_url=DEFAULT_BASE_URL)


def test_token_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.toml"
    save_config(Config(token="file-token"), path=cfg_file)

    monkeypatch.delenv(TOKEN_ENV_VAR, raising=False)
    assert resolve_token(None, path=cfg_file) == ("file-token", f"file:{cfg_file}")

    monkeypatch.setenv(TOKEN_ENV_VAR, "env-token")
    assert resolve_token(None, path=cfg_file) == ("env-token", f"env:{TOKEN_ENV_VAR}")
    assert resolve_token("flag-token", path=cfg_file) == ("flag-token", "flag")


def test_account_and_base_url_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.toml"
    save_config(Config(default_account="ACC_FILE", base_url="https://file.test/"), path=cfg_file)

    monkeypatch.delenv(ACCOUNT_ENV_VAR, raising=False)
    monkeypatch.delenv(BASE_URL_ENV_VAR, raising=False)
    assert resolve_account(None, path=cfg_file) == "ACC_FILE"
    assert resolve_base_url(None, path=cfg_file) == "https://file.test"

    monkeypatch.setenv(ACCOUNT_ENV_VAR, "ACC_ENV")
    monkeypatch.setenv(BASE_URL_ENV_VAR, "https://env.test/")
    assert resolve_account(None, path=cfg_file) == "ACC_ENV"
    assert resolve_account("ACC_CLI", path=cfg_file) == "ACC_CLI"
    assert resolve_base_url(None, path=cfg_file) == "https://env.test"
    assert resolve_base_url("https://cli.test/", path=cfg_file) == "https://cli.test"


def test_mask_token() -> None:
    assert mask_token("short") == "*****"
    assert mask_token("eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9") == "eyJ0eX...NiJ9"


def test_save_config_writes_atomically_with_private_permissions(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('token = "old"\n', encoding="utf-8")
    cfg_file.chmod(0o644)

    save_config(Config(token="tok_new_123456"), path=cfg_file)

    assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600
    assert load_config(cfg_file).token == "tok_new_123456"
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_load_config_reports_invalid_toml(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text("token = abc\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_config(cfg_file)


def test_load_config_rejects_non_string_values(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text("base_url = 5\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="'base_url'.*quoted string"):
        load_config(cfg_file)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://api.indexacapital.com/", "https://api.indexacapital.com"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://127.0.0.1:5000/v1/", "http://127.0.0.1:5000/v1"),
    ],
)
def test_normalize_base_url_accepts_https_and_local_http(url: str, expected: str) -> None:
    assert normalize_base_url(url) == expected


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://api.indexacapital.com", "plain HTTP"),
        ("http://host:abc", "Invalid base URL"),
        ("api.indexacapital.com", "Invalid base URL"),
        ("ftp://api.indexacapital.com", "Invalid base URL"),
    ],
)
def test_normalize_base_url_rejects_unsafe_or_malformed(url: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        normalize_base_url(url)
