"""Real controller routing, tenant-specific registry observations and safe private UI."""
import asyncio
from types import SimpleNamespace

from agent.modules.clone.store import Clone
from agent.platform.manifest import PluginManifest, PluginRegistry
from test_clone import build, TOKEN_A, TOKEN_B, MEMBER, OWNER, FakeMessage, FakeQuery


def private_query(data, uid=MEMBER):
    query = FakeQuery(data, uid=uid)
    query.message.chat.id = uid
    return query


def test_mybots_links_to_individual_dashboard(tmp_path):
    async def scenario():
        ctx, _, handlers = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A, name='First', selected_plugins=('encoder',)))
        message = FakeMessage('/mybots')
        await handlers['mybots'](None, message)
        buttons = [b for row in message.markups[-1].inline_keyboard for b in row]
        assert 'cc:111111111:home' in [b.callback_data for b in buttons]
    asyncio.run(scenario())


def test_dashboards_keep_records_separate_and_hide_secrets(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        store = ctx.clones._store
        store.add(Clone(111111111, MEMBER, TOKEN_A, name='First <bot>', selected_plugins=('encoder',), storage_channel=-100111))
        store.add(Clone(222222222, MEMBER, TOKEN_B, name='Second', selected_plugins=('ai_agent',), ai_api_key='NEVER_RENDER', ai_model='private-model', log_channel=-100222))
        for bot_id, own_name, other_name in ((111111111, 'First', 'Second'), (222222222, 'Second', 'First')):
            query = private_query(f'cc:{bot_id}:home')
            assert await ctx.actions.dispatch(None, query)
            assert query.edits
            text = query.edits[-1][0]
            assert own_name in text and other_name not in text
            assert TOKEN_A not in text and TOKEN_B not in text and 'NEVER_RENDER' not in text
            assert '<bot>' not in text
            assert 'Not observed in this controller' in text
            assert 'Unavailable' in text
            for row in query.edits[-1][1].inline_keyboard:
                assert len(row) <= 2
    asyncio.run(scenario())


def test_control_centre_refuses_other_owners_controller_owner_and_group_origin(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A))
        for uid in (999, OWNER):
            query = private_query('cc:111111111:home', uid)
            await ctx.actions.dispatch(None, query)
            assert not query.edits
            assert query.answers[-1][1]
        query = private_query('cc:111111111:home')
        query.message.chat.id = -100
        await ctx.actions.dispatch(None, query)
        assert not query.edits
        assert query.answers[-1][1]
    asyncio.run(scenario())


def test_live_registry_and_disabled_plugins_match_actual_worker(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A, selected_plugins=('encoder',)))
        registry = PluginRegistry()
        async def handler(*args):
            pass
        registry.register(PluginManifest(slug='encoder', name='Encoder', version='1', description='Encode', commands=('encode',), permissions=('files.read',)), {'encode': handler})
        registry.register(PluginManifest(slug='leech', name='Leech', version='1', description='Download', commands=('leech',)), {'leech': handler})
        registry.disable('leech')
        ctx.clones._running[111111111] = (SimpleNamespace(registry=registry), SimpleNamespace(is_connected=True), 'first_bot')
        query = private_query('cc:111111111:commands:0')
        await ctx.actions.dispatch(None, query)
        assert query.edits
        assert '/encode' in query.edits[-1][0]
        assert '/leech' not in query.edits[-1][0]
        assert 'files.read' in query.edits[-1][0]
        query = private_query('cc:111111111:plugins:0')
        await ctx.actions.dispatch(None, query)
        assert 'Disabled' in query.edits[-1][0]
    asyncio.run(scenario())


