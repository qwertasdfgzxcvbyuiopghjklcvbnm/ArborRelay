# DeepSeek Harness Adapter (ArborRelay)

This directory contains the **DeepSeek Harness (DSH)** adapter for ArborRelay. It
uses the DSH Cordis Host plugin lifecycle and routes tool calls through the
shared governance kernel
(`adapters/kimi/shared-workspace-governance/governance.py`).

The adapter listens to `tools/pre-execute` for early denial and to
`tools/execute` for a final policy check immediately around dispatch. It uses
the Host-owned `workingDirectory.ensure(exec.agent, exec.signal)` service for
the effective local Session cwd; it never substitutes `process.cwd()`,
model-supplied path fields or the immutable Session-header cwd.

## Host cwd binding

The DSH public base `Agent` interface exposes a Session ID, while the DSH
runtime type augments the execution Agent with its authenticated `session`.
The Host's `workingDirectory.ensure(agent, signal)` service returns the
effective, validated cwd for that exact Session. The official DSH filesystem,
search, Bash and PowerShell tools use the same service before resolving their
work directory.

ArborRelay applies these additional checks:

1. For a ArborRelay-bound Session, require a runtime Agent/Session and a local
   execution environment.
2. Obtain the effective cwd from `workingDirectory.ensure`; require it to be
   absolute, inside the configured ArborRelay root, an existing directory and
   free of symlink/reparse components. Explicitly unbound Sessions configured
   for operator-only pass-through are outside ArborRelay governance and do not
   require a local cwd.
3. Run the shared governance bridge during pre-execute and repeat the decision
   inside the final `tools/execute` dispatch wrapper.
4. Serialize root tool dispatches per Session so concurrent tool calls cannot
   overwrite one another's expected cwd.
5. When the actual filesystem/search/patch executor calls
   `workingDirectory.ensure`, compare its returned cwd with the cwd used by
   the final ArborRelay decision. If a Host directory change raced dispatch, the
   executor receives an error before it resolves or mutates a path.

A Host directory change after the executor has received its cwd does not
retarget that operation: the DSH executor uses the cwd value it already
captured. Non-local execution environments are denied for ArborRelay-bound
Sessions because the local ArborRelay bridge cannot enforce policy inside a
remote execution environment. An explicitly unbound Session may use a
non-local environment only when the operator has opted into
`unboundSessionPolicy: pass-through`; such a Session is outside ArborRelay
governance.

## What this adapter does

- Resolves the governed product root from trusted plugin configuration
  (`workspaceRoot`) or `WORKSPACE_ROOT`; missing configuration fails closed.
- Derives Agent identity only from
  `.governance/state/identity-bindings.json`; the model cannot supply or
  override the bound Agent ID.
- Injects the main-Agent environment only when the **bound** identity appears
  in `mainAgentIds`. Main-Agent status does not bypass private-state,
  credential, architecture, unknown-tool or outbound-secret guards.
- Allows relative file paths only when the Host cwd binding is present and
  validated. Relative paths are normalized by the shared governance kernel
  against the Host cwd, then checked against workspace ownership and protected
  paths. Windows drive-relative paths (for example `C:relative.txt`),
  root-relative paths and file URIs are rejected rather than interpreted
  against a process or per-drive current directory.
- Requires explicit search directories for `glob` and `grep`; a search
  pattern is not treated as a directory.
- Maps DSH's native `apply_patch.input` into the shared patch-path parser.
  Relative patch targets are checked against the same Host cwd and workspace
  policy.
- Keeps Shell execution (`pwsh`, `bash`, `powershell`, `cmd`, etc.) disabled.
  A trusted cwd is necessary but not sufficient for arbitrary command
  execution; a separate reviewed command policy is still required.
- Denies model-controlled `working_directory` changes. Only Host operations
  may change a Session cwd.
- Denies unbound sessions by default. Explicit
  `unboundSessionPolicy: pass-through` is an operator-only escape hatch for
  mixed profiles; those sessions are outside ArborRelay governance, including
  when they use a non-local environment. Dedicated ArborRelay profiles must
  retain `deny`.

## DSH tool mapping

