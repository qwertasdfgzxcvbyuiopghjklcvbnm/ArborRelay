# Tamper-Evident Audit Chain and Redacted Export Contract

**Status: PROPOSED — design only.**

This document specifies a candidate design for Issue #43. It does not describe current runtime behavior. The existing `audit.jsonl` remains a local append-only-by-convention log; it must not be described as immutable, tamper-proof, or cryptographically authenticated.

## 1. Current state and threat boundary

The current `Governance._audit()` creates JSONL records with a timestamp, event name, Agent ID, and event-specific fields. It appends under the existing OS lock. The current record format has no monotonic sequence number, previous-record hash, current-record hash, chain verifier, crash-recovery protocol, rotation checkpoint, or bounded redacted export.

A local hash chain can detect accidental edits, record deletion, reordering, and truncation when a trusted prior head is available. It cannot protect against a hostile process running as the same OS user that can rewrite the entire file and recompute every hash. It also cannot establish who performed an action if the underlying Agent/session identity was forged. Stronger guarantees require a separately protected signing key or an external append-only anchor, with its own availability and recovery design.

## 2. Compatibility: preserve the legacy log

- Treat the existing `audit.jsonl` as legacy v0.
- Never rewrite or normalize the legacy file in place.
- On explicit activation, create a new v1 chain whose first anchor record contains the SHA-256 digest and byte length of the exact legacy byte stream (or the well-defined empty-stream digest if no legacy file exists).
- Preserve the original legacy file as evidence. The anchor proves which byte stream was present when v1 was initialized; it does not retroactively prove that the legacy log was untampered before that moment.
- Do not silently switch formats during an ordinary append. Activation must be an explicit, reviewed migration with a rollback plan.

A candidate separate file name is `audit.v1.jsonl`; the final name and coexistence rules must be fixed during implementation review. The v0 file remains readable for legacy diagnostics but is not appended after the v1 activation point.

## 3. Canonical v1 record format

Each v1 record should contain:

- `format_version`: exact integer `1`;
- `seq`: a strictly increasing integer, starting with a reserved anchor record;
- `at`: UTC timestamp string;
- `event`: bounded event identifier;
- `agent_id`: authenticated Agent identifier or an explicit system actor;
- `prev_hash`: hash of the previous canonical record (the anchor uses a fixed documented genesis value);
- `hash`: SHA-256 of the canonical record fields excluding `hash`;
- `data`: event-specific, schema-bounded metadata.

Canonical serialization must be deterministic: UTF-8, sorted object keys, fixed separators, no NaN/Infinity, and a documented escaping/number policy. The hash input must include a domain-separation prefix such as `ArborRelay-Audit-v1\0` so the digest cannot be confused with an unrelated hash use. The verifier must recompute the hash from parsed fields and the canonical serializer, not trust the stored hash string.

The anchor record should additionally contain `legacy_sha256` and `legacy_bytes`. Its hash is the starting point for the subsequent event chain. Define exact field sets and maximum lengths before implementation; arbitrary caller-supplied fields must not become an unbounded data channel.

## 4. Append, ordering, and action semantics

- Serialize writers with the existing OS lock (or a dedicated audit lock with a documented lock order).
- Verify the existing chain head before appending. A malformed record, invalid sequence, hash mismatch, or incomplete trailing record places the chain in a degraded state and blocks further v1 appends.
- Use append-only file opening, write the complete encoded record (handling partial writes), flush and call the platform's durable-flush primitive before reporting the append as successful.
- Do not return success for an audit append that failed or whose durability cannot be established.
- Avoid lock-order inversion between the registry lock and audit lock. Document and test one global lock order.

The current audit call sites must be mapped before adopting this format. A security-sensitive mutation must not be reported as successful if its required audit record was not durably written. The implementation must decide whether to use a pre-action intent record plus a post-action outcome record, or another recoverable transaction protocol. Merely adding a hash to the current post-mutation `_audit()` call does not close the crash window between a state mutation and its audit event.

## 5. Verification and degraded-state handling

