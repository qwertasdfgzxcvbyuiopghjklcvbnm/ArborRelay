# Gemini Connected Apps Adapter — Engineering Status

This adapter uses a remote Streamable HTTP MCP server and OAuth 2.0 Machine-to-Machine Client Credentials for private engineering tests. A custom app is configured from Gemini web and may be available in Gemini mobile when the account, region and rollout support it.

## Private test setup

1. Generate an OAuth client for a dedicated Agent using `remote_mcp_server.py --generate-oauth-client <agent-id>`.
2. Store only the client ID and secret hash in `ARBORRELAY_OAUTH_CLIENTS`. Keep the plaintext secret in Google's secure authentication configuration only.
3. Configure `ARBORRELAY_PUBLIC_URL`, exact allowed origins and a public HTTPS MCP endpoint.
4. Use Gemini Apps Developer Mode / Connected Console only for private tests and inspect current eligibility and policy.
5. Test read-only status/list/check before considering any mutation.

The OAuth client maps to one fixed Agent ID. It is not per-human authentication. Do not share a write-enabled M2M client across multiple users.

## Workspace-authorization-intent prompt limitation

Standard remote MCP does not receive the user's original Gemini chat prompt. The MCP transport session is not the user's chat session or first-prompt event. Unless Google provides a trusted prompt-submit callback or a separate authenticated bridge, ArborRelay cannot verify the first trusted prompt in the session that clearly expresses workspace-authorization intent (not necessarily the first chat message). Claim, creation, assignment and regroup must fail closed when no trusted record of the first explicit workspace-authorization-intent prompt exists. Never accept prompt text copied by the model into tool arguments.

## Google policy compatibility gate

Google's current Connected Apps policy contains restrictions on facilitating communication between autonomous agents. ArborRelay intentionally enables shared workspace reads and shared context across Agents. This may conflict with that policy. Treat this adapter as private engineering research only; do not submit or market it as an approved public Connected App until Google clarifies the policy in writing or a compliant product mode is established.

## Security boundary

This is a remote MCP integration, not a Gemini CLI hook. It governs only ArborRelay MCP calls and does not intercept unrelated Gemini tools. Cloud storage is separate from a local project unless explicit synchronization is configured.
