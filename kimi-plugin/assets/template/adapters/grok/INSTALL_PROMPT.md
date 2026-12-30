# Grok Web / Mobile Installation Prompt

Use this after ArborRelay remote MCP is deployed and a dedicated Agent token is configured. Never paste the token into chat.

---

Help me connect ArborRelay as a custom MCP connector.

Endpoint: https://YOUR-DOMAIN/mcp

1. Guide me through grok.com/connectors → New Connector → Custom.
2. Configure Authorization: Bearer in the secure authentication field. If secure authentication is unavailable, stop.
3. Inspect tools. Use workspace_status only with the authenticated main-Agent administrator token; ordinary Agent sessions must use workspace_list and workspace_check(operation=read) and must not request the full registry.
4. Treat ordinary cross-Agent reads as intentional except explicit private credential paths.
5. Route all mutations through ArborRelay tools and the token-bound identity. Never invent an Agent ID.
6. Remote MCP does not receive my original Grok chat prompt. Do not claim workspace-authorization-intent prompt authorization works or copy prompt text into tool arguments. Claim, co-ownership, assignment and workspace creation must remain denied without a trusted prompt-submit bridge.
7. Do not read passwords, cookies, recovery codes, API tokens or private keys.
8. Verify iOS/Android connector availability separately and report limitations.
9. Report connected tools and tests passed; do not claim success until provider UI confirms it.

If a public endpoint is required, use a protected HTTPS tunnel. Do not expose a local port directly.