A verifier should check:

1. UTF-8 and JSON syntax for every line;
2. canonical representation and exact supported field types;
3. sequence continuity, with no duplicate or skipped sequence;
4. previous-hash linkage and recomputed record hash;
5. the first anchor's legacy byte length and digest format;
6. segment/rotation checkpoints, if rotation is enabled.

On any mismatch, preserve the complete original bytes and report the first invalid sequence/byte offset without printing raw record payloads. Do not silently truncate, regenerate, reorder, or repair a chain. Normal appends should fail closed while integrity is degraded.

A separate administrator recovery procedure may create a new explicitly anchored chain after preserving the damaged chain as evidence. It must never erase or overwrite the damaged file. Recovery does not retroactively make the damaged history trustworthy.

## 6. Rotation

Rotation must be a verified checkpoint, not deletion or truncation of earlier evidence.

A candidate protocol is:

- Verify the current segment completely and record its final sequence, final hash, byte length, and SHA-256.
- Flush and close the segment.
- Create the next segment exclusively. Its first checkpoint record binds the prior segment digest and final sequence/hash.
- Atomically update a protected manifest that lists segment order and checkpoint metadata.
- Verify the manifest and the new segment before resuming appends.

If the manifest, prior segment, or checkpoint is missing or inconsistent, the chain is degraded and appends stop. Segment retention/cleanup must be a separate administrator-controlled policy. A first implementation may instead impose a hard size limit and stop appending until an explicit rotation command is available; it must not silently discard old records.

## 7. Bounded redacted export

Export is an administrator-only operation authenticated through the trusted main-Agent/user-admin boundary. It must not be exposed as an Agent-facing tool that returns credentials or unrestricted raw audit content.

The export should:

- verify the complete requested chain/segment range before exporting;
- impose explicit limits on time range, record count, and total bytes;
- include integrity status, chain head, export timestamp, and format version;
- use an allowlist of event metadata fields rather than blindly copying arbitrary `data`;
- recursively redact secret-like keys and values, including passwords, tokens, cookies, API keys, private keys, and authorization headers;
- redact filesystem paths and other location-bearing fields by default;
- never include raw user prompts, credential contents, token material, environment values, or full exception traces;
- avoid placing the export in an Agent-readable workspace by default; destination selection and overwrite behavior require an explicit administrator-controlled path policy.

An export from a degraded chain must either be refused or be unmistakably marked incomplete and limited to a separately verified prefix. It must never be presented as a complete verified audit.

## 8. Required tests

- Empty legacy log and non-empty legacy v0 anchoring, including exact-byte digest verification.
- Canonical serialization stability across supported runtimes.
- Valid append, sequence increment, previous-hash linkage, and durable-write error handling.
- Concurrent writers across threads and processes, including lock-file creation races.
- Tampered field, modified hash, deleted line, reordered line, duplicated sequence, malformed JSON, invalid UTF-8, and incomplete trailing record.
- Crash/fault injection during append, flush, checkpoint creation, manifest replacement, and recovery.
- Rotation with missing, reordered, or modified segments and invalid checkpoints.
- Export limits, secret-key/value redaction, path redaction, unknown-field suppression, and no raw prompt export.
- Ordinary-Agent denial and authenticated main-admin success.
- Failure to append required audit evidence prevents the corresponding operation from being reported as successful.
- Tests documenting that a same-user attacker can rewrite and recompute the entire local chain unless an external trust anchor is configured.

## 9. Decision gates

Before implementation, the project owner must approve:

1. Whether v1 activation is explicit per installation or part of a future managed upgrade.
2. Whether a durable audit failure blocks all governance mutations, and how intent/outcome records interact with existing mutation transactions.
3. Rotation format, retention policy, and operator recovery UX.
4. Whether an external signed anchor is in scope now or explicitly deferred.
5. Which administrator boundary may export records and where exports may be written.

Until these decisions and implementation gates are complete, this document is a proposal only. It does not change the current audit format or claim tamper-evident runtime enforcement.
