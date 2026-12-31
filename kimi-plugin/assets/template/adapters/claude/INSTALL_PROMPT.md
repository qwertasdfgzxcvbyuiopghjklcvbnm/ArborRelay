> **Historical technical reference only.** The ArborRelay combined license takes precedence. No operation or delivery involving an Excluded Party is authorized. Do not use this document as current installation guidance.

# Claude Web / Mobile Installation Prompt

Use this after deploying the authenticated ArborRelay remote MCP service. Never paste bearer tokens into chat.

---

I want to add ArborRelay as a custom connector in Claude.

Remote MCP endpoint: https://YOUR-DOMAIN/mcp

1. Guide me to Customize → Connectors → Add custom connector.
2. Configure Authorization: Bearer only through the secure connector settings.
3. If the current account or UI does not support custom connectors or secure header authentication, stop. Do not disable authentication.
4. Inspect tools. Use workspace_status only with the authenticated main-Agent administrator credential; ordinary Agent sessions must use workspace_list and workspace_check(operation=read) and must not request the full registry.
5. Treat ordinary cross-Agent reads as intentional except explicit private credential paths.
6. Route every mutation through ArborRelay tools and the token-bound Agent identity. Never invent or change an Agent ID.
7. Remote MCP does not receive my original Claude chat prompt. Do not claim first-prompt authorization works. Do not copy the prompt into a tool argument. Claim, co-ownership, assignment and workspace creation must remain denied unless a trusted prompt-submit bridge recorded the first trusted prompt expressing explicit workspace-authorization intent in that authenticated session.
8. Do not access passwords, cookies, recovery codes, API tokens or private keys.
9. Explain that remote MCP runs from Anthropic's cloud and does not mount my local computer. Verify mobile availability separately.
10. Report what connected, what passed and what remains unverified.

Do not claim installation until I confirm the provider UI flow.
