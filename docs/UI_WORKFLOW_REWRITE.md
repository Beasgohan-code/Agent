# Bot UI and workflow rewrite

## Decision and boundaries

Replace piecemeal UI adjustments with complete, testable user journeys. This is a staged rewrite of existing presentation and command flows, not permission to replace every service at once. Status: **planned; implementation not complete**.

Preserve stored files, issued tokens, legacy redemption/revocation, tenant isolation, premium limits, plugin approvals and group slots. Keep mandatory moderation available. Do not add slash-command buttons, Copy /command shortcuts, a theme/appearance settings subsystem, duplicate registrations, or new dependencies just for styling. Do not merge/deploy as part of this work.

## Information architecture

- Controller home: existing bot identity and primary Add me / Help / Support / Updates / Owner entry points. No repository promotion on start.
- Worker home: identity of selected tools, one-sentence purpose, useful next step, tool navigation. Do not imply that registered commands are authorized or ready.
- Help: module hub → relevant feature → usage and examples. Group features remain under Group management; Music keeps useful functional controls.
- Settings: show current persisted state, its scope and the effect of a change. Distinguish controller, bot, user, group and channel settings.
- Results: state what was confirmed, what remains unknown and what the user can do next.
- Legacy maintenance: label old file-link controls clearly; preserve access and revocation without advertising retired creation commands.

## One screen contract

Use the existing Screen, panel, Table and keyboard builders. Avoid a parallel renderer or state store.

1. Short task-oriented title.
2. One sentence explaining the current state.
3. Only task-relevant content: examples for help, current values for settings, confirmed outputs for results.
4. A specific next step or recovery action.
5. Optional limitation text where it matters, not a repeated wall of generic warnings.
6. A small semantic keyboard: navigation or actual verified actions, never a grid of slash commands.

Keep native rich headings/tables and complete box-free HTML fallback. Escape user/provider text. Do not communicate meaning through emoji/color alone. Preserve Unicode fallback, full labels and clickable first-name mentions where required. Use existing tested transports; never retry an uncertain remote mutation just to redraw a card.

## Interaction/state contract

Every journey must account for:

| State | Required behavior |
| --- | --- |
| Empty | Explain what is absent and provide one actual supported next step. |
| Unknown/unavailable | Do not substitute zero, disabled, ready or success for missing evidence. |
| Invalid input | Focused syntax, one realistic example, no remote mutation. |
| Pending | Show only measured progress; cancellation requested is not cleanup complete. |
| Confirmed | Describe only acknowledged/durably confirmed effects. |
| Partial | Separate confirmed, unconfirmed and unattempted work; no rollback claim. |
| Denied | Explain the needed role/context without disclosing private data. |
| Stale callback | Refuse safely and offer reopening the current panel. |
| Destructive | Specific consequence, fresh authority checks and bounded single-use confirmation where appropriate. |

Callbacks take actor identity from the clicker, not the displayed message sender. Recheck runtime, tenant, live rights and current policy at mutation boundaries. UI availability is never authorization. Maintain existing ownership-aware action/deep-link routing and scoped durable services.

## Sequential implementation plan

### 0. Inventory and baseline — next

Inventory existing commands/screens/callbacks by actual module and runtime variant. Record owner, scope, inputs, outputs, effects, empty/denied/error states and tests. List missing journeys separately from visual problems. Existing full-suite runs are a baseline, not a visual audit.

### 1. Linkshare end-to-end — partly implemented

Already implemented: channel generation cards, batch summaries, paginated channel settings/actions, normal/request bot-link delivery, manual/auto approval, legacy access preservation and standalone batch registration.

Still to rewrite/review: recipient /start screens; legacy /links and /revoke; mutation confirmations and refreshed-state presentation as one coherent flow. Audit all result copy against persisted/remote behavior. Verify missing delegated-admin and required-subscription controls before representing them as available. Combined-runtime batch ownership transfer is a functional gap, not a cosmetic fix.

### 2. Home/help/navigation

Rewrite worker landing pages and module hubs to prioritize tasks rather than command catalogues. Keep command-wise examples in help text. Remove stale Linkshare file-sharing copy. Keep selection/registration filtering, unknown availability and group hierarchy. Preserve validated old navigation callbacks while new screens replace their entry points.

### 3. FileStore and personal job workflows

Review archive single/batch creation, recipient delivery, missing files, cancellation, cleanup and job history. Preserve existing FileStore-only versus combined command ownership. Do not rename it Linkshare or change link permissions for visual consistency.

### 4. Remaining modules one journey at a time

Review Encoder, Leech, Renamer, Post maker, Music and AI, then group feature subpanels and owner/clone/premium controls. Respect activation, credential ownership and personal settings boundaries. Music button labels must represent actual supported actions. AI status may describe processing but never hidden reasoning.

### 5. Cross-flow acceptance

Check Home/Back behavior, pagination bounds, stale callbacks, confirmation expiry/replay, long/Unicode/HTML-sensitive labels, native rich transport and HTML fallback. Regenerate existing offline preview fixtures. Live Telegram appearance and provider behavior require a separate authorized smoke test; do not present mocks as live proof.

## Completion gate for each slice

- Reproduce concrete issue with a regression test before changing behavior.
- Edit existing handlers/builders; extract shared infrastructure only for demonstrated repeated need.
- Verify real disposable storage for persistence/concurrency/tenant claims.
- Run focused tests, static/whitespace checks, exact selective-patch full suite and full working-tree suite.
- Update existing offline preview when its rendered content changes.
- Stage only reviewed task changes; preserve unrelated work.
- Publish a bounded progress update with exact gaps and evidence. Never claim all commands are polished from a local slice.

## Initial review observations (not an exhaustive audit)

- Worker UI already has shared builders; a second rendering framework is unnecessary.
- Worker home still mixes task navigation with a command-oriented summary table; evaluate simplification in phase 2.
- Linkshare profile text still describes file sharing despite the channel migration; correct with its journey rewrite.
- Functional reference-parity work and visual polish have been interleaved. Keep their acceptance tests separate to prevent UI copy from implying unimplemented admin/subscription features.
- Full repository contains unrelated in-progress changes. No broad rewrite, reset, bulk staging or deletion is authorized by this plan.

## Implementation evidence

- Recipient channel `/start` presentation rewritten: distinct normal/request cards,
  escaped channel titles, expiry/access semantics, clickable in-message invite,
  unavailable/private-context recovery and honest unconfirmed state. Existing
  access checks reused; no slash-command buttons. Exact/full suites: 2,812/2,894
  passed, no skips. This is not live Telegram visual validation or completion of
  the remaining journeys. See NATIVE_BOT_MODES for evidence and limitations.
