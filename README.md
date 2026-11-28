# Futu/Futubull MCP Setup

This folder contains a local Futu OpenD install and a Python MCP wrapper for
read-only information enquiry.

## Layout

- `.venv/` - Python 3.12 virtual environment managed by local `uv`
- `bin/uv` - local `uv` binary
- `downloads/` - official Futu OpenD archive and download metadata
- `opend/` - extracted official Futu OpenD app
- `scripts/` - launch and health-check helpers
- `work/` - small inspection/setup utilities

## Current OpenD Version

- File: `Futu_OpenD_10.8.6808_Mac.tar.gz`
- Source: `https://softwaredownload.futunn.com/Futu_OpenD_10.8.6808_Mac.tar.gz`
- SHA-256: `945d9f240040eeccaeef67c0e66de7ba0484f5941265586b429e3e211dbe84a3`

## First Login

OpenD must be logged in before the MCP server can return market/account data.
Use the GUI helper from an active macOS desktop session:

```sh
~/vscode/futu-mcp/scripts/start-opend-gui.sh
```

After login, confirm the gateway is listening:

```sh
~/vscode/futu-mcp/scripts/check-opend.sh
```

## Run MCP Server

```sh
~/vscode/futu-mcp/scripts/run-mcp-readonly.sh
```

The script starts `futu-mcp-server` in stdio mode with trading tools disabled.

## Futu Skill Capabilities

Official Futu skills are installed in `~/.codex/skills` for agent-side routing
and formatting:

- News Search (`futu-news-search`) - Futu news, announcements, and research reports
- Stock News Digest (`futu-stock-digest`) - single-stock public-news digest
- Comment Sentiment (`futu-comment-sentiment`) - Futu community/feed sentiment snapshots
- Capital Anomaly Detection (`futu-capital-anomaly`) - capital-flow anomaly checks
- Derivatives Anomaly Detection (`futu-derivatives-anomaly`) - unusual options, CBBC/warrant, IV, and derivatives checks
- Technical Anomaly Detection (`futu-technical-anomaly`) - K-line pattern and indicator anomaly checks
- OpenAPI Skills (`futuapi`) - broader Futu OpenAPI workflow guidance
- OpenD Installation (`install-futu-opend`) - OpenD and SDK install/update workflow

The local MCP server exposes matching capability metadata and selected native
bridges:

- `get_futu_skill_capabilities`
- `search_futu_news`
- `get_futu_stock_feed`
- `get_financial_unusual`
- `get_derivative_unusual`
- `get_technical_unusual`
- `get_hsbc_wayfoong_gold_quote`

Search and sentiment tools return upstream Futu endpoint data for the agent to
format. The anomaly tools call OpenD directly through the Futu SDK. The
Wayfoong tool fetches HSBC Statement Gold quote data without requiring manual
web search.

## MCP Client Command

VS Code workspace config belongs in `.vscode/mcp.json` and uses the VS Code
`servers` schema:

```json
{
  "servers": {
    "futu": {
      "type": "stdio",
      "command": "~/vscode/futu-mcp/scripts/run-mcp-readonly.sh",
      "cwd": "~/vscode/futu-mcp"
    }
  }
}
```

For clients that use the common `mcpServers` schema from another machine:

```json
{
  "mcpServers": {
    "futu": {
      "command": "ssh",
      "args": [
        "your-mac-host",
        "~/vscode/futu-mcp/scripts/run-mcp-readonly.sh"
      ]
    }
  }
}
```

## Logs

The launcher and Python MCP server write logs under `~/logs`:

```sh
~/vscode/futu-mcp/scripts/show-mcp-logs.sh
```

## Portfolio Google Sheet

Primary dashboard URL is stored in the local generated config:

```text
~/vscode/futu-mcp/work/portfolio-google-sheet.json
```

Open it from this repo:

```sh
~/vscode/futu-mcp/scripts/open-portfolio-google-sheet.sh
```

Refresh the read-only portfolio reconciliation, append a row to the local
snapshot history, and generate a Google Sheets update payload:

