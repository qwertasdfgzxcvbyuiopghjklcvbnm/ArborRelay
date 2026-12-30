# Kimi Chat Installation Prompt

Use the latest Kimi Work desktop Plugin Builder to create and register a personal ArborRelay plugin. The remote MCP service must already be deployed at an HTTPS endpoint. Never paste credentials into a conversation.

---

/plugin-builder

Create a personal plugin named **ArborRelay Governance** using this remote MCP endpoint:

https://YOUR-DOMAIN/mcp

Requirements:

1. Discover the actual MCP tools and schemas from the endpoint. Do not invent tools.
2. Configure secure per-Agent authentication using the builder's supported OAuth or protected credential field. Never ask me to paste a token/client secret into chat, a Skill, a manifest or a repository file.
3. If secure authentication cannot be configured, stop. Do not disable server authentication.
4. Include a concise Skill: Agent-to-Agent reads are intentionally open across the ArborRelay root except private credential paths; writes, moves, downloads, recycle and restore are checked against the authenticated Agent's registered authority.
5. Never send an Agent ID as a tool argument. The server derives identity from the authenticated credential.
6. Never expose passwords, cookies, tokens, recovery codes, private keys or other credential material.
7. Explain that remote MCP does not receive the first trusted prompt in the original Kimi conversation that clearly expresses workspace-authorization intent (not necessarily the first chat message). Do not claim that ordinary remote self-claim or workspace creation can validate first-prompt authorization without a trusted host bridge.
8. Do not claim that local Kimi Code hooks, shell interception or filesystem-wide protection are active in Kimi Chat.
9. Validate the plugin and show its discovered tools. Register it in Personal, but wait for my confirmation before installing it.
10. After installation, verify availability in Kimi Chat web and mobile. Test status, list and read operations first; then test a denied write using a disposable workspace.

If the current Kimi surface cannot create, authenticate or install the plugin, explain the limitation and provide manual steps. Do not claim success without observing it.