def test_deleted_and_malformed_dashboard_callbacks_are_stale(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        for payload in ('cc:111111111:home', 'cc:111111111:commands:-1', 'cc:1:home:extra', 'cc:x:home'):
            query = private_query(payload)
            await ctx.actions.dispatch(None, query)
            assert not query.edits
            assert query.answers[-1][1]
    asyncio.run(scenario())


def test_real_worker_registry_has_builtin_navigation_and_never_inherits_other_clone(tmp_path):
    from agent.bot import AgentBot
    async def scenario():
        ctx, _, _ = build(tmp_path)
        a = Clone(111111111, MEMBER, TOKEN_A, selected_plugins=('encoder',))
        b = Clone(222222222, MEMBER, TOKEN_B, selected_plugins=('postmaker',))
        for clone in (a, b):
            ctx.clones._store.add(clone)
            bot = AgentBot(ctx.clones.settings_for(clone))
            client = bot.build()  # Real Wzgram/registry wiring, no Telegram connection.
            ctx.clones._running[clone.bot_id] = (bot, client, '')
        snapshot = ctx.clones.observe_worker(a.bot_id)
        enabled = {c for p in snapshot['plugins'] if p['enabled'] for c in p['commands']}
        assert enabled == set(ctx.clones._running[a.bot_id][0]._visible_commands())
        assert {'start', 'help', 'ping', 'encode'} <= enabled
        assert 'post' not in enabled
        assert 'post' in {c for p in ctx.clones.observe_worker(b.bot_id)['plugins'] for c in p['commands']}
    asyncio.run(scenario())


def test_dashboard_navigation_pages_and_diagnostics_are_bounded_and_redacted(tmp_path):
    from agent.modules.clone.lifecycle import WorkerState, State
    async def scenario():
        ctx, _, _ = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A, username='first_bot'))
        ctx.clones._states.set(111111111, WorkerState(state=State.FAILED, last_error=TOKEN_A + ' PRIVATE_ERROR'))
        for view in ('home', 'configuration', 'diagnostics', 'commands:0', 'plugins:0'):
            query = private_query(f'cc:111111111:{view}')
            await ctx.actions.dispatch(None, query)
            assert query.edits
            text, keyboard = query.edits[-1]
            assert TOKEN_A not in text and 'PRIVATE_ERROR' not in text
            for row in keyboard.inline_keyboard:
                assert len(row) <= 2
                for button in row:
                    if button.callback_data:
                        assert len(button.callback_data.encode()) <= 64
        before = ctx.clones.record(111111111).as_json()
        query = private_query('cc:111111111:home')
        await ctx.actions.dispatch(None, query)
        assert ctx.clones.record(111111111).as_json() == before
    asyncio.run(scenario())


def test_mybots_failure_summary_never_renders_raw_worker_errors(tmp_path):
    from agent.modules.clone.lifecycle import WorkerState, State
    async def scenario():
        ctx, _, handlers = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A))
        ctx.clones._states.set(111111111, WorkerState(state=State.FAILED, last_error=TOKEN_A + ' raw-secret'))
        message = FakeMessage('/mybots')
        await handlers['mybots'](None, message)
        assert TOKEN_A not in message.replies[-1]
        assert 'raw-secret' not in message.replies[-1]
        assert 'dashboard diagnostics' in message.replies[-1]
    asyncio.run(scenario())


def test_clone_static_navigation_uses_compact_labels_without_changing_actions(tmp_path):
    from agent.modules.clone.control_centre import CloneControlCentre
    from agent.ui.theme import Theme
    ctx = SimpleNamespace(theme=Theme())
    centre = CloneControlCentre(ctx, SimpleNamespace(_store=None))
    clone = SimpleNamespace(bot_id=123)
    button = centre.button(clone, 'Dashboard', 'home', 'bot')
    assert 'ᴅᴀꜱʜʙᴏᴀʀᴅ' in button.text
    assert button.callback_data == 'cc:123:home'
    # User-controlled names must remain searchable/readable, even when they
    # happen to match a static label.
    personal = centre.button(clone, 'Dashboard', 'home', 'bot', literal=True)
    assert 'Dashboard' in personal.text
    assert personal.callback_data == button.callback_data


def test_compact_clone_buttons_preserve_fallback_and_destructive_style():
    from agent.modules.clone.control_centre import CloneControlCentre
    from agent.ui.theme import Theme
    from pyrogram.enums import ButtonStyle
    ctx = SimpleNamespace(theme=Theme({}))
    centre = CloneControlCentre(ctx, SimpleNamespace(_store=None))
    clone = SimpleNamespace(bot_id=123)
    _, keyboard = centre.confirmation(clone, 'delete', 2, 3)
    confirm = keyboard.inline_keyboard[0][0]
    assert confirm.style == ButtonStyle.DANGER
    assert confirm.callback_data == 'cc:123:run:delete:2:3'
    assert 'ᴄᴏɴꜰɪʀᴍ ᴅᴇʟᴇᴛᴇ' in confirm.text
    assert confirm.icon_custom_emoji_id is None
    assert all('/' not in b.text for row in keyboard.inline_keyboard for b in row)


def test_clone_home_is_focused_with_technical_details_in_diagnostics(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A, name='My <studio>'))
        home = private_query('cc:111111111:home')
        await ctx.actions.dispatch(None, home)
        body, keyboard = home.edits[-1]
        assert 'My &lt;studio&gt;' in body
        assert 'Profile picture' not in body and 'CPU / RAM' not in body
        assert 'Lifecycle generation' not in body
        assert 'cc:111111111:diagnostics' in str(keyboard)
        diagnostic = private_query('cc:111111111:diagnostics')
        await ctx.actions.dispatch(None, diagnostic)
        details = diagnostic.edits[-1][0]
        assert 'Lifecycle generation' in details
        assert 'Desired / applied revision' in details
        assert 'Registered / enabled commands' in details
        assert TOKEN_A not in details
    asyncio.run(scenario())


