> **Historical technical reference only.** The ArborRelay combined license takes precedence. No operation or delivery involving an Excluded Party is authorized. Do not use this document as current installation guidance.

# Claude Web / Mobile Custom Connector

ArborRelay exposes an authenticated remote MCP endpoint. Claude's current connector documentation supports remote MCP custom connectors on Claude web and desktop; connector installation on iOS/Android is in beta, so web remains the primary setup and verification surface. The Claude service reaches the MCP endpoint from Anthropic's cloud infrastructure, not from the phone's local network.

## Connect

1. Deploy the ArborRelay remote MCP service described in ../chatgpt/README.md.
2. Use HTTPS with persistent storage and a unique credential for each Agent.
3. In Claude web, open Customize → Connectors → Add → Custom → Web.
4. Enter `https://YOUR-DOMAIN/mcp` and configure the authentication method supported by the service (OAuth or a fixed bearer/API-key header).
5. Inspect the discovered tools. Use `workspace_status` only with the authenticated main-Agent administrator credential; ordinary Agent sessions must start with `workspace_list` and `workspace_check(operation=read)` and must not request the full registry.
6. Verify that the connector is available in Claude mobile for the account; mobile connector setup/availability may still be in beta.

## Identity and permissions

The remote service derives Agent identity from the authenticated credential. Never pass an Agent ID in model-visible tool arguments. Use one credential per Agent; a shared credential maps all callers to one identity and is unsuitable for independent write permissions.

Ordinary reads are open across the ArborRelay root except explicitly private credential paths. Writes, moves, downloads, recycling and restores are checked by ArborRelay. This does not intercept Claude's native tools or other connectors.

## First-prompt authorization limitation

Remote MCP does not receive the original Claude conversation prompt or its first-prompt event. An MCP session ID is not a chat conversation ID. Unless a trusted prompt-submit bridge is implemented, ordinary remote Agents cannot validate first-prompt grants for workspace claim/co-management or creation. Do not pass copied prompt text as a model-controlled tool argument. The authenticated main-Agent administrator can manage workspaces through its separate credential.

## Security boundary

The connector operates on the server's configured persistent ArborRelay root. It does not automatically mount or synchronize a phone or desktop folder. A cloud workspace is separate from local files unless an explicit, reviewed synchronization workflow is configured. ArborRelay is an application-level governance layer, not an OS sandbox.
