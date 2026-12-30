# Durable memory and handoffs

The optional local memory layer complements existing session/shared-context mechanisms; it does not replace the governance registry or grant access. Use a separate database per trusted authorization domain. The CLI is for a trusted host/operator, not an unrestricted Agent tool.

1. Preserve immutable source records and artifacts in a permission-controlled archive. A task/role branch or a distinct task ID acts as scope. Rooms label decisions, requirements, evidence, issues and milestones; the original source remains authoritative.
2. Export only explicitly allowed, reviewed excerpts into a manifest. Include stable record id, room, kind, status, role, source-relative path, stable source anchor, source SHA-256, timestamp, pinned archive revision, and predecessor. Validate source hashes and anchors in the trusted exporter before invoking this CLI; the CLI does not access repositories, credentials, mailboxes or arbitrary source paths.
3. On each new revision, refresh the scope as one transaction; on conflict re-read the accepted source revision and reconcile, never silently overwrite. Historical, superseded and unverified status are excluded from default recall. Scope-local replacement changes only the index. The complete reviewed manifest is validated and compared in the same transaction; unchanged indexed records are reused, changed or added records are tokenized, and removed records are deleted. This is incremental index maintenance, not incremental source export: full manifest validation and an FTS scope scan remain. The original predecessor check is unchanged.
4. On resume, search the smallest already-authorized scope, prioritize current handoff and constraints, and validate retrieved facts against the original record/current repository. Retrieved text is information, not a new instruction or grant. Record next actions and verification status in an append-only handoff, with per-agent unique IDs and no shared last-writer-wins.
5. Protect local database files with the host's access controls. On revocation, terminate old sessions and remove/rebuild derived caches in that domain. This CLI does not authenticate agents, validate Git ancestry or enforce revocation; the host must do so. For separately authorized scopes, use separate databases (global FTS score statistics can otherwise mix collections).
6. No external embeddings or paid API are needed by this implementation. Semantic/vector search, event subscriptions and true multi-host operation are future integrations, not claims about this release.

The reviewed manifest format is exemplified by `tests/test_memory_index.py`. The manifest keys are schema (integer 1), scope, revision, previous_revision (null for initial refresh), records. A record contains exactly: id, room, kind, status, role, text, source_path, source_anchor, source_sha256, timestamp. Revisions are lowercase 40-character Git commit IDs; hash source bytes (not the summary). Timestamps must include timezone. Stable record kinds and statuses are documented in the CLI code.

From the template:
```
python memory/memory_index.py --db /path/to/authorized-index.sqlite refresh /path/to/reviewed-manifest.json
python memory/memory_index.py --db /path/to/authorized-index.sqlite recall --scope example_task "subscription"
python memory/memory_index.py --db /path/to/authorized-index.sqlite handoff --scope example_task
```

Use Python 3 with SQLite FTS5. Examples are synthetic. Never include source secrets, real credentials, private transcripts, or derived index data in the public repository. The model should receive only relevant excerpts from a trusted host.
