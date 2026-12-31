# ArborRelay Authorization Model

This document is the normative authorization reference for ArborRelay. [简体中文版本](AUTHORIZATION_MODEL.zh-CN.md). Requirements and the implementation status are deliberately distinguished; see §6.

## 1. Authority source

Workspace membership and workspace-creation rights can be granted only by the first trusted user prompt in the relevant host session that clearly expresses workspace-authorization intent. This is not necessarily the first chat message: greetings, background information, ordinary task discussion, questions and hypotheticals do not consume the authorization position. The qualifying prompt must be captured from a trusted host event before model interpretation, bound to the real session and Agent identity, and stored immutably. The first explicit intent may grant or deny workspace authorization. Once latched, later prompts cannot supplement a missing target, broaden, replace, revoke or reset that workspace grant.

The following are not authorization sources:

- a later user message in the same host session, after the first explicit workspace authorization-intent prompt has been latched;
- a model's paraphrase or assertion about what the user authorized;
- another Agent's approval or instruction;
- a model-controlled tool argument containing copied prompt text;
- an Agent ID supplied by the model;
- an MCP session ID presented as if it were the user's chat session ID.

A host that cannot expose trusted raw user-prompt events bound to the authenticated conversation/session cannot support self-service claim or workspace creation under this model. The operation must fail closed.

## 2. Existing workspace co-ownership

An Agent may claim an existing workspace node when the first trusted prompt in the authenticated session that expresses explicit workspace authorization intent authorizes joining/claiming/co-owning that workspace and names it.

Examples that can qualify (assuming the host captured them as genuine user prompts in the authenticated session):
- `请授权 Agent coder 认领工作区“前端项目”，与现有负责人共管。`
- `You are authorized to co-own workspace Frontend with its current owner.`
- `允许你加入工作区名称为“数据分析”的工作区并共同管理。`

Matching:
- English workspace names are matched as complete names, case-insensitively.
- Chinese and other non-ASCII names must be quoted or explicitly introduced as a workspace name, such as “工作区名称为数据分析”.
- A partial name, incidental substring, path guess or name appearing only in a later prompt is insufficient.

On successful claim, the Agent is added as a `worktree` member and becomes a co-manager alongside the existing owner. No main-Agent approval or `assign` call is required. The existing owner remains a member.

**One Agent, one responsible workspace:** an Agent may have a `worktree` membership in exactly one workspace node. Multiple distinct Agents may co-manage that same node. An Agent that already manages a parent workspace cannot claim a child workspace as a second responsibility; its authority to manage descendants is inherited from the hierarchy and does not make it a child-workspace member. A claim for another node must be denied even when both nodes are in the same top-level branch. Legacy registry records with multiple direct `worktree` memberships are also denied ordinary writes until the main Agent repairs the membership graph.

The Agent must still satisfy the one-top-level-branch invariant. A co-ownership grant does not authorize cross-branch membership, identity changes, access to private credentials or unrelated external actions.

## 3. New workspace creation

Creating a new top-level workspace, child workspace or intermediate regroup node requires an explicit creation grant and the exact new workspace name in the first trusted prompt expressing workspace authorization intent. A newly created child workspace starts with no responsible Agent: its parent manager retains inherited authority over descendant work, while a distinct Agent must be assigned as the child workspace's responsible Agent through the authenticated main-Agent administration path, after the trusted user authorization required in §4 names that Agent and the target workspace. Creating the child does not give its creator a second workspace. Until a distinct Agent is assigned, the node is incomplete and `workspace_status` must report that it has no responsible Agent.

Examples:
- `我授权你创建并认领新的工作区“研究项目”。`
- `You may create and claim the new workspace Research for this task.`

A grant to co-own one existing workspace does not imply a right to create other workspaces. A create grant does not imply permission to join an existing workspace that was not named.

## 4. Other-Agent membership assignment

