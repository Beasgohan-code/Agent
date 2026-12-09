# Clone studio UX increment

## Delivered

### Create with a clear action hierarchy

The template preview now shows the design-to-create journey. Continue is the single primary action; identity editors use compact two-column rows. Extra features and template changes stay separate from the primary action. Cancel remains on its own last row.

Final review emphasizes that creation is deliberate. Create clone is the single primary action, with Edit plugins and Back to permissions grouped beneath it. All callbacks retain the current setup nonce and the existing authorization, expiry, capacity and credential checks. No credentials are rendered in these controls.

### Understand the worker before acting

The dashboard opens with a workspace status and a recommended next step. Guidance prioritizes:

1. Saved stop intent.
2. A failed configuration status.
3. Pending or unapplied configuration revisions.
4. Missing local worker observation.
5. A locally disconnected client.
6. An observed local worker, without claiming provider readiness.

Next steps opens a read-only guide covering personalization, revision application, diagnostics, command discovery, group permissions and lifecycle consequences. The guide uses existing canonical owner-private routing. It does not start workers or change saved configuration.

### Discover commands without executing them

Each visible enabled command gets a tappable detail button, with at most two buttons per row. Pagination still limits the visible command set. The existing detail card shows scope, permissions, dependencies, credential names and capabilities; disabled commands remain excluded and stale command cards are revalidated against the actual observed registry.

Opening a detail card does not execute the command. Scope filters and the dashboard return controls remain available. A scope with no commands now has an explicit explanation instead of an unexplained empty table.

## Verification

- Complete combined working-tree suite: **2,978 passed**, 29.36 seconds.
- Complete isolated selectively staged source suite: **2,896 passed**, 32.08 seconds.
- Targeted creation/dashboard suites passed during development.
- Application compile check and touched-module pyflakes checks passed.
- New regressions cover guidance priorities, private ownership boundaries, read-only browsing, actual command-detail navigation, primary-action hierarchy, nonce retention, unique callbacks, two-column layouts and Telegram's 64-byte callback limit.
- Existing command-card regression updated to require the newly exposed detail button; its disabled-command and cross-owner protections remain unchanged.

The larger working-tree count includes unrelated pending work. It is not the published patch's test count. Diagnostic logs are session-local: `/tmp/studio-ux-working-final.log` and `/tmp/studio-ux-isolated-final.log`.

## Boundaries and next iterations

This is a focused clone-studio UX increment, not a claim that every command reply has been redesigned. The shared command handlers, provider errors, broader worker feature editors and live Telegram appearance still need their own scoped reviews. The guide is not an automated readiness checklist and intentionally does not display fabricated completion ticks or fleet-wide uptime. The setup journey label describes stages, not a persisted cross-restart progress tracker.

No live Telegram calls, deployments or production data changes were used for this verification. Lifecycle confirmations and the audited configuration writer remain unchanged. Unrelated premium, music, packaging and localization work is preserved outside this increment.

## Numbered Wzgram wizard follow-up

Setup panels now display the current phase of the existing state machine:

1. Template
2. Connect bot
3. Design
4. Credentials if needed
5. Channels
6. Permissions
7. Final review

Identity editors share Design; Music consent/session and AI key/model share the credential phase. Optional inputs can be skipped by the existing flow, so phase numbers describe position rather than completed readiness checks. Back navigation updates the displayed phase from actual state. Creation-in-progress is still protected by the existing admission checks; no clickable step-jump controls bypass validation. Managed import starts at Connect bot, while final review still requires explicit Create.

Wzgram remains pinned to `3.1.7`; its public Python namespace is `pyrogram`. The wizard uses its native inline button styles and the existing themed custom-emoji/Unicode fallback layer. Shared wizard Continue, consent and permission actions have primary styling; Back and Cancel remain available through existing nonce-bound routes. Plain intermediate credential/channel transition prompts now use numbered wizard panels too. Error and completed-result messages are not mislabeled as active wizard steps.

Verification: **2,980 passed** in the combined checkout and **2,898 passed** in isolated selectively staged source. The focused setup/UX run passed **132 tests**. Added coverage maps every input phase, keeps secrets out of progress labels, and verifies native buttons with Unicode fallback. Compile, touched-module pyflakes and whitespace checks passed. Session logs: `/tmp/wizard-working-full.log`, `/tmp/wizard-isolated-full.log`.

No live Telegram rendering or deployment is implied. Drafts remain expiring, in-memory sessions, not persistent or resumable across controller restarts. Unrelated pending work remains excluded.

## Context-aware wizard help

The shared step keyboard now includes **Help for this step**. It explains token handling, assistant consent, session safety, provider keys/models, optional log channels, required archive channels and permissions using static copy, without rendering draft credentials. The help panel includes remaining draft time and explicitly states that reading help does not extend expiry or save configuration.

Help provides a native Wzgram **Return to this step** button plus Cancel. Both help and return callbacks include the source step as well as the setup nonce. Once the state advances, obsolete help/return controls are rejected; creation-in-progress does not accept them. Return re-renders the current step through the existing resume implementation, without changing configuration or skipping input validation. Template preview and final-review dedicated keyboards remain unchanged in this increment; help is exposed on shared input/permission keyboards.

Regression holds draft state/expiry constant while opening help, verifies credentials are absent, returns through the existing resume path and rejects obsolete/expired controls. Verification: **2,981 passed** combined checkout, **2,899 passed** isolated audit source; focused setup/UX suite **133 passed**. Compile, touched-source pyflakes and staged whitespace checks passed. Logs: `/tmp/wizard-help-working.log`, `/tmp/wizard-help-isolated.log`. No live Telegram or production calls; unrelated pending changes preserved.
