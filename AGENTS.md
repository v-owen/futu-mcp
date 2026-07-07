# Futu MCP Server

This folder exposes Futubull/Futu information enquiry through a local MCP stdio
server on `your-mac-host`.

Dedicated Codex agent skill:

```text
~/.codex/skills/futu-portfolio-agent
```

Use `$futu-portfolio-agent` for read-only portfolio inspection, portfolio
reconciliation, Futu MCP troubleshooting, Obsidian portfolio-note updates, and
allocation decision support.

Installed Futu skill packs:

```text
~/.codex/skills/futu-news-search
~/.codex/skills/futu-stock-digest
~/.codex/skills/futu-comment-sentiment
~/.codex/skills/futu-capital-anomaly
~/.codex/skills/futu-derivatives-anomaly
~/.codex/skills/futu-technical-anomaly
~/.codex/skills/futuapi
~/.codex/skills/install-futu-opend
```

Use the official Futu skills for agent reasoning and formatting:

- News Search (`futu-news-search`): latest Futu news, announcements, and research reports.
- Stock News Digest (`futu-stock-digest`): single-stock public-news interpretation.
- Comment Sentiment (`futu-comment-sentiment`): Futu community/feed sentiment snapshots.
- Capital Anomaly Detection (`futu-capital-anomaly`): capital-flow anomaly checks.
- Derivatives Anomaly Detection (`futu-derivatives-anomaly`): unusual options, CBBC/warrant, IV, and derivatives checks.
- Technical Anomaly Detection (`futu-technical-anomaly`): K-line pattern and indicator anomaly checks.
- OpenAPI Skills (`futuapi`): broader Futu OpenAPI workflow guidance and API reference.
- OpenD Installation (`install-futu-opend`): OpenD and `futu-api` installation/update workflow.

The local MCP server also exposes a capability bridge through
`get_futu_skill_capabilities`, plus direct tools for selected Futu skill
backends:

- `search_futu_news`
- `get_futu_stock_feed`
- `get_financial_unusual`
- `get_derivative_unusual`
- `get_technical_unusual`
- `get_hsbc_wayfoong_gold_quote`

## Server

- Name: `futu`
- Transport: stdio
- Command on `your-mac-host`:

```sh
~/vscode/futu-mcp/scripts/run-mcp-readonly.sh
```

- Command from another machine with SSH access:

```sh
ssh your-mac-host ~/vscode/futu-mcp/scripts/run-mcp-readonly.sh
```

## Required Gateway

The MCP server talks to Futu OpenD on `127.0.0.1:11111`.

Check OpenD:

```sh
~/vscode/futu-mcp/scripts/check-opend.sh
```

Start OpenD GUI:

```sh
~/vscode/futu-mcp/scripts/start-opend-gui.sh
```

## Safety Defaults

`run-mcp-readonly.sh` disables active trading tools by default:

```sh
FUTU_ENABLE_TRADING=0
FUTU_TRADE_ENV=SIMULATE
```

Account/position enquiry tools remain enabled.

## Discovery

After connecting, use normal MCP discovery:

1. `initialize`
2. `notifications/initialized`
3. `tools/list`
4. `tools/call`

Useful tools include:

- `get_futu_skill_capabilities`
- `search_futu_news`
- `get_futu_stock_feed`
- `get_financial_unusual`
- `get_derivative_unusual`
- `get_technical_unusual`
- `get_hsbc_wayfoong_gold_quote`
- `get_current_time`
- `subscribe`
- `get_stock_quote`
- `get_market_snapshot`
- `get_history_kline`
- `get_market_state`
- `get_stock_basicinfo`
- `get_stock_list`
- `get_warrant`
- `get_acc_list`
- `get_fund_list`
- `get_asset_list`
- `get_position_list`

For quote data, subscribe first:

```json
{
  "name": "subscribe",
  "arguments": {
    "symbols": ["US.AAPL"],
    "sub_types": ["QUOTE"]
  }
}
```

Then call:

```json
{
  "name": "get_stock_quote",
  "arguments": {
    "symbols": ["US.AAPL"]
  }
}
```
