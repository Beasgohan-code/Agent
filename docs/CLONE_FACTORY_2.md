# Clone Factory 2.0: implementation status

Status: **local implementation milestone; external integration validation pending**. This extends existing clone infrastructure, not a second launcher, registry or configuration writer. PR #2 must remain unmerged.

## Catalog and capability honesty

`agent/modules/clone/catalog.py` defines ten immutable factory presets:

| Template | Explicit optional modules |
| --- | --- |
| FileStore Pro | filestore (previously issued link delivery only) |
| Media Downloader | leech |
| Encoder Studio | encoder |
| Music Assistant | music |
| Group Guardian | moderation |
| Community Manager | moderation, postmaker |
| AI Assistant | ai_agent |
| Link Sharing Hub | linkshare |
| Creator Studio | encoder, postmaker |
| Meiko All-in-One | filestore, leech, encoder, postmaker, linkshare, moderation, music, ai_agent |

Mandatory group core still comes from the existing policy. Renamer is deliberately excluded: its manifest does not declare clone compatibility. Catalog projections use registered manifests and the existing selection resolver; command priorities are filtered against actual registration. Passing an enabled-plugin set filters projected commands and requirements. Preview readiness is unknown, never fabricated as healthy.

FileStore Pro does **not** restore new uploads, archive creation, get/batch/custom_batch archive generators or watchers. Startup now accepts enabled commandless registrations, and worker help uses compatibility-only guidance. Missing or disabled selected plugins still block startup. Existing-link delivery is not verified live end to end. Link Sharing Hub's channel batch is a separate existing implementation and is not retired.

## Implemented flow

Normal flow is template selection → secure token verification → preview and optional identity/extra-feature edits → existing credential/channel collection → explicit permissions review → final review → existing create/start/rollback → existing dashboard. Token-step Back returns to template selection before credentials are supplied. Existing direct private token entry and explicit managed-import consent remain backward-compatible token-first paths; they do not silently select a template.

The existing owner-private nonce/expiry/entitlement gates protect new callbacks too. Templates display a description, manifest-derived permission/credential names and a setup checklist. They do not claim those external requirements are satisfied. Template Back returns to the ten-template picker. Identity inputs support Back and default restoration; all drafts retain the existing ten-minute lifetime and cancellation behavior. Extra features use the existing validated selection editor. The permissions review derives requirements from the current selected modules, including extra features, rather than merely the initial preset. Out-of-order Create callbacks cannot bypass it. Back from final review returns to permissions; Back from permissions returns to features. Credential/channel prompts, resumes and validation errors now expose Back/Cancel. Back is bound to the source step and clears downstream credentials/channel inputs for revalidation, retaining only the verified bot token and earlier necessary inputs. It does not extend expiry or echo credentials. Text submission supplies Continue for validated inputs.

## Identity and persistence

`Clone` adds `factory_template`, `welcome_text`, `help_text`, `about_text` and `presentation_style`, with backward-compatible defaults. Existing `name` is the display name. Registry decoding and revision snapshots preserve these fields. Metadata/text are not secrets and are not individually encrypted in registry rows; token/API/session encryption remains unchanged. Revision snapshots remain encrypted by the existing repository.

The manager rejects unknown template IDs and malformed identity text before worker construction. Display names are limited to 80 characters; other copy to 1000. Text is plain text, not HTML: worker Home, Help and About escape it before rendering. Identity travels through clone-specific settings into the existing theme object. It never provides authority, modifies Telegram's BotFather profile, copies parent identity or broadens command visibility.

The canonical revision-aware configuration writer accepts identity fields. It still checks actor, expected revision and saved configuration validity. Existing-clone Configuration now offers the identity and emoji-theme editors. They collect only bounded plain copy into an expiring in-memory draft, render a preview, and require an explicit Save callback. Saves fence owner, configuration revision and lifecycle generation through the canonical writer. They create pending revisions, never imply worker application, and require separate Reconcile. Navigation away cancels message capture; setup and dashboard edits cannot capture the same text. Expired/replaced drafts, foreign actors and stale configuration cannot overwrite committed copy. Common token/API-key shapes and the clone’s known credentials are refused as presentation text before preview; best-effort message deletion is not a guarantee of Telegram history erasure. An allowlisted native/Unicode emoji theme is persisted per clone and editable in setup or through the same dashboard preview/save path. It changes only that worker’s emoji rendering, not global styles, authority or command registration. There is no new global appearance settings subsystem.

## Dashboards and observations

Existing clone dashboards and directory entries show the saved template. Each template workspace exposes only feature cards supported by an enabled observed local registry. Cards reuse the existing module-specific workflow instructions and display actual registered commands, declared permissions and configuration/credential names, never credential values. Stopped/off-controller workers do not acquire invented feature cards from their preset.

