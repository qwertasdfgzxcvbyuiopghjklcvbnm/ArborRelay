# ArborRelay Upgrade, Backup and Rollback Procedure

This document describes a conservative operational procedure. It does not imply that every schema migration, backup command or audit-export feature is already implemented.

## Before upgrading

1. Stop active ArborRelay host processes and remote MCP deployments.
2. Create a full backup of the project tree and the entire `.governance` directory. The governance directory may contain private credentials; store backups encrypted and restrict access to the user/administrator.
3. Record the current ArborRelay commit/release, the target commit, the installed adapter versions and the current repository/working-tree state.
4. Verify that the backup can be read and that the project root has sufficient free space.
5. Never overlay a release template onto a non-empty user project. Use the reviewed installer/update path and preserve user-owned files.

## Upgrade

1. Review release notes and the full source diff.
2. Back up before any operation that changes governance state or user data.
3. Deploy application files while preserving user-owned project files and credential material.
4. Run the full security regression suite and release-template checks.
5. Run the supported governance status/verification commands and inspect all consistency problems.
6. If a release requires a registry or policy migration, stop and use only a migration procedure explicitly implemented and documented for that exact version. Do not infer that a migration command exists from this guide.
7. Verify local/remote MCP authentication and each host adapter separately.
8. Do not set `hostVerified=true` until the real-host verification matrix is completed.

## Rollback

1. Stop ArborRelay processes before restoring files.
2. Restore application code to the previous known-good release.
3. Do not run older code against newer governance state unless that version explicitly supports it. If compatibility is uncertain, preserve the current state and stop rather than attempting an in-place downgrade.
4. If governance state must be restored, first preserve a separate copy of the current state, then restore the selected backup through a reviewed administrator procedure.
5. Restore project files and credential backups separately; never copy credential contents into issue reports, audit exports or shared context.
6. Run the security regression suite, release checks and governance status before reconnecting Agents.
7. Revoke and rotate any credentials that may have been exposed during the failed deployment.

## Operational controls

- Backups containing credential material must be encrypted and access-controlled.
- Application updates must not overwrite user project files or silently rewrite governance state.
- Unknown or incompatible governance state must fail closed rather than being silently normalized into broader permissions.
- Adapter presence, process-level tests and live-host enforcement are separate evidence levels.