def test_template_dashboards_expose_only_observed_enabled_feature_cards(tmp_path):
    from agent.modules.clone.catalog import FACTORY_TEMPLATES
    from agent.modules import MODULES
    async def scenario():
        ctx, _, _ = build(tmp_path)
        manifests = {m.MANIFEST.slug: m.MANIFEST for m in MODULES}
        async def handler(*args):
            pass
        for index, template in enumerate(FACTORY_TEMPLATES.values()):
            bot_id = 111111111 + index
            clone = Clone(bot_id, MEMBER, TOKEN_A, selected_plugins=template.plugins,
                          factory_template=template.slug)
            ctx.clones._store.add(clone)
            registry = PluginRegistry()
            for slug in template.plugins:
                manifest = manifests[slug]
                registry.register(manifest, {c: handler for c in manifest.commands})
            ctx.clones._running[bot_id] = (SimpleNamespace(registry=registry), SimpleNamespace(is_connected=True), '')
            home = private_query(f'cc:{bot_id}:home')
            await ctx.actions.dispatch(None, home)
            assert template.title in home.edits[-1][0]
            buttons = [b for row in home.edits[-1][1].inline_keyboard for b in row]
            features = {b.callback_data.split(':')[-1] for b in buttons if ':feature:' in (b.callback_data or '')}
            assert features == set(template.plugins)
            for slug in template.plugins:
                card = private_query(f'cc:{bot_id}:feature:{slug}')
                await ctx.actions.dispatch(None, card)
                assert card.edits and manifests[slug].name in card.edits[-1][0]
                assert TOKEN_A not in card.edits[-1][0]
            registry.disable(template.plugins[0])
            stale = private_query(f'cc:{bot_id}:feature:{template.plugins[0]}')
            await ctx.actions.dispatch(None, stale)
            assert not stale.edits and stale.answers[-1][1]
            foreign = private_query(f'cc:{bot_id}:feature:{template.plugins[-1]}', 999)
            await ctx.actions.dispatch(None, foreign)
            assert not foreign.edits
        # A saved template is never sufficient proof of live feature availability.
        ctx.clones._running.clear()
        home = private_query('cc:111111111:home')
        await ctx.actions.dispatch(None, home)
        assert not any(':feature:' in (b.callback_data or '') for row in home.edits[-1][1].inline_keyboard for b in row)
    asyncio.run(scenario())


def test_factory_dashboard_controls_fit_maximum_identity_and_revision_sizes(tmp_path):
    from unittest.mock import AsyncMock
    from agent.modules.clone.revisions import initial
    from agent.modules.clone.control_centre import CloneControlCentre
    async def scenario():
        ctx, _, _ = build(tmp_path)
        centre = CloneControlCentre(ctx, ctx.clones)
        clone = Clone(999999999999, MEMBER, TOKEN_A, selected_plugins=('linkshare',), factory_template='link_sharing_hub',
                      lifecycle_generation=999999999999)
        state = initial()
        state['desired_revision'] = 999999999999
        ctx.clones.configuration.read = AsyncMock(return_value=state)
        centre.store._db = SimpleNamespace()
        registry = PluginRegistry()
        async def handler(*args):
            pass
        from agent.modules.linkshare import MANIFEST
        registry.register(MANIFEST, {c: handler for c in MANIFEST.commands})
        ctx.clones._running[clone.bot_id] = (SimpleNamespace(registry=registry), SimpleNamespace(is_connected=True), '')
        for view in ('home', 'configuration', 'feature'):
            _, keys = await centre.render(clone, view, feature='linkshare')
            assert all(len(row) <= 2 for row in keys.inline_keyboard)
            for row in keys.inline_keyboard:
                for button in row:
                    if button.callback_data:
                        assert len(button.callback_data.encode()) <= 64
    asyncio.run(scenario())


def test_editor_rejects_nonpersonal_identities_before_any_storage_access(tmp_path):
    from unittest.mock import AsyncMock
    from agent.modules.clone.control_centre import CloneControlCentre
    import time
    async def scenario():
        ctx, _, _ = build(tmp_path)
        centre = CloneControlCentre(ctx, ctx.clones)
        centre.store.aall = AsyncMock(side_effect=AssertionError('must reject before storage'))
        for uid, is_bot, sender_chat in ((True, False, None), (0, False, None), (MEMBER, True, None),
                                         (MEMBER, False, SimpleNamespace(id=-100))):
            draft = dict(bot_id=111111111, field='name', expires=time.monotonic()+600, value='untouched', nonce='a'*16)
            centre.identity_drafts[uid] = draft
            message = FakeMessage('new name', uid=uid)
            message.chat.id = uid
            message.from_user.is_bot = is_bot
            message.sender_chat = sender_chat
            assert not await centre.receive_identity(None, message)
            assert draft['value'] == 'untouched'
            query = private_query('cc:111111111:home', uid)
            query.from_user.is_bot = is_bot
            query.message.sender_chat = sender_chat
            await centre.press(None, query, '111111111:home')
            assert not query.edits
        centre.store.aall.assert_not_awaited()
    asyncio.run(scenario())


