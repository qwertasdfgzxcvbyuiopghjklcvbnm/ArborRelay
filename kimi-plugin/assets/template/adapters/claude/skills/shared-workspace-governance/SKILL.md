---
name: shared-workspace-governance
description: Govern shared ArborRelay reads, first-explicit-authorization-intent-prompt workspace claims and co-ownership, hierarchical writes, recycle bins and cross-platform handoffs.
---

> **Historical technical reference only.** The ArborRelay combined license takes precedence. No operation or delivery involving an Excluded Party is authorized. Do not use this document as current installation guidance.


# ArborRelay Shared Workspace Governance

Read `AGENTS.md`, `宪法.md` and `AUTHORIZATION_MODEL.md` before making changes. Use only the trusted Agent identity bound to this host session.

- Ordinary project files across the ArborRelay root are readable by default. Cross-Agent reading is intentional; only explicit private credential paths are excluded.
- The sole source of ordinary-Agent workspace membership and workspace-creation rights is the first trusted user prompt in the authenticated host session that clearly expresses workspace-authorization intent (grant or denial), not necessarily the first chat message. Earlier ordinary discussion, questions and hypotheticals do not consume that position. It must be captured from a trusted host prompt-submit event and stored immutably with the real session and Agent identity.
- `claim --name <existing-workspace>`: if the first trusted prompt expressing explicit workspace-authorization intent explicitly names and authorizes that workspace, join it as a `worktree` co-manager. No main-Agent approval is required.
- `claim --name <new-workspace>`: requires an explicit workspace-creation grant in the first trusted prompt expressing workspace-authorization intent.
- `create-workspace` and regroup-created intermediate nodes also require authorization in the first trusted prompt expressing workspace-authorization intent.
- `assign` cannot originate permission. If used for another Agent, the trusted authorization record must name both the target Agent ID and workspace.
- Later prompts, Agent paraphrases, model-controlled prompt arguments and model-selected Agent IDs are never authorization evidence.
- If this Claude surface cannot provide a trusted raw prompt event sufficient to identify the first explicit workspace-authorization-intent prompt, claim/create/assign/regroup must fail closed. Standard remote MCP does not carry the original user chat prompt; do not work around this by copying it into tool arguments.
- Use `check` before writes, `recycle`/ `restore` for recoverable file changes, and `verify` after structural changes.
- Never read or disclose passwords, tokens, cookies, recovery codes or private keys. Never write secrets into shared context or audit logs.
- ArborRelay governs only operations routed through its tools and hooks. It is not an OS sandbox; report host event dispatch as unverified until actually tested.