Cards link to working Configuration and Diagnostics views. Optional-feature removal has explicit preview/confirmation, owner/revision/generation fences, canonical desired-configuration writes and separate reconciliation. Mandatory group core cannot be removed. Removing the last optional feature uses the tiny profile rather than inheriting the parent selection. Removing AI/Music clears unused desired credentials but does not erase encrypted revision history. Specialized operational editors beyond these shared controls are not implemented or advertised.

Unknown/off-controller telemetry remains unknown. No provider readiness, CPU/RAM usage or fleet-wide health is inferred from a catalog or saved record. The plugin-runtime inventory distinguishes dispatcher handlers from gated routes, so deep-link-only compatibility modules can be switched without detaching shared controller routing. Registration, not a fabricated slash-command count, describes installed functionality.

## Tests and release gate

Catalog, wizard navigation, theme and feature cards/removal tests were exercised red-first. Coverage includes all ten template workspaces, disabled/foreign/stale callbacks, maximum-size callback payloads, malformed copy, token redaction, encrypted snapshot reload and real transaction owner/revision fencing. Existing-link delivery tests retain replay protection, tenant isolation, selected-ID order, atomic use caps, revocation, partial-copy accounting and attachment handling. Test fixtures seed previously issued records via retained storage primitives; no public creation path was restored.

The obsolete creation tests were migrated intentionally to the user's permanent-removal contract: absent commands/parsers/watchers, no collector state, no upload copies and no new archive records. Generic native URL-button and stored-attachment behavior remains tested independently of retired creation cards.

Verified source milestone: `0792185`. Full working-tree suite: **2956 passed**, no skips. A separate clean directory exported from the selectively staged source (excluding unrelated pending music/premium work) passed **2874 tests**, no skips. The first isolated run caught a stale generated UI preview; it was regenerated from that exact source and the entire isolated suite rerun green. Local worker startup uses test doubles where credentials/network are involved: this is not live Telegram/provider proof. No production storage, provider, Telegram or connected-app mutation was performed. Static checks cover changed implementation/test files and whitespace. Remaining external validation and deeper specialized editors are tracked in root `TODO.md`.


## Publication boundaries and remaining work

This milestone intentionally excludes unrelated pending premium-policy changes, broader assistant-session format support, music changes, language files, packaging and other working-tree edits. The committed session verifier therefore retains its existing accepted format. Never infer that an unrelated dirty feature was published because the combined local suite also passes.

No Telegram bot, assistant account, channel, AI provider or live mobile client was contacted for verification. Session/API-key templates retain their deployment, consent and provider requirements. Workers still share an in-process runtime; this is not an OS isolation claim. Drafts expire in memory and are abandoned safely on controller restart; durable cross-restart onboarding is not implemented. The shared configuration controls are functional; additional specialized operational editors are still explicitly outstanding. No production-readiness, live voice-playback or full external-integration completion claim is made.


## Follow-up: verified channel-destination editor

Configuration now supports entering a log channel, plus an archive channel only
when the clone selects FileStore. This extends the same non-secret input draft,
preview/cancel UI and canonical configuration writer, not a second settings store.
Existing Clear controls remain the way to unset a destination.

At both preview and Save, the existing bounded setup transport uses **that clone's
own token** to confirm bot identity, the exact requested channel, saved-owner and
bot administration, and the bot's posting permission. A successful preview is
not a durable authorization grant: Save checks again, then the writer fences
owner, desired revision and lifecycle generation. Rights can still change after
verification; the saved destination is not a future-delivery guarantee. Reconcile
remains separate, and no test message or archive creation is performed.

Each new input invalidates earlier Save buttons before asynchronous work starts.
Preview nonces rotate, overlapping checks cannot replace newer input, and Save
checks that its preview did not change during validation. A separate draft-bound
Cancel remains usable during remote checks; cancellation, navigation, expiry and
replacement prevent delayed validation from publishing an actionable preview.
No new editor draft is durable across a controller restart.

Coverage uses mocked Telegram responses and real disposable storage: malformed
IDs, wrong bot/channel identity, wrong chat type, missing administrator/posting
rights, rights lost before Save, foreign/group callers, unsupported destinations,
superseded inputs, stale Save controls and in-flight cancellation. This is not
live Telegram/channel-rights proof. Follow-up verification: **2969 passed** in the combined working tree and
**2887 passed** in a separate clean export of the selectively staged source,
both with no skips. Static checks and whitespace checks passed. Previous
milestone counts above remain historical evidence for their named commit.
