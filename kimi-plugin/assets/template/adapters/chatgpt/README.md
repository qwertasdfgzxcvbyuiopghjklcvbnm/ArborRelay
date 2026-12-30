# ChatGPT Web / Remote MCP Adapter

This adapter exposes the ArborRelay governance core over authenticated MCP Streamable HTTP. The existing mcp_server.py is a local stdio adapter; it is not a ChatGPT web endpoint. The local stdio server now derives identity only from trusted WORKSPACE_AGENT_ID or a host-bound WORKSPACE_SESSION_ID; it no longer accepts model-supplied Agent IDs. If the host cannot inject one of those values, local MCP write operations fail closed.

## Platform limits

- ChatGPT custom MCP servers can currently be connected from ChatGPT on the web, not the mobile app.
- Current OpenAI documentation lists full MCP (including write tools) for Business and Enterprise/Edu workspaces on ChatGPT web. Pro can connect custom MCP servers with read/fetch permissions only. Free is not listed as supporting custom MCP connections. This user's current Free account cannot install or use this adapter; Pro would be read-only, while write access requires Business or Enterprise/Edu and the required workspace permissions.
- For a private local server, prefer OpenAI's Secure MCP Tunnel rather than exposing a machine port directly. A public HTTPS endpoint is also supported.
- This MCP adapter does not intercept ChatGPT built-in tools, file uploads, or unrelated connectors. It governs only operations routed through ArborRelay MCP tools.

## Deploy a remote service

1. Deploy remote/Dockerfile with the repository root as the Docker build context.
2. Attach a persistent volume at /data.
3. Set ARBORRELAY_ROOT=/data/worktree, ARBORRELAY_TEMPLATE_DIR=/app/template, and PORT (the host normally supplies this).
4. Generate one bearer token per Agent:

   python kimi-plugin/assets/template/adapters/chatgpt/remote_mcp_server.py --generate-token chatgpt-web  # run from repository root
# In the Docker container use: python /app/adapters/chatgpt/remote_mcp_server.py --generate-token chatgpt-web

   Store the returned token in the ChatGPT connection's authentication settings. Put only its SHA-256 digest in the service variable ARBORRELAY_AGENT_TOKEN_HASHES, as a JSON object mapping digest to Agent ID. Never commit tokens or token hashes into this repository.
5. Configure ARBORRELAY_ALLOWED_ORIGINS to the exact origins required by your MCP clients. The default allows ChatGPT, Claude, Grok, Doubao, Kimi and Gemini web origins.
6. Set ARBORRELAY_ALLOWED_HOSTS to the deployment hostname(s) or IP address(es), comma-separated and without scheme or port. This is mandatory when the Docker image binds to 0.0.0.0; it is separate from Origin allowlisting.
7. Optionally set ARBORRELAY_MAX_CONCURRENT_REQUESTS (default 128, range 1–512). The server enforces a 15-second socket-read timeout and per-IP request limits.
8. Verify https://YOUR-DOMAIN/healthz returns a healthy response and use https://YOUR-DOMAIN/mcp as the MCP endpoint.

The service initializes a ArborRelay template only when the persistent root is empty. If the configured root already contains project files but lacks .governance/config.json, startup refuses to overlay the template. Use the ArborRelay plugin's safe template-copy procedure first: copy only files that do not already exist and never overwrite user files. The service does not automatically synchronize that volume with a local PC folder or a GitHub repository. Set up an explicit, reviewed synchronization workflow if you need the same files on multiple machines.

## Use the actual local project folder

If you want the connector to operate on the real local ArborRelay repository rather than a separate cloud copy:

1. Install the ArborRelay template into that project using the ArborRelay plugin's safe copy procedure: copy only missing files and never overwrite existing files.
2. Set ARBORRELAY_ROOT to the initialized project root, configure the per-Agent token map, and run remote_mcp_server.py locally.
3. The server binds to 127.0.0.1 by default. Expose it only through an authenticated HTTPS tunnel that forwards to the loopback port; do not open the machine's MCP port directly to the internet or LAN.
4. Set ARBORRELAY_PUBLIC_URL to the public HTTPS tunnel origin when using OAuth metadata. Keep the tunnel access policy and per-Agent ArborRelay authentication enabled.

This keeps the source files on the user's machine while allowing supported web MCP clients to reach the local service. The machine must remain online. ChatGPT custom MCP is still web-only; supported Kimi, Gemini and Claude mobile surfaces can connect according to their own availability rules.

## Connect ChatGPT on the web

1. Open ChatGPT in a desktop web browser.
2. Open Plugins / Apps settings and choose Add custom MCP server (the exact label can vary by rollout).
3. Enter a name such as ArborRelay, endpoint https://YOUR-DOMAIN/mcp, and configure Bearer authentication with the Agent token.
4. Review the risk warning and tool list. Enable only the tools you intend to use.
5. If connecting the main-Agent administrator token, test workspace_status; ordinary Agent tokens must not receive the full registry or Agent roster. For ordinary Agents, start with workspace_list and workspace_check before enabling write tools.

The connector must be added by the account holder. An assistant cannot silently install a custom app into account settings.

## Agent identity and permissions

The remote server derives Agent identity from the bearer token. The local stdio adapter requires the host to set WORKSPACE_AGENT_ID or WORKSPACE_SESSION_ID before launch. The model does not send agent_id, so it cannot switch to another Agent by changing a tool argument. Issue a different token for each Agent. Rotate a token by generating a replacement, updating the service hash map and reconnecting the client. The full workspace_status response (registry, Agent roster and consistency report) is restricted to the authenticated main-Agent administrator; ordinary Agents are denied even though they can use scoped listing and permission-check tools.

Workspace files are readable across Agents by design, except configured credential/private paths. Write, move, download, recycle and restore operations are checked by the ArborRelay core. Ordinary Agent workspace creation or co-management requires a trusted host-session bridge and an operation-specific grant in the first trusted prompt expressing workspace-authorization intent (not necessarily the first chat message).

For the main Agent administrator, create a separate bearer token and map its SHA-256 digest to the configured main Agent ID (normally main) in ARBORRELAY_AGENT_TOKEN_HASHES. The server trusts this role only because the bearer token is authenticated and its mapping is operator-controlled; the model cannot promote itself by supplying an Agent ID. The authenticated main token can create or claim workspaces without an ordinary workspace-authorization-intent grant and can use the main-only workspace_assign tool to assign or reassign a registered Agent across top-level branches. Reassignment detaches old memberships and preserves the Agent's subordinate tree. Ordinary Agent tokens cannot call workspace_assign.

The remote server still does not expose registry-file editing, arbitrary shell, or uninstall operations. Main Agent credential reads remain blocked, and outbound-secret scanning remains active.

## Security and deployment notes

- Keep the service private to trusted clients. Use HTTPS, per-Agent bearer tokens, persistent storage, backups and log retention.
- Do not expose a real accounts.json, passwords, cookies, recovery codes or private keys in the cloud volume unless you have deliberately designed a secure credential workflow for that deployment.
- A remote MCP service is not an operating-system sandbox. It cannot control tools that the AI host invokes outside this MCP server.
- A cloud workspace is a separate copy until a deliberate sync or pull-request workflow is configured.
- Before production, review the host's app permissions, data residency, retention, billing and incident response settings.
