# Active implementation ledger

## Clone Factory 2.0 — implemented local milestone; external validation pending

- [x] Audit existing clone setup, catalog, selection resolver, encrypted registry, configuration revisions, control centre and lifecycle before extending them.
- [x] Add exactly ten immutable factory presets to the existing catalog; derive commands, permission names and credential requirements from current manifests.
- [x] Connect the ten presets to the existing private setup, with template preview, checklist, extra-feature selection, cancel and return-to-template controls.
- [x] Persist template identity across registry reload and encrypted configuration snapshots.
- [x] Add plain-text display name, welcome, help introduction and About copy in setup; escape output, bound lengths and reject control characters.
- [x] Propagate identity through tenant settings to existing worker Home/Help/About screens without inheriting controller copy.
- [x] Permit identity changes through the existing owner/revision-checked configuration writer; no competing persistence path.
- [x] Show saved template on existing dashboards and directory cards.
- [x] Exercise focused creation, restart, ownership, validation, snapshot and real disposable-storage transaction tests.
- [x] Normal setup begins with template selection before token request, with token-step Back and an explicit permissions review before final confirmation.
- [x] Add source-step-bound Back/Cancel controls to credential/channel prompts, resumes and validation errors; clear downstream inputs for revalidation without extending draft expiry.
- [x] Add owner-private dashboard identity inputs with preview/confirm/cancel, expiry and revision/generation-fenced canonical saves.
- [x] Add named template workspaces and enabled-observed feature cards, module-specific workflows/requirements, working configuration/diagnostics navigation and fenced optional-feature removal.
- [x] Add validated channel-destination entry through the existing preview/save editor: clone-owned credentials, identity/channel-rights checks at preview and save, pending revisions and existing clear controls.
- [x] Bind Save to an individual preview; keep Cancel usable while remote validation is pending and reject superseded in-flight inputs.
- [ ] Expand other specialized operational editors beyond the existing shared configuration controls; no unsupported per-feature settings are advertised.
- [x] Allow enabled commandless compatibility plugins at clone startup; retain disabled/missing-plugin rejection. Replace FileStore worker command advertising with existing-link guidance.
- [x] Migrate obsolete archive-creation contracts to removal assertions; retain real-storage existing-link delivery, replay, revocation, partial-ledger, attachment and tenant tests. Live Telegram delivery remains unverified.
- [x] Resolve the retirement and integration failure set without restoring removed creation commands or skipping tests.
- [x] Add allowlisted per-clone native/Unicode emoji themes in setup and dashboard identity editing; never reinstate the cancelled global appearance subsystem.
- [ ] Verify dependency- and credential-bearing presets through real Telegram/provider startup in an explicitly authorized environment (not done locally).
- [x] Full green verification of the working tree and a separately exported, selectively staged source tree. Source milestone: `0792185`.
- [ ] Complete external integration validation and remaining specialized editors before claiming the entire requested phase production-verified.
- PR #2 must remain unmerged; publish only verified milestones on `arena/3b91f811-agent`.

Evidence and limitations: [Clone Factory 2.0](docs/CLONE_FACTORY_2.md). Existing unrelated working changes remain preserved; no deployment or production action has been taken.
