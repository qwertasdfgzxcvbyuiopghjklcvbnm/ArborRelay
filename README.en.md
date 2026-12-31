# ArborRelay — Multi-Agent Workspace Governance

[简体中文](README.md) · [English](README.en.md)

> English translation. Simplified Chinese (`README.md`) is the default and primary project documentation. If translations differ, refer to the authorization model, combined license, and actual implementation. Verify provider documentation before deployment.

**ArborRelay is a workspace governance layer for AI agents.** It gives multiple AI platforms a shared project space while keeping write authority explicit, scoped, and auditable.

It is not an agent orchestrator or a replacement for AI models. It governs the file and workspace operations that participating hosts route through ArborRelay.

**License boundary:** the [combined license](LICENSE) permanently excludes Anthropic and covered related parties and services regardless of conduct; other conduct-based exclusions also apply. Claude adapter files are historical technical references only, not authorization for deployment or delivery to an Excluded Party.

## Why ArborRelay exists

As more agents work on the same project, the hard problem is no longer just generating code. It is coordinating who may change which files, preserving work across agents, and preventing accidental overwrites without isolating useful knowledge.

ArborRelay is built around four principles:

1. **Shared reading by default.** Agents can read ordinary project material across workspace boundaries. Protected infrastructure, governance state, private material and credential paths are excluded from ordinary shared reading; workspace-local read policies may further restrict access.
2. **Controlled changes.** Write, overwrite, move, download, recycle, restore, workspace creation and membership changes are checked against the governance registry.
3. **User-originated authorization.** Workspace authority is established only by the first trusted user prompt in the authenticated host session that clearly expresses explicit workspace-authorization intent (grant or denial) — not necessarily the first chat message. Ordinary discussion, questions and hypotheticals do not consume the authorization position. Once latched, later prompts cannot supplement missing scope, broaden, replace, revoke or reset the grant. Agent paraphrases, model-controlled arguments and another Agent's approval are not authorization sources.
4. **Private credentials remain private.** Explicit credential directories, environment secrets, tokens, cookies, private keys and other configured secret files are excluded from ordinary Agent reads and must not enter shared context, logs or public outputs.

## Core capabilities

- Hierarchical workspaces with parent/child write boundaries.
- Co-ownership: an Agent can claim an existing named workspace when that workspace is explicitly named in the first trusted prompt expressing workspace-authorization intent in the authenticated session (not necessarily the first chat message). The Agent becomes a co-manager alongside the existing owner; no main-Agent approval is required.
- One Agent, one responsible workspace: distinct Agents may co-manage one node; descendant authority is inherited, not extra membership. A new child starts unassigned. The main Agent may execute an assignment only under explicitly authorized, trusted user-prompt evidence in the same authenticated session; it cannot independently originate that authority. This is the normative authorization boundary; real host behavior must be separately verified.
- New workspace creation: top-level claims, child workspace creation and regroup operations require an explicit workspace-creation grant and the exact new workspace name in the first trusted prompt expressing explicit workspace-authorization intent in that session (not necessarily the first chat message).
- Agent identity bound to a host session or per-Agent remote credential; model-visible tool arguments cannot select another Agent identity.
- Cross-platform handoff summaries keyed by stable function IDs.
- Per-Agent recycle bins, restore, workspace migration and visual workspace trees.
- Local credential broker for supported Windows desktop workflows.
- Local MCP/native-hook adapters for desktop agents and authenticated remote MCP for compatible web/mobile clients.

## Web and mobile access

ArborRelay now has a documented remote MCP deployment path and a local packaging script that builds a development `ArborRelay-Remote-MCP.zip` deployment bundle (not a claim of a published Release or Actions artifact). Deploy that service with persistent storage and HTTPS, then connect compatible clients using their MCP + Skill/connector flow.

- **Kimi Chat:** Kimi web and mobile plugin surfaces support MCP + Skills; create/register the personal plugin through Kimi Work Plugin Builder, then install it in Personal.
- **Claude:** legacy adapter retained as historical technical reference only; deployment or delivery involving an Excluded Party is not authorized.
- **ChatGPT:** custom MCP connections are web-only; write access depends on the host capabilities and workspace permissions.
- **DeepSeek Harness:** local bridge and process-level contract tests; real host verification is pending.
- **Other providers:** use their remote MCP adapters only after verifying the provider's current MCP transport, authentication and mobile availability.

