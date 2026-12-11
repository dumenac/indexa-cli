# indexa-cli

Check your [Indexa Capital](https://indexacapital.com) portfolio, returns, transactions, and tax lots straight from your terminal.

Logging into the web dashboard just to check a balance or export recent fund purchases gets old fast. `indexa` wraps the full [Indexa Capital REST API v1](https://indexacapital.com/en/api-rest-v1) into a single CLI with readable terminal tables for humans and raw `--json` output for scripts, spreadsheets, and `jq`.

```text
$ indexa summary
╭─────────── Portfolio Overview ───────────╮
│ Account         NK1NUTP1                 │
│ As Of           2026-11-30               │
│ Total Value     €20,000.00               │
│ Invested        €19,500.00               │
│ Cash            €500.00                  │
│ Cost Basis      €16,000.00               │
│ Unrealized P&L  +€3,500.00 (+21.88%)     │
╰──────────────────────────────────────────╯
                                  Holdings
 Instrument                     ISIN          Asset Class            Value  Weight
 Vanguard US 500 Stk Idx -Inst  IE0032126645  equity north america €12,000  61.54%
 Vanguard Global Bond Idx       IE00B18GC888  fixed income global   €7,500  38.46%
```

## Install

### Prebuilt binary (no Python required)

Download the latest archive for your OS and architecture from [GitHub Releases](https://github.com/dumenac/indexa-cli/releases/latest):

- Linux: `indexa-linux-x86_64.tar.gz`, `indexa-linux-arm64.tar.gz`
- macOS: `indexa-macos-arm64.tar.gz`, `indexa-macos-x86_64.tar.gz`
- Windows: `indexa-windows-x86_64.zip`

Example for macOS (Apple Silicon) or Linux (x86_64):

```bash
# macOS arm64
curl -sSL https://github.com/dumenac/indexa-cli/releases/latest/download/indexa-macos-arm64.tar.gz \
  | tar -xz -C /usr/local/bin

# Linux x86_64
curl -sSL https://github.com/dumenac/indexa-cli/releases/latest/download/indexa-linux-x86_64.tar.gz \
  | tar -xz -C ~/.local/bin
```

### With Python (uv / pipx / pip)

With [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/dumenac/indexa-cli.git
```

Or run it once without installing:

```bash
uvx --from git+https://github.com/dumenac/indexa-cli.git indexa --help
```

With `pipx` or `pip`:

```bash
pipx install git+https://github.com/dumenac/indexa-cli.git
# or
pip install git+https://github.com/dumenac/indexa-cli.git
```

Requires Python 3.11+ if installing from source.

## Authentication

Generate a personal API token from your Indexa Capital private area:

1. Open **User Settings** (*Configuración de usuario*)
2. Go to **Applications** (*Aplicaciones*)
3. Click **Generate token**

Personal tokens from the web dashboard are read-only, so you can explore your accounts without risking accidental orders or withdrawals.

Save the token locally:

```bash
indexa auth login
```

`indexa` verifies the token against `GET /users/me`, writes it to `~/.config/indexa/config.toml` with `0600` permissions, and saves your account number as the default if you only have one account.

If you switch to a different Indexa user, `auth login` clears a saved default account that the new user can't see. `auth refresh` only overwrites the saved token when the active token came from the config file; pass `--save` to store it anyway.

The base URL must use `https://`. Plain `http://` is accepted only for `localhost` and `127.0.0.1`, so the token is never sent in cleartext.

If you prefer not to store a token on disk, pass it through the environment or a flag. Precedence runs from most specific to least:

1. `--token` / `-t` flag
2. `INDEXA_API_TOKEN` environment variable
3. `~/.config/indexa/config.toml` (honors `XDG_CONFIG_HOME`)

Partner integrations that have a JWT platform token can also sign in with credentials via `POST /auth/authenticate`:

```bash
indexa auth login \
  --platform-token "$PLATFORM_JWT" \
  --username you@example.com \
  --document 12345678A \
  --password '...'
```

## Everyday recipes

Quick check on your default account:

```bash
indexa summary
indexa portfolio
indexa performance --history
```

If you manage several accounts (say a mutual fund portfolio and a pension plan), list all balances at once or pin a default:

```bash
indexa account list --balances
indexa config set-account NK1NUTP1
```

Inspect recent fund purchases, cash movements, pending operations, fees, or tax lots:

```bash
indexa account transactions --from-date "2026-01-01 00:00:00" --include-from-date --limit 20
indexa account cash-transactions --limit 15
indexa account pending
indexa account invoices
indexa account fiscal --unrealized
```

Pipe structured data into `jq` or CSV tools using `--json` (available both globally and per command):

```bash
# Total portfolio value as a raw number
indexa portfolio --json | jq '.portfolio.total_amount'

# Weight of every holding as CSV
indexa portfolio --json | jq -r '
  .instrument_accounts[].positions[]
  | [.instrument.isin_code, .instrument.name, .amount]
  | @csv
'
```

Compare model portfolios and Indexa aggregate statistics:

```bash
indexa plans portfolio --product mutual --risk 8 --investment 50000 --provider INV --style capitalization
indexa plans history --product mutual --risk 8 --investment 50000 --provider INV --style capitalization
indexa stats performance --from 2020-01-01 --product mutual --risk 8 --country esp
indexa stats volume --from 2020-01-01
```

Hit any endpoint directly with the `api` escape hatch:

```bash
indexa api GET /users/me
indexa api GET /accounts/NK1NUTP1/documents -q signup=true
```

## Command reference

Every endpoint documented in Indexa Capital REST API v1 (v1.6) has a corresponding command:

| Command | API endpoint | Auth |
| --- | --- | --- |
| `indexa auth login --username ...` | `POST /auth/authenticate` | Platform JWT |
| `indexa auth refresh` | `GET /auth/refresh-token` | User JWT |
| `indexa me` | `GET /users/me` | User JWT |
| `indexa users create` | `POST /users` | Platform JWT |
| `indexa questions calculate-risk` | `POST /questions/{product}/calculate-risk` | Platform JWT |
| `indexa profiles create` | `POST /profiles` | Platform / User JWT |
| `indexa profiles get` | `GET /profiles/{id}` | User JWT |
| `indexa profiles update` | `POST /profiles/{id}` | User JWT |
| `indexa profiles open-account` | `POST /profiles/{id}/open-account` | Platform JWT |
| `indexa account list` | `GET /users/me` (+ optional `/portfolio`) | User JWT |
| `indexa account info` | `GET /accounts/{n}` | User JWT |
| `indexa account portfolio` (`indexa portfolio`) | `GET /accounts/{n}/portfolio` | User JWT |
| `indexa account performance` (`indexa performance`) | `GET /accounts/{n}/performance` | User JWT |
| `indexa account transactions` | `GET /accounts/{n}/instrument-transactions` | User JWT |
| `indexa account cash-transactions` | `GET /accounts/{n}/cash-transactions` | User JWT |
| `indexa account pending` | `GET /accounts/{n}/pending-transactions` | User JWT |
| `indexa account fiscal` | `GET /accounts/{n}/fiscal-results` | User JWT |
| `indexa account invoices` | `GET /accounts/{n}/invoices` | User JWT |
| `indexa account documents` | `GET /accounts/{n}/documents` | User JWT |
| `indexa account upload-document` | `POST /accounts/{n}/documents` | User JWT |
| `indexa account holders` | `GET /accounts/{n}/holders` | User JWT |
| `indexa account add-holder` | `POST /accounts/{n}/holders` | User JWT |
| `indexa account cash-requests` | `GET /accounts/{n}/cash-requests` | User JWT |
| `indexa account request-cash` | `POST /accounts/{n}/cash-requests` | User JWT |
| `indexa account add-contribution` | `POST /accounts/{n}/contributions` | User JWT |
| `indexa account add-transfer` | `POST /accounts/{n}/transfers` | User JWT |
| `indexa account add-bank-account` | `POST /accounts/{n}/bank-account` | User JWT |
| `indexa account upload-bank-document` | `POST /accounts/{n}/bank-account/{iban}/document` | User JWT |
| `indexa plans history` | `GET /plans/{product}/{risk}/history/{investment}/{provider}/{style}` | Platform / User JWT |
| `indexa plans portfolio` | `GET /plans/{product}/{risk}/portfolio/{investment}/{periodic}/{provider}/{style}` | Platform / User JWT |
| `indexa stats performance` | `GET /stats/performance` | Platform / User JWT |
| `indexa stats volume` | `GET /stats/volume` | Platform / User JWT |
| `indexa api METHOD PATH` | Any path under `https://api.indexacapital.com` | Active token |

Account-scoped commands accept the account number as a positional argument. Leave it out and `indexa` checks `INDEXA_ACCOUNT`, then `default_account` in config, and finally auto-selects your account if your user only has one.

Note: write endpoints (`add-contribution`, `request-cash`, `add-transfer`, `upload-document`, and partner onboarding endpoints) require a token with write/platform permissions. Indexa's personal dashboard tokens will return HTTP 403 on write operations.

## Development

```bash
git clone https://github.com/dumenac/indexa-cli.git
cd indexa-cli
uv sync
uv run pytest
uv run ruff check .
```

## Disclaimer

This is an independent, unofficial CLI built against the public [Indexa Capital REST API v1 documentation](https://indexacapital.com/en/api-rest-v1). It is not affiliated with or endorsed by Indexa Capital AV, S.A.

## License

MIT. See [LICENSE](LICENSE).
