# Registry Schema Versioning and Migration Contract

**Status: PROPOSED — design only.**

This document specifies a candidate migration contract for Issue #41. It does not describe current runtime behavior and does not authorize a registry-format change. The current implementation remains the authority until a separately reviewed implementation is merged and existing installations are migrated under an explicit administrator action.

## 1. Current state and scope

The current `Governance._empty_registry()` creates the legacy object:

```json
{
  "agents": {},
  "nodes": {}
}
```

The current `_load_registry()` checks that the registry is a regular non-reparse file without hard-link aliases, requires `agents` and `nodes` objects, and validates the workspace/Agent graph. It does not inspect a schema-version field and does not provide a registry migration/restore command.

This proposal covers only `.governance/state/registry.json`. It does not version or migrate identity bindings, trusted user-prompt records, action approvals, audit logs, shared context, or configuration. Those stores require separate compatibility contracts.

## 2. Candidate version model

- **v0 (legacy):** the `schema_version` key is absent. A structurally valid v0 registry remains readable for diagnosis and existing read-only operations.
- **v1 (candidate):** `schema_version` is the integer `1`, alongside the existing `agents` and `nodes` objects. The first migration should add only this version marker and preserve the complete `agents` and `nodes` values byte-for-byte at the JSON-value level. It must not rename, normalize, reorder, repair, or infer membership.
- **Unknown versions:** any present version that is not an exact supported integer is rejected. In particular, booleans must not pass as integers, and a version newer than the implementation supports must never be downgraded or rewritten.
- **Malformed data:** invalid JSON, wrong top-level types, or a graph that fails current validation is not migratable.

A future schema may introduce stricter field-level validation, but that must be a separately reviewed migration. Do not use this first version marker as an excuse to silently change membership semantics.

## 3. Read and mutation compatibility

1. A missing registry may continue to behave as an empty in-memory registry; merely reading it must not create or persist a file.
2. A valid v0 registry may be loaded for read-only diagnosis while the administrator plans migration.
3. Every operation that can persist a registry mutation must reject v0 until explicit migration succeeds. Current main writes the registry through direct `atomic_json(self.registry_file, ...)` calls at multiple governance mutation sites rather than one dedicated registry-save API. Implementation must first consolidate these writes behind a single `save_registry`/equivalent enforcement function, then place the version gate there; adding checks only to selected CLI commands would leave internal and adapter paths exposed.
4. A read followed by a no-op must not stamp `schema_version`, rewrite JSON, or create a backup implicitly.
5. A valid v1 registry may be read and mutated only after the existing graph validator and all current authorization checks succeed.
6. Unknown versions, corrupt data, invalid graphs, and interrupted migration state fail closed for writes. Do not recover by replacing data with an empty registry.

The current-main review found eight direct `atomic_json(self.registry_file, ...)` persistence sites in `governance.py` (including claim/register/assign/create/release and workspace move/delete/regroup flows). The implementation review must re-enumerate writers after refactoring and prove that no adapter, CLI, MCP tool, installer, or test helper can bypass the common version gate.

## 4. Explicit migration authorization

The proposed command name is `migrate-registry`; it is not implemented and must not be documented as an available command yet.

Migration must be initiated by the trusted main-Agent administrator identity already authenticated by the host. A model-visible `--main`, `--agent-id main`, environment override, or caller-supplied identity is not sufficient. Ordinary Agents must be denied even if they can invoke the CLI directly.

Migration is a one-time, explicit administrative operation. It is not triggered by startup, installation, ordinary reads, package upgrades, or a failed write. The command should report the source version, target version, backup digest, and final verification result without exposing unrelated registry contents.

## 5. Transaction and backup protocol

The implementation should use a crash-recoverable transaction. The following is a proposed sequence; exact APIs must be selected after reviewing the platform-specific filesystem guarantees.

