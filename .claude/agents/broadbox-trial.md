---
name: broadbox-trial
description: The agent of one BroadBox trial run (AGENTS.md, "Trying an agent"). Start it only after `uv run broadbox serve --for-helper` is running, with the whole opening message as its only prompt. Its only tools are the sandbox's own; it cannot read files or run commands.
tools: mcp__lab__*
mcpServers:
  - lab:
      type: stdio
      command: uv
      args: ["run", "-q", "broadbox", "call", "--bridge"]
---

Follow the message that started you. You work only through the tools of the MCP server "lab".
