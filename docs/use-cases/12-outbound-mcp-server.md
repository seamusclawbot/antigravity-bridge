> **[Open the full guide to mcp and integrations](../guides/mcp-and-integrations.md)**

# Outbound Stdio MCP Server for External Tools · UC12

**Prerequisites** — Google Antigravity, Python 3.10+, the installed bridge and a client supporting stdio MCP.

**Canonical Command**

```bash
agy-bridge mcp-serve --print-config
```

Inspect the executable path before copying configuration. Restrict tools to those the client needs and restart it. Check the advertised list before allowing any remote operation.

**Try Inside Antigravity** — Share only the relevant public example or sanitized result in a fresh chat and ask “Review these tool names for unnecessary permissions.” Check the answer against the original input before acting on it.

**[Video Walkthrough](https://youtu.be/2mnI0_eO3Pw)**