| DSH tool | Governance tool | Notes |
| --- | --- | --- |
| `read`, `read_image`, `read_file` | `read` | Absolute or relative path; relative uses Host cwd |
| `write`, `write_file` | `write` | Workspace ownership and private-path checks apply |
| `edit`, `multi_edit` | `edit` | Workspace ownership and private-path checks apply |
| `apply_patch` | `apply_patch` | Native `input` patch text normalized; every target path is checked |
| `glob`, `grep` | `glob`, `grep` | Explicit `path` required; relative path uses Host cwd; pattern is not a path |
| `pwsh`, `bash`, `powershell`, `cmd`, … | disabled | Shell command policy not yet approved |
| `web_fetch`, `web_search` | `webfetch`, `websearch` | Outbound-secret scan applies |
| `skill`, `todo_write`, `ask_user_question`, `present` | read-class | No file mutation |
| `working_directory` | disabled | Model-controlled cwd changes are denied |
| anything else (`steward_*`, `subagent`, `schedule_*`, …) | unknown | Denied unless independently classified by the shared read-only allowlist |

## Setup

### Option A — Agent preset / scoped profile row (recommended)

Mount this package in the Agent preset used by ArborRelay Sessions. Set
`workspaceRoot` to the ArborRelay product root (the directory containing
`.governance/config.json`). The DSH Session's effective cwd must be inside
that root; otherwise all guarded tool calls fail closed.

### Option B — Profile bundle

Install the directory as a DSH bundle (`plugin_manager install_bundle`). Unbound
Sessions are denied by default. A mixed profile may explicitly opt in to
`unboundSessionPolicy: pass-through`, but those Sessions are outside ArborRelay
governance. Keep `deny` for ArborRelay Agent presets and bind each Session
through the authenticated main-Agent administration flow.

On Windows, if `py -3` resolves to the Microsoft Store stub, set
`pythonCommand` to the full `python.exe` path.

### Configuration

```yaml
- insert:
    - id: shared-workspace-governance
      name: '@local/shared-workspace-governance'
      config:
        workspaceRoot: 'D:/path/to/worktree-product-root'
        unboundSessionPolicy: deny
```

## Verification status (`adapterVerified: true`, `hostVerified: false`)

The adapter's deterministic process/contract tests cover:

- Main and ordinary Agent identity binding; payload identity spoofing is
  ignored.
- Absolute and relative file paths, workspace sibling traversal, protected
  credential/governance files, and symlink/reparse cwd rejection.
- Relative `apply_patch` targets and patch targets outside the assigned
  workspace.
- Missing, non-absolute and out-of-root Host cwd values.
- A cwd change between pre-execute and final dispatch, and a cwd change before
  the actual executor's `ensure` call.
- Concurrent root tool calls in one Session and nested calls inheriting the
  active cwd lease.
- Non-local environments are denied for bound Sessions; explicit unbound
  pass-through remains outside ArborRelay governance. Shell calls remain denied.
- Nested calls must carry the active opaque parent execution token; nested
  calls to a different Session receive their own serialized cwd lease.
- Malformed bridge input, missing governance root and unbound Sessions fail
  closed by default.

These are deterministic adapter/process tests, not live DSH host verification.
Historical adapter/process-test status is recorded in the template manifest.
No verified host version or current public Windows CI result is established by
that manifest. Keep `hostVerified: false` until a real DSH Host
Session with the bundle mounted demonstrates the same cwd binding and
allow/deny behavior end to end.

## Known gaps / follow-ups

1. DSH does expose `agent/pre-step` for pre-request interception and preserves
   `UserMessage.source`, but plugins can construct user-role messages with
   `source.kind: 'user'` and enqueue them through `agent.followup()`. The
   missing capability is a Host-issued, non-forgeable human-UI provenance
   signal bound to the authenticated Agent/session. Ordinary-Agent
   self-claim/co-management therefore remains fail-closed; see Issue #39.
2. `function_id` sharing among multiple main Agents is undecided; the adapter
   trusts only the binding stored by the shared governance core.
3. The adapter spawns one Python bridge process per tool call. A persistent
   sidecar may be considered if profiling shows unacceptable latency.
4. Shell execution remains disabled pending a separate command-policy review,
   including command parsing, chaining/redirection, subprocess escape,
   outbound-secret checks and explicit action approval.
5. The adapter governs only calls routed through the DSH tool lifecycle.
   Native subprocesses, terminals and out-of-band file writes remain outside
   this application-layer guard; do not claim host-wide enforcement.