```sh
~/vscode/futu-mcp/scripts/update-portfolio-google-sheet.py
```

The Google Sheet also includes the external HSBC Wayfoong Statement Gold holding
configured by `FUTU_PORTFOLIO_HSBC_MACE_QTY` (from .env). The updater fetches
the latest HSBC paper-gold bank-buy quote per mace and converts the holding to
USD using the HKD/USD rate implied by the Futu account asset rows. The default
cost basis is `FUTU_PORTFOLIO_HSBC_MACE_COST_HKD=<cost-hkd>`, so portfolio P/L
includes the MACE mark-to-market change. The purchase is emitted into Deals
using `FUTU_PORTFOLIO_HSBC_MACE_PURCHASE_DATE=<yyyy-mm-dd>`. Set
`FUTU_PORTFOLIO_HSBC_MACE_PRICE_HKD` to force a manual bank-buy price.

The sheet also tracks a manual external IBKR HKD cash balance through
`FUTU_PORTFOLIO_IBKR_CASH_HKD` (from .env). It appears as IBKR cash on
the Dashboard and is included in total cash and total assets.

The workbook tracks broker/order fees in the Fees tab using Futu
`order_fee_query` for filled orders in the reconciliation window. The slow
cashflow scan is disabled in the Google Sheet workflow.

By default the updater includes all active REAL Futu securities and crypto
accounts discovered from OpenD, including crypto cash accounts such as BTC. Set
`FUTU_ACCOUNT_IDS` to a comma-separated list to restrict the reconciliation, or
set `FUTU_PORTFOLIO_ALL_ACCOUNTS=0` to fall back to `FUTU_ACCOUNT_ID` only.

`scripts/update-portfolio-google-sheet.sh` remains as a compatibility launcher
for existing scheduled jobs and older notes.

To write the payload to the native Google Sheet from a shell script, copy the
example env file and fill in the Google auth values:

```sh
cp .env.example .env
chmod 600 .env
```

For a one-off manual run, paste a short-lived access token into `.env`:

```dotenv
GOOGLE_SHEETS_ACCESS_TOKEN=<oauth-access-token>
```

For scheduled runs, prefer the refresh-token flow in `.env`:

```dotenv
GOOGLE_SHEETS_ACCESS_TOKEN_CMD=~/vscode/futu-mcp/scripts/google-oauth-access-token.py
GOOGLE_OAUTH_CLIENT_ID=<client-id>
GOOGLE_OAUTH_CLIENT_SECRET=<client-secret>
GOOGLE_OAUTH_REFRESH_TOKEN=<refresh-token>
```

Without an access token or token command, the script stops before the cloud
write and leaves a structured payload at:

```text
~/vscode/futu-mcp/work/portfolio-google-sheets-batch.json
```

Normal refreshes use `FUTU_PORTFOLIO_SHEETS_EXPORT_MODE=latest`, which updates
current tabs plus only the newest snapshot-history row after the destination
sheet has been seeded. On a new or unseeded sheet, the first latest-mode apply
backfills the full Snapshot History tab and then returns to lightweight updates.
Use a full workbook rewrite when manually repairing the sheet layout:

```sh
FUTU_PORTFOLIO_SHEETS_EXPORT_MODE=full \
  ~/vscode/futu-mcp/scripts/update-portfolio-google-sheet.py
```

For regular scheduled refreshes, use the lower-cost wrapper. It keeps the
latest-row Sheets update mode, asks Futu only for the most recent 90 days of
orders/deals by default, and reads Google auth from `.env`:

```sh
~/vscode/futu-mcp/scripts/update-portfolio-google-sheet-scheduled.sh
```

Adjust the Futu history window if needed:

```sh
FUTU_PORTFOLIO_LOOKBACK_DAYS=30 \
  ~/vscode/futu-mcp/scripts/update-portfolio-google-sheet-scheduled.sh
```

A simple daily `launchd` job can call that wrapper. Keep OAuth secrets in
`.env`, not in the plist.
