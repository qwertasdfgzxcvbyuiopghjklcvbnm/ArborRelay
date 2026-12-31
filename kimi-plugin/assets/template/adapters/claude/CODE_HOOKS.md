> **Historical technical reference only.** The ArborRelay combined license takes precedence. No operation or delivery involving an Excluded Party is authorized. Do not use this document as current installation guidance.

# Claude Code Local Hook Integration

This file covers Claude Code's local project hooks. It is separate from the Claude web/mobile remote MCP connector.

## Install the hooks

1. Copy the `hooks` object from `hooks/hooks.json` into the project's `.claude/settings.json`. Merge with existing settings; do not overwrite user configuration.
2. Confirm the `PreToolUse`, `UserPromptSubmit` and `Stop` hooks point to the ArborRelay template paths.
3. Start a new Claude Code session after installing the hook. The hook records each trusted UserPromptSubmit event. Governance latches the first event that clearly expresses workspace-authorization intent; ordinary discussion, questions and hypotheticals do not consume that position.
4. Inspect `.governance/state/user-prompts.json` only through trusted administrative tooling; do not expose its contents as a model-visible authorization API.
5. Verify that the same real host session ID captured by the hook is passed to the ArborRelay governance process as `WORKSPACE_HOST_SESSION_ID` (or the host-bound `WORKSPACE_SESSION_ID`). If this session propagation is not configured and tested, claim/create must fail closed.

The hook records raw prompts with the authenticated host session ID. Governance preserves both the first chat message for audit and the immutable first authorization-intent prompt/digest. Later events cannot replace or expand the latched workspace grant.

## Important boundary

A hook configuration file does not prove that Claude Code dispatched the event. Run a disposable end-to-end test:
- The first trusted prompt expressing explicit workspace-authorization intent (not necessarily the first chat message) authorizes and names an existing workspace; claim should add the Agent as a co-manager.
- A later prompt naming another workspace must not expand the grant.
- The first trusted prompt expressing explicit workspace-authorization intent that authorizes and names a new workspace should allow that creation only.
- A session without the UserPromptSubmit record must deny claim/create.
- A different Agent ID or session ID must be rejected.

Do not simulate the hook by manually executing the script with model-provided prompt text. ArborRelay hooks are host integration controls, not OS-level security boundaries. A process with unrestricted access to the same OS account may be able to bypass local controls; use OS isolation for hostile workloads.
