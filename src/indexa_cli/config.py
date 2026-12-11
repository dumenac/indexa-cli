from __future__ import annotations

import contextlib
import json
import os
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "https://api.indexacapital.com"
TOKEN_ENV_VAR = "INDEXA_API_TOKEN"
ACCOUNT_ENV_VAR = "INDEXA_ACCOUNT"
BASE_URL_ENV_VAR = "INDEXA_BASE_URL"

# Plain http:// is only allowed for local development servers.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class ConfigError(Exception):
    """The config file or a configured value can't be used."""


@dataclass
class Config:
    token: str | None = None
    default_account: str | None = None
    base_url: str = DEFAULT_BASE_URL


def config_path() -> Path:
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else Path.home() / ".config"
    return base / "indexa" / "config.toml"


def _optional_str(raw: dict[str, Any], key: str, target: Path) -> str | None:
    value = raw.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigError(f"'{key}' in {target} must be a quoted string.")
    return value


def load_config(path: Path | None = None) -> Config:
    target = path or config_path()
    try:
        with target.open("rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError:
        return Config()
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{target} is not valid TOML ({exc}). Fix or delete the file.") from exc
    except OSError as exc:
        raise ConfigError(f"Cannot read {target}: {exc.strerror or exc}") from exc
    return Config(
        token=_optional_str(raw, "token", target),
        default_account=_optional_str(raw, "default_account", target),
        base_url=_optional_str(raw, "base_url", target) or DEFAULT_BASE_URL,
    )


def save_config(cfg: Config, path: Path | None = None) -> Path:
    target = path or config_path()

    lines: list[str] = []
    if cfg.token:
        lines.append(f"token = {json.dumps(cfg.token)}")
    if cfg.default_account:
        lines.append(f"default_account = {json.dumps(cfg.default_account)}")
    if cfg.base_url and cfg.base_url != DEFAULT_BASE_URL:
        lines.append(f"base_url = {json.dumps(cfg.base_url)}")
    content = ("\n".join(lines) + "\n") if lines else ""

    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mkstemp creates the file as 0600, so the token is never readable by other
        # users, and os.replace swaps it in atomically so a crash can't truncate it.
        fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
    except OSError as exc:
        raise ConfigError(f"Cannot write {target}: {exc.strerror or exc}") from exc
    return target


def normalize_base_url(url: str) -> str:
    """Return the URL without a trailing slash, or raise ConfigError if it's unusable."""
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    try:
        parsed.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError as exc:
        raise ConfigError(f"Invalid base URL {url!r}: {exc}.") from exc
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ConfigError(f"Invalid base URL {url!r}: expected https://host[/path].")
    if parsed.scheme == "http" and parsed.hostname not in _LOCAL_HOSTS:
        raise ConfigError(
            f"Refusing to send the API token over plain HTTP to {parsed.hostname}. "
            "Use an https:// base URL."
        )
    return cleaned


def resolve_token(cli_token: str | None = None, path: Path | None = None) -> tuple[str | None, str]:
    """Return (token, source) following CLI flag > env var > config file precedence."""
    if cli_token:
        return cli_token, "flag"
    env_token = os.environ.get(TOKEN_ENV_VAR)
    if env_token:
        return env_token, f"env:{TOKEN_ENV_VAR}"
    cfg = load_config(path)
    if cfg.token:
        return cfg.token, f"file:{path or config_path()}"
    return None, "none"


def resolve_base_url(cli_base_url: str | None = None, path: Path | None = None) -> str:
    if cli_base_url:
        return normalize_base_url(cli_base_url)
    env_url = os.environ.get(BASE_URL_ENV_VAR)
    if env_url:
        return normalize_base_url(env_url)
    return normalize_base_url(load_config(path).base_url)


def resolve_account(cli_account: str | None = None, path: Path | None = None) -> str | None:
    if cli_account:
        return cli_account
    env_account = os.environ.get(ACCOUNT_ENV_VAR)
    if env_account:
        return env_account
    return load_config(path).default_account


def mask_token(token: str) -> str:
    if len(token) <= 10:
        return "*" * len(token)
    return f"{token[:6]}...{token[-4:]}"