1. Authenticate the main administrator, acquire the registry OS lock, and re-read the source under the lock.
2. Validate the complete v0 JSON structure and current graph invariants. Record the exact original bytes and SHA-256 digest.
3. Recheck the registry, state directory, backup destination, and temporary destination for symlinks, junctions/reparse points, hard-link aliases, and unsafe file types. A path check failure aborts.
4. Create a uniquely named backup inside the private governance state directory with exclusive-create semantics; never overwrite an existing backup.
5. Flush the backup to stable storage where supported, close it, re-open it without following links, and verify both its exact bytes and SHA-256 against the captured source. A mismatch aborts without touching the registry.
6. Write a transaction journal recording the source digest, backup filename/digest, target version, and transaction state. The journal itself must use protected-path checks and atomic replacement.
7. Build the v1 value by adding only `schema_version: 1`. Write it to a unique same-directory temporary file, flush it, then atomically replace the registry.
8. Re-open the registry, verify its version, re-run the complete graph validator, and compare the preserved `agents` and `nodes` values with the pre-migration values.
9. Mark the transaction committed only after read-back verification succeeds. Retain the verified backup; cleanup is a separate, explicit retention operation.

If verification fails after replacement, restore the exact captured source bytes from the verified backup using a new temporary file and atomic replacement, then read back and verify the restored digest. If restoration fails, retain the journal and backup, mark registry writes unavailable, and require administrator recovery. Never silently initialize a new registry.

### Crash recovery

A crash may occur between any two steps. On startup or before any registry mutation, inspect a pending journal under the registry lock:

- If the registry still matches the original source digest, leave the source untouched and require an explicit retry or abort.
- If the registry matches the intended v1 digest and passes full validation, finalize the journal as committed.
- If the registry is neither the original nor the intended verified target, restore only from the verified backup; if that cannot be proven safe, keep writes blocked and preserve all evidence.
- A malformed, missing, mismatched, or link-aliased journal/backup must never be treated as permission to overwrite the registry.

The journal is recovery metadata, not an authorization source.

## 6. Required tests

The implementation must include deterministic fault-injection tests for:

- valid v0 read-only compatibility and mutation denial through every registry-writing entry point;
- successful explicit main-admin migration and ordinary-Agent denial;
- repeated migration of v1 as a safe no-op;
- invalid JSON, missing/wrong `agents` or `nodes`, invalid graph, unknown future version, negative version, string version, and boolean version;
- backup path collision, exclusive-create behavior, backup corruption, digest mismatch, reparse/junction paths, hard-link aliases, and state-directory access failure;
- interruption before backup, after backup, during journal update, before/after atomic replace, during read-back verification, and during rollback;
- rollback restoring the exact original bytes and preserving the backup;
- concurrent registry writers and migration attempts;
- release-template validation and fresh-install behavior after a future v1 implementation is approved.

Tests must prove the registry is unchanged on every aborted pre-replacement path. Post-replacement failures must prove either exact rollback or a persistent fail-closed recovery state.

## 7. Operational and compatibility requirements

- Do not delete backups automatically. Define retention and explicit cleanup only after restore drills and operator review.
- Do not claim that a local backup protects against a hostile process running as the same OS user. Stronger protection requires an independently protected backup or external anchor.
- Do not log raw registry contents, user prompts, credentials, tokens, or secrets.
- Keep the release template's blank registry aligned with the implemented schema only after the migration contract and upgrade path are approved.
- Existing installations must never be silently upgraded by copying a new template over their live state.
- Document only commands and recovery procedures that exist and have passed tests.

## 8. Decision gates

Before implementation, the project owner must approve:

1. Whether v0 remains readable indefinitely or whether a future release may require explicit migration before any use.
2. Backup retention and operator-controlled cleanup policy.
3. The exact administrator interaction and recovery UX, including what happens when automatic crash recovery cannot prove the registry state.
4. The minimum supported filesystem/platform guarantees for exclusive creation, atomic replacement, flush, ACLs, and reparse detection.

Until those decisions and the implementation review are complete, this document is a proposal only. No registry schema migration is implemented by this document.
