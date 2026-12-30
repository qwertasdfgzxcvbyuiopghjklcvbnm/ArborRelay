# Gemini Connected Apps Installation Prompt

Use this only for private engineering tests after the ArborRelay remote MCP service is deployed. Never paste OAuth client secrets into chat.

---

I want to connect my ArborRelay MCP app to Gemini Connected Apps.

MCP endpoint: https://YOUR-DOMAIN/mcp

1. Guide me through Google Connected Console / Gemini Connected Apps setup using OAuth Client Credentials only if the account supports it.
2. Enter Client ID and Client Secret only in Google's secure authentication UI. Never ask me to reveal the secret in chat, files or issues.
3. If preview, registration or the required OAuth option is unavailable, stop.
4. Inspect tools. Use workspace_status only with the authenticated main-Agent administrator credential; ordinary Agent sessions must use workspace_list and workspace_check(operation=read) and must not request the full registry.
5. Treat ordinary cross-Agent reads as intentional except explicit private credential paths.
6. Remote MCP does not receive my original Gemini chat prompt. Do not claim workspace-authorization-intent prompt authorization works or pass prompt text in tool arguments. Claim, co-ownership, assignment and workspace creation must remain denied without a trusted prompt-submit bridge.
7. Do not access passwords, cookies, tokens, recovery codes or private keys.
8. Treat this adapter as private engineering-only until Google's Agent-to-Agent policy compatibility is clarified. Do not submit or market it as approved for public Connected Apps.
9. Report exactly what connected and what remains unverified.

Do not claim installation or publication until I complete Google's UI confirmation and policy gates are satisfied.
