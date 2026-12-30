# Doubao Web / Mobile Remote MCP — Integration Status

Doubao's App Plugin platform supports remote MCP with Streamable HTTP and a publicly reachable HTTPS endpoint. Its user-authentication flow can provide token fetch, refresh and user-deletion callbacks.

**ArborRelay is not production-ready for Doubao multi-user write access.** A constant bearer token in a plugin manifest would be shared by all users and could map unrelated people to one Agent.

## Required before enabling writes

1. Use the official Doubao developer scaffold and current platform documentation.
2. Implement the required fetch-token, refresh-token and delete-user-info callbacks.
3. Bind verified Doubao OpenID to one ArborRelay Agent identity. Never accept a model-supplied Agent ID.
4. Issue a short-lived token per bound Agent and revoke it on unlink/deletion.
5. Implement and test user-data deletion, token refresh, revocation, multi-device use and write-denial cases.
6. Add a trusted mechanism for capturing the first user prompt in the authenticated host session that clearly expresses workspace-authorization intent (not necessarily the first chat message). Standard remote MCP does not receive that prompt.
7. Only after all identity and prompt-capture requirements pass should write tools be considered.

Do not put a static shared ArborRelay bearer token in a manifest, skill, plugin package or source control. If the platform cannot provide the required trusted user identity and trusted prompt-event callbacks that allow the first explicit workspace-authorization-intent prompt (not necessarily the first chat message) to be latched, keep the integration read-only or disabled.
