# ArborRelay development snapshot

This is a source-available development release. It is not a hosted service or a hardened security boundary. Start with a disposable, empty workspace and validate the real host adapter before trusting it with data. Do not reuse production keys, workspaces, or registry state from a previous installation.

- Complete governance source, blank templates, platform adapter code and regression tests are included.
- Local regression: `python -B -m unittest discover -s tests -v`, 170 tests passed (Linux). `python -B kimi-plugin/assets/template/release_checks.py` passed. The suite covers synthetic fixtures; Windows DPAPI/real native host events and production load have not been validated by this release run.
- No original history, private CI configuration, internal reports, private account details or real workspaces are shipped. Only synthetic account placeholders and empty installation/registry templates exist. The previous localized README translations are deferred pending review of revised instructions.
- Product name and per-product config/env namespace changed. Data model protocol fields (e.g. `worktree_id`) retain their original semantics. No in-place migration is implemented. Do not mix this version with an existing installation.
- The project is licensed under the ArborRelay Combined License, based on MITNC-1.1 with a permanent named-party exclusion in addition to the conduct-based exclusions; this is a custom source-available license, not OSI open source. External dependencies, host platforms, and any independently licensed third-party material retain their own terms. This bundle does not include third-party dependency binaries. Reference texts: MITNC-1.0 and MITNC-1.1, fixed source https://github.com/the-shop/mitnc/tree/ae1b101db4b537710ae8634c95a265a903932d22 ; the effective license is LICENSE, not either reference alone. The combined condition is custom and has not been reviewed by legal counsel.

## Post-publication audit and optional modules

The public snapshot was cloned without credentials; all 128 original file blobs matched the reviewed tree, and its 170 tests passed from the fresh checkout. This follow-up adds the optional local index and memory-recall and Proton Mail skills. Full existing + memory tests (178) passed; three additional CLI, license and skill package checks passed separately (181 total). No live Proton account, native viewer, real multi-Agent cluster or production credential store was used or verified. No independent legal opinion is claimed.