The legacy administrative `assign` operation is not an independent authority source. If it is used to register another Agent, a trusted user prompt in the same authenticated session must explicitly authorize that assignment and name the target Agent ID and the target workspace. This separate administrative authorization does not reopen or expand any latched self-claim or creation grant. The main Agent may execute that already-authorized operation, but cannot originate the grant. Assigning an Agent as a `worktree` member to a different node is a reassignment: the previous `worktree` membership is removed so the Agent remains responsible for exactly one workspace, but only when at least one other responsible Agent remains on the previous node; otherwise the main Agent must assign a replacement first. Membership release is a main-Agent-only administrative operation. It must preserve at least one responsible Agent on every affected workspace; releasing the final responsible Agent is denied. Assigning another Agent to the same node adds a co-manager without displacing existing co-managers. Two membership roles exist: `worktree` is the responsible manager role; `editor` is ordinary governed file-edit access in the effective workspace scope, subject to the same global and local safeguards. An `editor` membership does not make that Agent responsible for the node, confer manager-only operations, or permit editing the governed `法典.md` without effective manager authority. Role names are stable protocol values.

An Agent claiming a workspace for itself is preferred: the Agent's own trusted session prompt is evaluated directly.

## 5. Immutability and session binding

ArborRelay records trusted user prompt events and their integrity digests, bound to the host session identifier (the record key), alongside the session-to-Agent identity binding in a separate protected registry. Workspace grant evaluation uses the first captured prompt expressing explicit workspace authorization intent in the same authenticated session, not necessarily the first chat message. It must retain event provenance and reject model-controlled prompt text. Authorization records must not be discarded merely because of context compaction or ordinary long-running work. Legacy sessions without trustworthy user-prompt evidence must fail closed until a trusted event is captured. If a legacy prompt history is truncated or cannot establish that no earlier authorization-intent event was omitted, ArborRelay must fail closed rather than infer a new grant from the latest prompt.

The digest detects accidental or unsynchronized edits; it is not a cryptographic signature against a hostile process running as the same operating-system user. Production deployments must protect the governance state directory with OS-level permissions and backups.

**Default shared reads:** ordinary project data is shared by default, excluding protected architecture/core rules, raw governance configuration/state, credential/private paths, reparse/symlink boundaries and applicable local read policies. These exclusions precede the main-Agent read exemption.

**Governance-state visibility:** the full registry, Agent roster and consistency report returned by `workspace_status` and the governance CLI `status` / `verify` commands are administrator-only. Local and remote MCP adapters, Shell dispatch and direct CLI execution must derive the caller from trusted host identity or an authenticated main-Agent token before returning this data. Ordinary Agents must not receive it through a purpose-built status API even when generic file reads are already blocked; they should use scoped workspace listing and permission checks instead.

Directory mutations are checked recursively. Moving, recycling or restoring a directory is denied if any descendant contains a protected credential, configured credential directory, architecture/governance-state file, symlink/junction or registered workspace node. Moving a registered workspace node or an ancestor that contains one must use the dedicated `move-node` operation. Restore checks use the intended destination path, so credentials remain protected even while the directory is in an Agent's bin. Traversal errors or directories exceeding 50,000 entries fail closed.

### Workspace-local read policy

