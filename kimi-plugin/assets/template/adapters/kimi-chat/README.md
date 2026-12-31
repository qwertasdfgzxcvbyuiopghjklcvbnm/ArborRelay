# Kimi Chat Web / Mobile Integration

ArborRelay connects to Kimi Chat through its remote MCP service plus a concise Skill. Kimi's official help currently documents MCP and Skills support in Kimi web plugins, and plugin entry points on mobile. Kimi Work's Plugin Builder is the supported way to create and register a personal plugin; after registration, install it from the Personal plugin area and verify that it appears in the target Kimi Chat web/mobile surface.

This is a **remote service integration**, not a local Kimi Code hook. It does not intercept Kimi's native file tools, shell, browser or other plugins. It governs only operations routed through the authenticated ArborRelay MCP endpoint.

## Deployment and download

1. Use a reviewed clean source export, or build the development `ArborRelay-Remote-MCP.zip` locally with the repository's packaging script. Do not assume an existing GitHub Release or Actions artifact.
2. Extract it on a server or always-on computer with persistent storage and Docker.
3. From the extracted bundle root, build the service:
   ```bash
   docker build -f kimi-plugin/assets/template/adapters/chatgpt/remote/Dockerfile -t worktree-mcp .
   ```
4. Run it with a persistent volume mounted at `/data`, set `ARBORRELAY_ROOT=/data/worktree`, configure per-Agent authentication, and expose only an HTTPS endpoint protected by the bearer/OAuth authentication supported by the MCP client.
5. Confirm `https://YOUR-DOMAIN/healthz` and `https://YOUR-DOMAIN/mcp` are reachable. Use the deployment instructions in ../chatgpt/README.md for token generation, environment variables, persistent storage and tunnel deployment.

The ZIP is a **server deployment bundle**. It is not itself an installable Kimi mobile application or a ready-made personal plugin, because the remote endpoint and credentials are deployment-specific.

## Create the Kimi plugin

Use the latest Kimi Work desktop Plugin Builder to create a personal plugin with:

- MCP endpoint: `https://YOUR-DOMAIN/mcp`
- A secure per-Agent authentication method supported by the builder
- A Skill explaining ArborRelay's shared-read / controlled-write policy and its security limitations

The builder should discover the MCP tools and schemas from the endpoint. Do not invent tool names or copy secrets into a prompt, Skill, manifest or repository. Register the plugin in Personal, then install it.

On Kimi Chat web/mobile, open the plugin picker from the input-box `+` or `/` entry point and verify that ArborRelay is available. Product eligibility, model mode, account, region and rollout may affect availability; test on the actual account and device.

## Identity and permissions

Use a separate credential for every Agent. The remote server maps the authenticated credential to an Agent ID; the model must never supply `agent_id`. Do not share the main-Agent administrator credential with ordinary Agents.

Ordinary shared reads exclude protected infrastructure, governance state, private material and credential paths; local workspace read policies may further narrow access. Writes, moves, downloads, recycle and restore operations are checked against the authenticated Agent's current workspace authority.

**Workspace-authorization-intent prompt limitation:** standard remote MCP does not receive Kimi's original user prompt or a trusted prompt-submit event. An MCP transport session is not a Kimi conversation session. Therefore ordinary remote Agents cannot self-claim/co-manage workspaces or create workspaces unless a trusted host-session bridge is separately deployed that captures all trusted prompt events and latches the first explicit workspace-authorization intent. Do not work around this by asking the model to pass copied prompt text as an argument. The authenticated main-Agent administrator uses its separately protected credential for permitted administration; authentication alone does not authorize assignment or workspace creation.

## Validation checklist

- [ ] The endpoint uses HTTPS and persistent storage.
- [ ] Each Agent has a unique credential; only hashes/client-secret digests are stored server-side.
- [ ] The Kimi plugin builder discovers the expected MCP tools.
- [ ] Kimi Chat web can list and read a harmless test file.
- [ ] Kimi Chat mobile can list and read the same harmless test file.
- [ ] An Agent cannot write outside its assigned workspace.
- [ ] A private credential file cannot be read, including by the main Agent.
- [ ] Ordinary remote claim/create operations fail closed without a trusted prompt bridge.
- [ ] The main-Agent credential is stored separately and is never pasted into chat.
