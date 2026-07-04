#!/bin/sh
cat <<'JSON'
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
JSON