See [global and workspace-local guards](GOVERNANCE_ARCHITECTURE.md#global-and-workspace-local-guards). The two booleans `read_policy.inbound` and `read_policy.outbound` limit external reads into and out of the nearest explicitly configured ancestor boundary. Global exclusions are checked first. A local policy cannot grant membership or bypass protected paths. Local policy changes and main-Agent delegation require a genuine bound host session and exact operation-specific user confirmation. A main Agent may only manage qualifying subordinate-owned nodes outside its own responsible node; a delegated ordinary responsible Agent may manage its own node and descendants within the delegated scope. The remote adapter does not expose these policy editors.

## 6. Platform integration reality

MCP itself transports tool calls; standard remote MCP does not deliver the original user chat prompt to the server. A server-generated `Mcp-Session-Id` is not a chat session ID.

Therefore:
- local/desktop integrations may support prompt-based authorization only when a trusted host prompt-submit hook is actually configured and tested;
- remote web/mobile MCP integrations cannot verify this grant unless the provider exposes a trusted prompt-submit callback or a separate authenticated host bridge is built;
- remote adapters must not accept `first_prompt`, `user_prompt`, `authorized_workspace` or similar model-visible arguments as proof;
- absent a trusted record, `workspace_claim`, `workspace_create`, `assign` and regroup operations must be denied.

This is a deliberate security limitation, not a rule to bypass with prompt injection.

**Known implementation gap (not a grant):** the current core `assign` and the local/remote MCP `workspace_assign` routes check main identity but do not check the trusted assignment prompt. The current administrative claim/create paths likewise exempt authenticated main Agents from prompt validation; regroup validates structural/role constraints but does not bind a trusted creation-grant prompt. Existing regression tests include legacy administrative behavior; passing them does not establish compliance with this normative requirement. These paths require a separate implementation and regression-test repair before being relied upon as enforcing this authorization rule. Do not deploy or invoke them as a substitute for user authorization.

### Local script execution integrity

When a platform adapter permits local script execution, the pending action target must include the canonical script path and SHA-256 digest of its bytes. The digest is captured when the action is registered; if the file is replaced, edited or removed before the approved action is consumed, execution must be denied and require fresh user authorization. Credential hard-link aliases must also be rejected before execution.

This is a content-integrity check, **not an OS sandbox**. A script still runs with the host process's operating-system privileges and may attempt operations beyond its own workspace. Because the interpreter opens the path after the guard returns, this is not a handle-based atomic execution guarantee against a concurrent same-user process that swaps the file after the final check. Do not expand script execution to additional platforms or describe it as enforcing credential isolation unless an OS-enforced sandbox or an explicitly approved, separately reviewed execution boundary exists.

### External side-effect authorization

External writes, submissions, publishing, configuration changes and deletions require an affirmative user instruction captured by the trusted host before the operation occurs. A question (for example, “Can you submit?”), hypothetical or conditional statement is not authorization, even when it contains positive words such as “can”, “allow” or “submit”. Generic wording such as “access GitHub” or “use GitHub” does not authorize mutating GitHub commands. The approval classifier must match the pending operation and target; any broad GitHub write scope must be explicit (unrestricted or read/write wording), bounded by the pending-action controls, and must not become persistent permission.

### Test matrix

| Scenario | Expected result |
| --- | --- |
| A trusted user prompt explicitly names an existing workspace and authorizes co-ownership | Allow; add Agent as co-manager |
| The trusted user prompt names a different workspace | Deny |
| A prompt grants only existing-workspace co-ownership; Agent claims a new name | Deny |
| A trusted user prompt explicitly grants workspace creation | Allow creation within the Agent's authorized structural scope |
| A trusted user prompt denies claim/create | Deny |
| Ordinary prompts precede the first explicit workspace authorization-intent prompt | Evaluate that first intent prompt |
| A later prompt adds a workspace name or creation grant after the intent is latched | Deny |
| No trusted prompt record or no real session ID | Deny |
| Agent ID is supplied in model-visible tool arguments | Reject |
| Agent already belongs to a different top-level branch | Deny |
| Agent already has a `worktree` membership in another node of the same branch | Deny; parent authority is inherited, not duplicated |
| Main-Agent reassignment to a new node | Normative: require explicit trusted authorization for this assignment in the same authenticated session, naming member and target; remove the previous `worktree` membership only if at least one other responsible Agent remains; otherwise deny. Current prompt gate is not implemented (see §6). |
| Remote MCP session has no host prompt callback | Normative: deny claim/create/assign/regroup when trusted authorization is required; main-token legacy gaps remain (see §6). |