def test_factory_clone_rejects_legacy_profile_conversion(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        clone = Clone(111111111, MEMBER, TOKEN_A, selected_plugins=(), factory_template='encoder_studio', profile='standard')
        ctx.clones._store.add(clone)
        request = private_query('clone:111111111:p:standard')
        await ctx.actions.dispatch(None, request)
        assert request.answers[-1][1]
        assert 'explicit features' in request.answers[-1][0]
        assert ctx.clones._store.get(clone.bot_id).selected_plugins == ()
        assert ctx.clones.profile(clone.bot_id) == 'custom'
        card = private_query('cc:111111111:configuration')
        await ctx.actions.dispatch(None, card)
        assert 'Group Management only' in card.edits[-1][0]
        assert not any(b.callback_data == 'clone:111111111:profile' for row in card.edits[-1][1].inline_keyboard for b in row)
    asyncio.run(scenario())


def test_next_steps_are_read_only_private_and_actionable(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        store = ctx.clones._store
        store.add(Clone(111111111, MEMBER, TOKEN_A, disabled=True, name='<unsafe>'))
        for view in ('home', 'guide'):
            query = private_query(f'cc:111111111:{view}')
            await ctx.actions.dispatch(None, query)
            text, keyboard = query.edits[-1]
            assert 'Stop intent saved' in text
            assert 'Start' in text
            assert TOKEN_A not in text
            for row in keyboard.inline_keyboard:
                assert len(row) <= 2
                for button in row:
                    if button.callback_data:
                        assert len(button.callback_data.encode()) <= 64
            assert not ctx.clones.running()
            assert store.get(111111111).disabled
        for uid, chat in ((OWNER, OWNER), (MEMBER, -100)):
            query = private_query('cc:111111111:guide', uid)
            query.message.chat.id = chat
            await ctx.actions.dispatch(None, query)
            assert not query.edits
            assert query.answers[-1][1]
    asyncio.run(scenario())


def test_guidance_prioritizes_saved_intent_and_revision_gaps(tmp_path):
    from agent.modules.clone.control_centre import CloneControlCentre
    ctx, _, _ = build(tmp_path)
    centre = CloneControlCentre(ctx, ctx.clones)
    clone = Clone(111111111, MEMBER, TOKEN_A)
    observation = dict(observed=True, connected='Yes')
    metadata = dict(configuration_status='pending', pending_revision=2, desired_revision=2, applied_revision=1)
    assert 'awaiting' in centre.guidance(clone, observation, metadata)[0]
    metadata['configuration_status'] = 'failed'
    assert 'attention' in centre.guidance(clone, observation, metadata)[0]
    clone.disabled = True
    assert centre.guidance(clone, observation, metadata)[0] == 'Stop intent saved'
    clone.disabled = False
    assert 'No local' in centre.guidance(clone, dict(observed=False), None)[0]
    assert 'disconnected' in centre.guidance(clone, dict(observed=True, connected='No'), None)[0]
    assert 'observed' in centre.guidance(clone, observation, None)[0]


def test_command_browser_buttons_only_inspect_enabled_commands(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        ctx.clones._store.add(Clone(111111111, MEMBER, TOKEN_A))
        registry = PluginRegistry()
        async def handler(*args):
            raise AssertionError('Browsing must never execute commands')
        registry.register(PluginManifest(slug='encoder', name='Encoder', version='1', description='Encode', commands=('encode',), permissions=('files.read',)), {'encode': handler})
        registry.register(PluginManifest(slug='leech', name='Leech', version='1', description='Download', commands=('leech',)), {'leech': handler})
        registry.disable('leech')
        ctx.clones._running[111111111] = (SimpleNamespace(registry=registry), SimpleNamespace(is_connected=True), '')
        query = private_query('cc:111111111:commands:0')
        await ctx.actions.dispatch(None, query)
        callbacks = [b.callback_data for row in query.edits[-1][1].inline_keyboard for b in row]
        assert 'cc:111111111:command:encode' in callbacks
        assert 'cc:111111111:command:leech' not in callbacks
        detail = private_query('cc:111111111:command:encode')
        await ctx.actions.dispatch(None, detail)
        assert '/encode' in detail.edits[-1][0]
        assert 'No individual command toggles' in detail.edits[-1][0]
    asyncio.run(scenario())
