# ArborRelay Platform Support Matrix

This matrix separates **protocol reachability** from **enforcement coverage**. A platform can call ArborRelay's remote MCP tools without routing its unrelated native tools through ArborRelay.

| Platform surface | Integration path | Web | Mobile | Important limitation |
| --- | --- | --- | --- | --- |
| Kimi Chat | Remote MCP + Skill personal plugin | Supported by Kimi plugin docs | Supported by Kimi plugin docs; verify account/model/rollout | Kimi Chat does not run local Kimi Code hooks; ordinary remote workspace claim/create based on the first authorization-intent prompt needs a trusted bridge |
| Kimi Work | Personal Plugin Builder + MCP + Skill | Desktop builder | Kimi Chat mobile consumes installed plugin where available | Builder is the desktop creation/registration path |
| ChatGPT | Remote MCP custom app | Supported for eligible Business and Enterprise/Edu workspaces; Pro is read/fetch only | Custom MCP connection is web-only | Does not intercept built-in ChatGPT tools or mobile app actions |
| Claude | Remote MCP custom connector | Supported | Connector installation is in beta; verify per account | Connector reaches the service from Anthropic cloud; web is the primary setup path |
| Gemini / Grok / Doubao | Remote MCP adapter | Surface and plan dependent | Surface and plan dependent | Verify the provider's current MCP support and auth UX before claiming compatibility |
| Claude Code / Codex / Kimi Code / Qoder | Local MCP and/or native hooks | Desktop/local host | Not generally a mobile-host integration | Real host hook dispatch and session identity bridge must be tested per version |

## Security levels

- **Read/context:** listing, ordinary file reads and shared context can work through authenticated remote MCP within the documented privacy boundary. The full registry/Agent-roster status response is restricted to the authenticated main-Agent administrator; ordinary Agents use scoped listing and permission checks.
- **Preassigned writes:** writes can be enforced when the MCP server authenticates a unique Agent credential and the Agent already has a workspace assignment.
- **First authorization-intent prompt:** ordinary remote MCP cannot prove the first trusted prompt expressing explicit workspace-authorization intent because providers do not send raw prompt events to a generic MCP server. Earlier ordinary discussion does not consume that position. Claim/co-management and creation remain fail-closed unless a trusted host bridge is available.
- **Host-wide interception:** impossible through a connector alone. Native tools, shell, browser and other integrations can bypass ArborRelay unless the host routes them through ArborRelay or an OS-level enforcement layer.

## Downloadable remote bundle

The GitHub Release asset `ArborRelay-Remote-MCP.zip` is a deployment bundle for the authenticated remote service, not an app-store mobile binary or an already-configured plugin. Extract it, build the included Dockerfile from the bundle root, deploy with persistent storage, and then register a platform-specific MCP + Skill plugin/connector using the resulting HTTPS endpoint.

The local packaging script can build a development ZIP for testing; no deployment, public service, or release asset is implied.