See [PLATFORM_SUPPORT.md](PLATFORM_SUPPORT.md), [REMOTE_MCP_QUICKSTART.md](REMOTE_MCP_QUICKSTART.md), and the platform adapter guides. The ZIP is a **server deployment bundle**, not a mobile app binary or a preconfigured plugin. The remote service governs only calls routed through its MCP tools; it does not intercept unrelated native tools, shell or browser operations.

## Authorization model

> **Development status:** some administrative routes do not yet enforce the full user authorization rule. See the [implementation limits](AUTHORIZATION_MODEL.md#6-platform-integration-reality); administrator authentication alone is not user authorization. Use an isolated test workspace.

The authoritative rules and examples are in [Authorization model](AUTHORIZATION_MODEL.md) · [简体中文](AUTHORIZATION_MODEL.zh-CN.md).

A prompt is useful as a workspace grant only when a trusted host integration captures the raw user prompt and session ID before the model can rewrite or relay it. Ordinary discussion, questions and hypotheticals do not consume the authorization position. ArborRelay immutably latches the first trusted prompt that clearly expresses workspace-authorization intent (grant or denial), separately from the first chat message and later prompts. Later prompts cannot add missing scope, broaden, replace or reset the latched grant. Workspace grants have no fixed TTL: context compaction or a long-running task does not invalidate them. The stored digest detects accidental changes; it is not a digital signature against a hostile process running as the same OS user.

**Important integration limitation:** standard remote MCP does not receive the user's chat prompt. A remote MCP session ID is not the AI conversation's trusted prompt event. Therefore web/mobile remote connectors cannot independently verify grants from the first explicit workspace-authorization-intent prompt unless the provider exposes a trusted prompt-submit callback or a separate trusted host bridge is implemented. Claim, creation, and assign must fail closed when they lack the trusted user-prompt evidence required by the authorization model. Preassigned Agents can still use their assigned write scopes. The authenticated main-Agent administrator uses its separate credential for permitted administration; authentication alone does not supply the user grant required by `assign` or workspace creation. Never pass prompt text as a model-controlled tool argument to work around this.

## Repository layout

| Path | Purpose |
| --- | --- |
| `kimi-plugin/` | Kimi plugin, hooks, skills and locales |
| `kimi-plugin/assets/template/` | Governed project template |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/governance.py` | governance facade |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/authorization.py` | authorization |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/identity.py` | identity |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/workspace_graph.py` | workspace graph |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/filesystem_ops.py` | filesystem operations |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/context_ops.py` | shared context |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/host_policy.py` | host policy |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/visualization.py` | visualization |
| `kimi-plugin/assets/template/adapters/chatgpt/remote_mcp_server.py` | Authenticated remote MCP |
| `kimi-plugin/assets/template/adapters/chatgpt/mcp_server.py` | Local stdio MCP |
| `kimi-plugin/assets/template/adapters/deepseek-harness/` | DeepSeek Harness adapter |
| `kimi-plugin/assets/template/release-manifest.json` | Integration and verification manifest |
| `kimi-plugin/assets/template/release_checks.py` | Template release checks |
| `kimi-plugin/assets/template/memory/` | Optional memory index |
| `.github/workflows/ci.yml` | Read-only baseline CI |
| `licenses/` | Reference license texts; LICENSE governs |
| `LICENSE` | Effective combined license |
| `AGENTS.md` | Root project documentation |
| `AUTHORIZATION_MODEL.md` | Root project documentation |
| `GOVERNANCE_ARCHITECTURE.md` | Root project documentation |
| `PLATFORM_SUPPORT.md` | Root project documentation |
| `README.en.md` | Root project documentation |
| `README.md` | Root project documentation |
| `RELEASE_NOTES.md` | Root project documentation |
| `REMOTE_MCP_QUICKSTART.md` | Root project documentation |
| `UPGRADE_ROLLBACK.md` | Root project documentation |
| `docs/AUDIT_INTEGRITY_DESIGN.md` | Individual design |
| `docs/CREDENTIAL_BROKER_INTEGRATION_DESIGN.md` | Individual design |
| `docs/MCP_SESSION_LIFECYCLE.md` | Individual design |
| `docs/REGISTRY_SCHEMA_MIGRATION_DESIGN.md` | Individual design |
| `scripts/create_remote_mcp_zip.py` | Utility script |
| `scripts/run_kimi_chat_suite.py` | Utility script |
| `tests/test_deepseek_harness_adapter.py` | Regression test |
| `tests/test_kimi_chat_compatibility.py` | Regression test |
| `tests/test_memory_index.py` | Regression test |
| `tests/test_optional_modules.py` | Regression test |
| `tests/test_remote_package.py` | Regression test |
| `tests/test_remote_public_url.py` | Regression test |
| `tests/test_remote_session_lifecycle.py` | Regression test |
| `tests/test_security_regressions.py` | Regression test |
| `tests/test_visualization_reliability.py` | Regression test |

## Getting started

1. Read [Authorization model](AUTHORIZATION_MODEL.md) · [简体中文](AUTHORIZATION_MODEL.zh-CN.md) and the template [README](kimi-plugin/assets/template/README.md).
2. Review [PLATFORM_SUPPORT.md](PLATFORM_SUPPORT.md) and the target host's adapter documentation.
3. Copy the template into a governed project using the safe installation procedure: copy missing files only; never overwrite existing project files.
4. Have the trusted main-Agent administrator run the full governance status and verification commands. Ordinary Agents must not receive the full registry or Agent roster.
5. For web/mobile, deploy the remote MCP service from [REMOTE_MCP_QUICKSTART.md](REMOTE_MCP_QUICKSTART.md), then configure a unique credential for each Agent.
6. Test permitted and denied operations in a disposable workspace before using important project data.

The repository is a development project. Adapter files, passing source-level tests and a downloadable deployment bundle do not prove that every host actually dispatches every tool call through ArborRelay. Real host integration tests remain necessary.

## Security boundary

ArborRelay is a governance enforcement layer for operations routed through its hooks and tools. It is **not** an operating-system sandbox. It cannot control unrelated native tools, shell processes, browser actions or connectors that bypass ArborRelay. For hostile or high-assurance environments, combine it with OS user separation, filesystem ACLs, process isolation, network egress controls, signed policy and tamper-resistant audit storage.

The credential broker is a convenience/security boundary, not a guarantee against every indirect disclosure channel. Do not claim that it makes secrets impossible to exfiltrate.

## Testing

Run local checks (Python 3.12 and Node.js 24, the latter for the DSH process test):

```bash
python -B -m unittest discover -s tests -v
python -B kimi-plugin/assets/template/release_checks.py
```

The regression suite uses disposable temporary directories and synthetic credentials. It must never require a user's real passwords, tokens or production data. Local regression results do not certify live host enforcement.


## License

Source-available under the [ArborRelay Combined License](LICENSE), derived from MITNC-1.1 with a permanent named-party exclusion; not OSI open source. This is a development release; verified host integration is required before relying on enforcement. No production credentials or state are bundled.

## Public release boundary

This distribution is a clean-source development candidate. Use only a **new test workspace**; it does not migrate earlier installations automatically. The registry namespace and environment variables have been renamed to ArborRelay; some data-model field/role names such as `worktree_id` and `worktree` intentionally remain for protocol compatibility. Do not treat adapter source or a green test suite as proof that a host intercepts all file operations. Native host tools and the Windows credential broker must be separately verified before real use.

## Durable memory and Proton Mail

Optional [local memory index](kimi-plugin/assets/template/memory/README.md), [memory-recall skill](kimi-plugin/skills/memory-recall/SKILL.md), and [Proton Mail skill](kimi-plugin/skills/proton-mail/SKILL.md) are bundled. Memory is scoped by a trusted host and derives from approved records; the index grants no permissions. Proton Mail uses authorized existing access, not account automation. These modules are not yet validated against a live host.

License restrictions prevail over all historical adapters and examples, including any Claude adapter: its inclusion is a technical reference only, not permission to send code or artifacts to an Excluded Party.
