# Doubao Web / Mobile Integration Prompt

Use this only in Doubao's official developer environment. This prompt intentionally stops if secure per-user identity or prompt capture is unavailable.

---

Help me prepare a ArborRelay integration using the official Doubao App Plugin scaffold.

ArborRelay remote MCP endpoint: https://YOUR-DOMAIN/mcp

1. Use the official current developer scaffold; do not invent manifest fields.
2. Configure Streamable HTTP over HTTPS.
3. Implement fetch-token, refresh-token and delete-user-info callbacks.
4. Never put a static shared ArborRelay bearer token in a manifest, skill, plugin package or source control.
5. Bind verified Doubao OpenID to one ArborRelay Agent identity. The model must never select or override the Agent ID.
6. Standard remote MCP does not receive the user's original chat prompt. Do not claim workspace-authorization-intent prompt authorization works or pass prompt text as a model-controlled tool argument. Claim, co-ownership, assignment and workspace creation must remain denied without a trusted prompt-submit bridge.
7. If per-user identity binding, token revocation, user-data deletion or trusted prompt capture is missing, stop before enabling write tools or publishing.
8. Test login refusal, token expiry, refresh, unlink, data deletion, multi-device use and write denial outside the Agent's membership.
9. Report implementation and security gaps. Do not claim production readiness until provider preview and review pass.
