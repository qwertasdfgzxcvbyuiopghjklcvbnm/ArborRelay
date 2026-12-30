# ChatGPT Web Installation Prompt

Use this only after the authenticated remote MCP service has been deployed. Configure it from ChatGPT web; the ChatGPT mobile app does not currently support custom MCP setup.

---

I want to connect my ArborRelay workspace governance service to this ChatGPT account.

MCP endpoint: https://YOUR-DOMAIN/mcp

1. Guide me through adding a custom MCP server in ChatGPT web settings. Do not claim that you can install it yourself or change account settings.
2. Configure Bearer authentication only through the secure connector UI. Never ask me to paste a token into chat, a prompt, a file or an issue.
3. Inspect discovered tool schemas. Use workspace_status only when this connection is authenticated as the main-Agent administrator; ordinary Agent sessions must start with workspace_list and workspace_check(operation=read), and must not request the full registry.
4. Treat ordinary cross-Agent reads as intentional. Only explicit private credential paths are excluded.
5. Route every mutation through ArborRelay tools. Never infer write permission from read access and never supply a model-selected Agent ID.
6. The remote MCP server does not receive my original chat prompt. Do not claim that it can verify my first-prompt authorization. Do not attempt to bypass this by copying prompt text into tool arguments. Claim, co-ownership, assignment and workspace creation must remain denied unless a trusted prompt-submit bridge has independently recorded the first trusted prompt expressing explicit workspace-authorization intent in that authenticated session.
7. Do not access passwords, cookies, tokens, recovery codes or private keys.
8. Report exactly which tests passed and which host capabilities remain unverified.

Do not claim that the connector is installed until I complete the provider UI confirmation. Do not claim mobile support unless official product support changes.
