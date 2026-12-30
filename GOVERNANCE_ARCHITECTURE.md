# Governance Architecture

ArborRelay is organized as a **small enforcement kernel, a stable facade, domain services, and host adapters**. The aim is to keep one source of truth for identity, authorization and filesystem decisions while allowing each AI platform to implement its own transport and event bridge.

## Layers and responsibilities

### 1. Enforcement kernel (kept deliberately small)

The kernel is the only authority for:

- Canonical path resolution and reparse/symlink checks
- Registry locking and atomic metadata persistence
- Agent and workspace identity invariants
- Read/write authorization decisions
- Credential/private-file classification
- Audit event emission
- Guarded filesystem mutation primitives

No host adapter may duplicate or weaken these decisions. New write paths must call the shared governance API; they must not implement their own "equivalent" permission check.

### 2. Stable Governance facade

`governance.py` remains the compatibility entry point for CLI, local MCP, remote MCP and hooks. Existing public methods remain available through composed service mixins while internal responsibilities move into domain modules. This allows old adapters and installed projects to keep using the same API during the refactor.

### 3. Domain services

| Module | Responsibility |
| --- | --- |
| `identity.py` | Trusted session-to-Agent binding and main-Agent identity verification |
| `workspace_graph.py` | Workspace registry graph queries, hierarchy traversal, single-root and one-Agent/one-responsible-workspace invariants |
| `authorization.py` | Immutable first explicit workspace-authorization-intent prompt, workspace grant parsing, prompt-derived action approvals and use budgets |
| `filesystem_ops.py` | Governed move, recycle, restore and cleanup |
| `context_ops.py` | Shared context persistence, lookup and governance health status |
| `host_policy.py` | Host tool, shell, browser and command intent decisions |
| `visualization.py` | Workspace visualization generation |

The current extraction is incremental. Workspace lifecycle mutations, licensing/LCS, download/network operations and the low-level policy kernel remain scheduled for later separation.

### Global and workspace-local guards

The kernel enforces the global guard before evaluating a workspace-local read
policy. In the current implementation a deployment administrator can provision
`read_policy` on a node in protected registry state. The record contains exactly
two boolean fields, `inbound` and `outbound`. Each side uses the nearest explicit
policy on its own ancestry. The default is shared reading. A denied directory
scope is rejected before a host can search its restricted descendants.

The local guard can narrow a globally allowed action. It cannot grant identity,
claiming, structural changes, protected-file access, permission to invoke a
credential broker, or external write authority. Reading or writing raw registry
state remains protected. The local MCP policy tools require a genuine bound
host session and one exact user confirmation emitted by the tool. The
confirmation binds the actor, session, workspace, settings and current policy
revision. An ordinary Agent needs a main-Agent delegation on its one
responsible node and can manage that node and its descendants. Main Agents may
act on nodes held by their registered subordinates, outside their own
responsible nodes. The remote MCP transport does not expose the editor because
it lacks a trusted prompt bridge. Product runtime roles cannot replace the
global guard. Developer changes use the trusted release process.

Credential traffic restrictions require a separate authenticated broker
admission check, keyed to the requested service or application. Local rules must
never read, supply, select, mutate, or expose the credential itself. The current
workspace read policy does not implement broker traffic admission.

## Dependency rules

1. Domain modules declare their required kernel dependencies in `CORE_DEPENDENCIES` and validate them in `bind()`.
2. Domain modules may call the facade through `self`, but may not import the facade back; this avoids circular imports.
3. Host adapters authenticate the principal and construct a Governance instance. Model-visible tool arguments must never select or elevate an Agent identity.
4. Workspace grants require trusted host-captured user-prompt events from the authenticated session; the first such prompt may grant the specific operation. A remote MCP transport session is not a conversation session and cannot synthesize a user's prompt or authorization.
5. Reads are shared by default except private credential paths. All writes, moves, deletes, restores, downloads and membership changes must pass through the same kernel checks.
6. Each Agent may be a `worktree` member of exactly one workspace node. A workspace may have multiple distinct co-managers. Parent Agents inherit management over descendants without becoming members of each child node; child creation therefore starts unassigned, and main-Agent reassignment replaces the previous responsible membership.
7. Main-Agent administration is authenticated separately; the main identity still cannot read credential files and outbound secret scanning remains active.

## Refactoring sequence

1. Extract authorization and identity without changing public APIs.
2. Extract context and filesystem lifecycle operations.
3. Separate workspace graph queries from lifecycle mutations and the enforcement kernel.
4. Separate LCS/licensing and download/network services.
5. Reduce `governance.py` to a compact facade plus the irreducible enforcement kernel.
6. Add contract tests that run the same permission cases through local MCP, remote MCP and host adapters.

## Compatibility and security gates

- Keep the CLI and MCP tool schemas stable unless a separately reviewed API change is intended.
- Keep the release template self-contained; every runtime module must be included and checked by `release_checks.py`.
- Preserve trusted prompt provenance, immutable first-explicit-authorization-intent workspace grants, create-vs-co-manage grant separation, cross-root rules and main-Agent credential-read denial.
- Run the complete security regression suite and release-template validation after every extraction.
- Never describe an adapter as host-verified merely because its source compiles or its MCP endpoint responds.

## Optional durable memory

See [memory/README.md](kimi-plugin/assets/template/memory/README.md). The archive remains an independently governed source of truth; the local index is rebuildable and must be mediated by the trusted host. The Proton Mail skill is a workflow description, not an authentication mechanism or authorized mailbox connection.
