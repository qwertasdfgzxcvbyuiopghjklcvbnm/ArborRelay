# ArborRelay development snapshot

This is a source-available development release. It is not a hosted service or a hardened security boundary. Start with a disposable, empty workspace and validate the real host adapter before trusting it with data. Do not reuse production keys, workspaces, or registry state from a previous installation.

- Complete governance source, blank templates, platform adapter code and regression tests are included.
- Local regression: `python -B -m unittest discover -s tests -v`, 170 tests passed (Linux). `python -B kimi-plugin/assets/template/release_checks.py` passed. The suite covers synthetic fixtures; Windows DPAPI/real native host events and production load have not been validated by this release run.
- No original history, private CI configuration, internal reports, private account details or real workspaces are shipped. Only synthetic account placeholders and empty installation/registry templates exist. The previous localized README translations are deferred pending review of revised instructions.
- Product name and per-product config/env namespace changed. Data model protocol fields (e.g. `worktree_id`) retain their original semantics. No in-place migration is implemented. Do not mix this version with an existing installation.
- The project is licensed under the ArborRelay Combined License, based on MITNC-1.1 with a permanent named-party exclusion in addition to the conduct-based exclusions; this is a custom source-available license, not OSI open source. External dependencies, host platforms, and any independently licensed third-party material retain their own terms. This bundle does not include third-party dependency binaries. Reference texts: MITNC-1.0 and MITNC-1.1, fixed source https://github.com/the-shop/mitnc/tree/ae1b101db4b537710ae8634c95a265a903932d22 ; the effective license is LICENSE, not either reference alone. The combined condition is custom and has not been reviewed by legal counsel.

## Post-publication audit and optional modules

The public snapshot was cloned without credentials; all 128 original file blobs matched the reviewed tree, and its 170 tests passed from the fresh checkout. This follow-up adds the optional local index and memory-recall and Proton Mail skills. Full existing + memory tests (178) passed; three additional CLI, license and skill package checks passed separately (181 total). No live Proton account, native viewer, real multi-Agent cluster or production credential store was used or verified. No independent legal opinion is claimed.

## Context and filesystem reliability patch
- Context saves use a bounded redo journal under the existing registry lock. A subsequent authorized context API call finishes an interrupted materialization; the legacy markdown, metadata and session index remain compatible. A save exceeding the existing index size limit is rejected before committing. This covers process interruption, not a power-loss durability guarantee; the index still needs a scalable replacement.
- Ordinary moves reject existing destinations. Recycle the destination explicitly before replacing it. Restore checks the recycled item before displacing the destination and attempts to roll back the displacement if the same-volume rename fails. Full filesystem crash recovery is not yet implemented.
- The local visualization server follows the configured workspace folder, distinguishes directory nodes from ordinary files, and stops polling disconnected clients.
- Platform access depends on third-party host capabilities; no license or security policy is relaxed.
- Registry traversal builds a fresh adjacency map per traversal and scans node membership once for related roots. No authorization result is cached across registry revisions.
- Memory handoff retrieval interleaves record categories so a long rule history cannot crowd out the latest checkpoint. It is not a complete list of governing rules.

## Incremental reviewed memory index
- Complete manifests still use predecessor checks and one SQLite transaction. New and altered records are tokenized, unchanged rows are reused, and deleted records leave no searchable terms. Missing, orphaned or duplicate term entries are repaired within the refreshed scope. Full manifest validation and scope scans remain; same-source review revision changes and real cluster performance are not implemented by this patch.
- The regression verifies 1,000 synthetic records with one replacement, one removal and one addition: tokenization falls from 1,000 records to 2. Scope isolation, fresh-index recall equivalence, rollback and stale-writer checks are covered. The full local suite passed 192 tests.
