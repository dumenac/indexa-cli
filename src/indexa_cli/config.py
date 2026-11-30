from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_BASE_URL = "https://api.indexacapital.com"
TOKEN_ENV_VAR = "INDEXA_API_TOKEN"
ACCOUNT_ENV_VAR = "INDEXA_ACCOUNT"
BASE_URL_ENV_VAR = "INDEXA_BASE_URL"


@dataclass
class Config:
    token: str | None = None
    default_account: str | None = None
    base_url: str = DEFAULT_BASE_URL


def config_path() -> Path:
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else Path.home() / ".config"
    return base / "indexa" / "config.toml"


def load_config(path: Path | None = None) -> Config:
    target = path or config_path()
    if not target.exists():
        return Config()
    with target.open("rb") as fh:
        raw = tomllib.load(fh)
    return Config(
        token=raw.get("token") or None,
        default_account=raw.get("default_account") or None,
        base_url=raw.get("base_url") or DEFAULT_BASE_URL,
    )


def save_config(cfg: Config, path: Path | None = None) -> Path:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []
    if cfg.token:
        lines.append(f"token = {json.dumps(cfg.token)}")
    if cfg.default_account:
        lines.append(f"default_account = {json.dumps(cfg.default_account)}")
    if cfg.base_url and cfg.base_url != DEFAULT_BASE_URL:
        lines.append(f"base_url = {json.dumps(cfg.base_url)}")

    content = ("\n".join(lines) + "\n") if lines else ""
    target.write_text(content, encoding="utf-8")
    # Restrict permissions since the file holds an API token.
    os.chmod(target, 0o600)
    return target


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
        return cli_base_url.rstrip("/")
    env_url = os.environ.get(BASE_URL_ENV_VAR)
    if env_url:
        return env_url.rstrip("/")
    return load_config(path).base_url.rstrip("/")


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
