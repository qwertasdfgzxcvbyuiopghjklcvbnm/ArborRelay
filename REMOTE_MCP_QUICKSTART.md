# ArborRelay Remote MCP Quickstart

This package lets compatible, license-eligible AI web/mobile clients connect to one persistent ArborRelay through authenticated remote MCP. The [combined license](LICENSE) takes precedence; excluded parties and their services must not be connected or provided the Work. No connector configuration enforces the license by itself.

## Build

Use a reviewed clean checkout/export of the source (no runtime state or user credentials). The optional development ZIP may be built locally with `python -B scripts/create_remote_mcp_zip.py SOURCE_DIR ARCHIVE_PATH`, where the archive is outside the clean export. A published Release or Actions artifact is not assumed. From the source or extracted bundle root, run:

```bash
docker build -f kimi-plugin/assets/template/adapters/chatgpt/remote/Dockerfile -t worktree-mcp .
```

Run with a persistent volume mounted at `/data`. Configure:

- `ARBORRELAY_ROOT=/data/worktree`
- `ARBORRELAY_TEMPLATE_DIR=/app/template`
- `ARBORRELAY_AGENT_TOKEN_HASHES` or `ARBORRELAY_OAUTH_CLIENTS`
- `ARBORRELAY_PUBLIC_URL=https://YOUR-DOMAIN`
- `ARBORRELAY_ALLOWED_ORIGINS` to the exact provider origins you need
- `ARBORRELAY_ALLOWED_HOSTS=YOUR-DOMAIN` (comma-separated hostnames/IPs, without scheme or port; required for non-loopback binding)
- `ARBORRELAY_MAX_CONCURRENT_REQUESTS=128` (optional; allowed range 1–512)

The Docker image binds to `0.0.0.0` only because its deployment explicitly enables remote binding. The server refuses to start until `ARBORRELAY_ALLOWED_HOSTS` is configured. Host allowlisting is separate from browser `Origin` allowlisting. The service also applies per-IP request limits and a 15-second socket-read timeout, and caps concurrent request workers. Put it behind HTTPS and an appropriate reverse proxy. Keep the data volume persistent and backed up.

## Generate credentials

Run this inside the built container (or with the Python source available):

```bash
python /app/adapters/chatgpt/remote_mcp_server.py --generate-token agent-web
python /app/adapters/chatgpt/remote_mcp_server.py --generate-oauth-client agent-web
```

Store plaintext credentials only in the provider's secure authentication settings. Store only SHA-256 digests in server environment variables. Generate a separate credential for each Agent. Map the main administrator credential to the configured main Agent ID only when deliberately provisioning the administrator.

## Connect clients

- Kimi Chat: create a Personal plugin in Kimi Work Plugin Builder using `https://YOUR-DOMAIN/mcp`, then install it and verify on Kimi Chat web/mobile.
- ChatGPT: custom MCP is web-only; write access depends on current host capabilities and workspace permissions.
- Other eligible clients: connect only if their current MCP transport and authentication support match the server and access is allowed by the combined license.

The historical Claude adapter is retained as technical reference only, not a deployment option.

## Verify before real use

1. Test `/healthz`.
2. Connect using a non-admin test Agent credential.
3. Test status, list, read and shared-context load.
4. Confirm writes outside its assigned workspace are denied.
5. Confirm credential/private files cannot be read.
6. Confirm ordinary remote claim/create are denied without a trusted bridge that captures the first explicit workspace-authorization-intent prompt.
7. Keep the main-Agent administrator credential separate.

## Limits

Remote MCP does not receive a chat provider's original user prompt. Therefore it cannot independently validate the ArborRelay rule that only the first trusted prompt expressing explicit workspace-authorization intent in a session can establish a workspace grant (ordinary discussion does not consume that position) for ordinary Agents. The service only governs calls routed through its MCP tools; it is not an OS sandbox and does not intercept native host tools.
