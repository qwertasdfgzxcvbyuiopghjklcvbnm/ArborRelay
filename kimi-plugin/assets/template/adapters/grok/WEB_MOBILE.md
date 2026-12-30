# Grok Web / iOS / Android Custom MCP Connector

Grok documents custom MCP connectors and custom MCP tunneling. Check the current Grok account UI and official documentation for plan, region and mobile availability. ArborRelay uses Streamable HTTP; use a supported HTTPS endpoint or tunnel and do not configure SSE.

## Connect

1. Deploy the ArborRelay remote MCP service or expose its loopback listener through an authenticated HTTPS tunnel.
2. Generate a dedicated token for the Grok Agent and store only its SHA-256 digest in `ARBORRELAY_AGENT_TOKEN_HASHES`.
3. In Grok Web, open the Connectors page and create a Custom connector.
4. Enter `https://YOUR-DOMAIN/mcp` and configure Authorization: Bearer in the secure authentication field.
5. Inspect tools and test status/list/read checks.
6. Verify availability in Grok iOS/Android Settings → Connectors.

If secure bearer authentication is unavailable, stop. Never disable ArborRelay authentication or put a token in a committed manifest.

## Identity and permissions

A bearer token maps all callers using it to one Agent. Use a separate token/connector per Agent; do not share a write-capable token among team members. Ordinary cross-Agent reads are intentional except explicit private credential paths. Mutations remain permission-checked.

## Workspace-authorization-intent prompt limitation

Remote MCP does not receive the user's original Grok chat prompt. Its transport session ID cannot prove the first user prompt. Without a trusted prompt-submit callback or authenticated bridge, ArborRelay must deny self-service claim, co-ownership, workspace creation, assignment and regroup. Do not copy the prompt into a model-controlled tool argument to bypass this restriction.

## Security boundary

The connector governs only calls routed through ArborRelay MCP; it does not intercept Grok's unrelated native tools or provide OS-level sandboxing. A tunnel supplies network reachability only; it does not replace per-Agent authentication or authorization.
