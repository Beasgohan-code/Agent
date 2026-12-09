"""Selection edits, persistence and failure boundaries through existing runtime."""
import asyncio
from unittest.mock import Mock
import pytest
from agent.modules.clone.store import Clone, CloneStore
from agent.modules.clone.manager import CloneError
from agent.modules.clone.catalog import plan_selection
from agent.platform.selection import SelectionError
from test_clone import build, TOKEN_A, MEMBER, FakeMessage
from test_clone_setup import identity_step, query


def test_arbitrary_selection_persistence_and_recovery_validation(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        store = ctx.clones._store
        record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                       selected_plugins=('encoder', 'postmaker'))
        store.add(record)
        restored = CloneStore(store.path.parent, box=store._box)
        assert restored.get(record.bot_id).selected_plugins == ('encoder', 'postmaker')
        # Existing restart/recovery path rejects persisted corruption before factory.
        store.update(record.bot_id, selected_plugins=('encoder', 'ops'))
        factory = Mock(side_effect=AssertionError('must not construct worker'))
        ctx.clones._factory = factory
        before = store.path.read_bytes()
        assert await ctx.clones.restore() == ()
        factory.assert_not_called()
        assert store.path.read_bytes() == before
        assert not ctx.clones.running()
        assert ctx.clones.state(record.bot_id).last_error
    asyncio.run(scenario())


def test_draft_edits_are_validated_before_mutation_and_clear_unused_secrets(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        wizard.select_plugins(state, ('postmaker', 'encoder', 'encoder'))
        assert state.selected_plugins == ('encoder', 'postmaker')
        state.ai_api_key, state.ai_model = 'unused-secret', 'unused-model'
        with pytest.raises(SelectionError):
            wizard.select_plugins(state, ('ops',))
        assert state.selected_plugins == ('encoder', 'postmaker')
        assert state.ai_api_key == 'unused-secret'
        wizard.select_plugins(state, ('encoder',))
        assert not state.ai_api_key and not state.ai_model
        assert not wizard.store.all()
        assert plan_selection((' MODERATION ',)) == ('moderation',)
    asyncio.run(scenario())


def test_existing_preset_can_be_edited_and_created_as_arbitrary_combination(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':encoder')
        await wizard.receive(None, FakeMessage('skip'))
        assert state.step == 'confirm'
        await wizard.press(None, query(state), state.nonce + ':edit_plugins')
        await wizard.press(None, query(state), state.nonce + ':toggle:postmaker')
        assert state.selected_plugins == ('encoder', 'postmaker')
        await wizard.press(None, query(state), state.nonce + ':apply')
        await wizard.receive(None, FakeMessage('skip'))
        await wizard.press(None, query(state), state.nonce + ':create')
        record = wizard.store.all()[0]
        assert record.selected_plugins == ('encoder', 'postmaker')
        assert ctx.clones.is_running(record.bot_id)
        await ctx.clones.stop(record.bot_id)
    asyncio.run(scenario())


def test_invalid_credential_start_does_not_construct_worker_or_change_record(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        store = ctx.clones._store
        record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                       selected_plugins=('ai_agent',), ai_api_key='malformed', ai_model='model')
        store.add(record)
        before = store.path.read_bytes()
        factory = Mock()
        ctx.clones._factory = factory
        with pytest.raises(CloneError):
            await ctx.clones.start(record)
        factory.assert_not_called()
        assert before == store.path.read_bytes()
        assert not ctx.clones.running()
    asyncio.run(scenario())


def test_confirmation_revalidates_persisted_intent_before_database_write(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':encoder')
        await wizard.receive(None, FakeMessage('skip'))
        # Simulate corrupted/stale draft, bypassing the safe editing API.
        state.selected_plugins = ('encoder', 'ops')
        add = Mock(side_effect=AssertionError('must not write'))
        wizard.store.aadd = add
        factory = Mock()
        ctx.clones._factory = factory
        await wizard.press(None, query(state), state.nonce + ':create')
        add.assert_not_called()
        factory.assert_not_called()
        assert not wizard.store.all()
    asyncio.run(scenario())


def test_confirmation_detects_concurrent_draft_changes_during_validation(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':encoder')
        await wizard.receive(None, FakeMessage('skip'))
        original = wizard.api

        async def changed_api(*args, **kwargs):
            result = await original(*args, **kwargs)
            state.selected_plugins = ('postmaker',)
            return result

        wizard.api = changed_api
        await wizard.press(None, query(state), state.nonce + ':create')
        assert not wizard.store.all()
        assert not ctx.clones.running()
    asyncio.run(scenario())


@pytest.mark.parametrize('bad', [None, 7, {'encoder': True}])
def test_malformed_draft_selection_has_no_mutation(tmp_path, bad):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        previous = state.selected_plugins
        with pytest.raises(SelectionError):
            wizard.select_plugins(state, bad)
        assert state.selected_plugins == previous
        assert not wizard.store.all()
    asyncio.run(scenario())


@pytest.mark.parametrize('template_id', [
    'filestore_pro', 'media_downloader', 'encoder_studio', 'music_assistant',
    'group_guardian', 'community_manager', 'ai_assistant', 'link_sharing_hub',
    'creator_studio', 'meiko_all_in_one'])
def test_factory_templates_resolve_only_registered_clone_capabilities(template_id):
    from agent.modules.clone.catalog import FACTORY_TEMPLATES, describe_template
    from agent.modules import MODULES
    from agent.platform.policy import GROUP_CORE
    template = FACTORY_TEMPLATES[template_id]
    projection = describe_template(template_id)
    assert template.title and template.description and template.welcome and template.about
    assert template.setup_checklist and template.dashboard_sections
    assert projection['plugins'] == plan_selection(template.plugins)
    manifests = {m.MANIFEST.slug: m.MANIFEST for m in MODULES}
    assert all(manifests[slug].clone_compatible for slug in template.plugins)
    allowed = {c for slug in (*projection['plugins'], *GROUP_CORE) for c in manifests[slug].commands}
    assert set(projection['commands']) <= allowed
    assert set(projection['permissions']) <= {p for slug in (*projection['plugins'], *GROUP_CORE) for p in manifests[slug].permissions}
    assert not {'clone', 'premium', 'ops'} & set(template.plugins)
    assert 'token' not in dict(template.defaults)
    assert all(section in ('overview', 'configuration', 'commands', 'plugins', 'diagnostics', 'activity') for section in template.dashboard_sections)


def test_factory_template_catalog_is_exact_and_unknown_ids_fail_closed():
    from agent.modules.clone.catalog import FACTORY_TEMPLATES, describe_template
    from dataclasses import FrozenInstanceError
    assert len(FACTORY_TEMPLATES) == 10
    with pytest.raises(KeyError):
        describe_template('unknown')
    with pytest.raises(TypeError):
        FACTORY_TEMPLATES['oops'] = None
    with pytest.raises(FrozenInstanceError):
        FACTORY_TEMPLATES['encoder_studio'].title = 'overwritten'


def test_factory_view_filters_disabled_features_and_does_not_invent_readiness():
    from agent.modules.clone.catalog import describe_template
    view = describe_template('creator_studio', enabled_plugins=())
    assert view['commands'] == ()
    assert view['ready'] is None
    view = describe_template('creator_studio', enabled_plugins=('postmaker',))
    from agent.modules.postmaker import MANIFEST
    assert set(view['commands']) <= set(MANIFEST.commands)


def test_factory_preset_preview_requires_live_owner_draft_before_mutation(tmp_path):
    from test_clone_setup import query
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        before = wizard.plugins(state)
        foreign = query(state, user=999)
        await wizard.press(None, foreign, state.nonce + ':preset:encoder_studio')
        assert wizard.plugins(state) == before
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        assert state.step == 'plugin'
        assert state.factory_template == 'encoder_studio'
        assert wizard.plugins(state) == ('encoder',)
        panel = wizard.template_review(state)
        assert 'Encoder Studio' in panel and 'Setup checklist' in panel
        assert TOKEN_A not in panel
        await wizard.press(None, query(state), state.nonce + ':back_templates')
        assert state.factory_template == ''
        wizard.cancel(state.user_id)
        assert wizard.active(state.user_id) is None and state.token == ''
    asyncio.run(scenario())


def test_factory_template_metadata_survives_encrypted_store_reload(tmp_path):
    from agent.modules.clone.store import CloneStore
    ctx, _, _ = build(tmp_path)
    store = ctx.clones._store
    record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                   selected_plugins=('encoder',), factory_template='encoder_studio')
    store.add(record)
    restored = CloneStore(store.path.parent, box=store._box)
    assert restored.get(record.bot_id).factory_template == 'encoder_studio'
    assert TOKEN_A not in store.path.read_text()


def test_all_factory_presets_are_offered_by_existing_setup_keyboard(tmp_path):
    from agent.modules.clone.catalog import FACTORY_TEMPLATES
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        keys = wizard.factory_keyboard(state)
        buttons = [b for row in keys.inline_keyboard for b in row]
        assert {b.callback_data.partition(':preset:')[2] for b in buttons if ':preset:' in b.callback_data} == set(FACTORY_TEMPLATES)
        assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
        assert all(len(row) <= 2 for row in keys.inline_keyboard)
    asyncio.run(scenario())


def test_factory_template_creation_persists_identity_and_uses_existing_lifecycle(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':apply')
        await wizard.receive(None, FakeMessage('skip'))
        assert state.step == 'permissions'
        await wizard.press(None, query(state), state.nonce + ':permissions_continue')
        assert state.step == 'confirm'
        await wizard.press(None, query(state), state.nonce + ':create')
        record = wizard.store.all()[0]
        assert record.factory_template == 'encoder_studio'
        assert record.selected_plugins == ('encoder',)
        assert ctx.clones.is_running(record.bot_id)
        await ctx.clones.stop(record.bot_id)
        await ctx.clones.start(record)
        assert ctx.clones.is_running(record.bot_id)
        await ctx.clones.stop(record.bot_id)
    asyncio.run(scenario())


def test_unknown_factory_template_refuses_worker_construction(tmp_path):
    ctx, _, _ = build(tmp_path)
    record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                   selected_plugins=('encoder',), factory_template='forged')
    with pytest.raises(CloneError):
        ctx.clones.settings_for(record)


def test_factory_personalization_is_tenant_local_and_escaped(tmp_path):
    from agent.bot import AgentBot
    from agent.ui.workers import overview, about_screen
    from types import SimpleNamespace
    ctx, _, _ = build(tmp_path)
    record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                   selected_plugins=('encoder',), factory_template='encoder_studio',
                   name='<North Studio>', welcome_text='<b>hello</b>',
                   help_text='Only your own jobs.', about_text='North team <private>')
    settings = ctx.clones.settings_for(record)
    bot = AgentBot(settings)
    user = SimpleNamespace(first_name='Alice', last_name='')
    home = overview(user, bot.theme, active={'encode', 'help', 'settings'})
    assert '&lt;North Studio&gt;' in home.rich_text
    assert '&lt;b&gt;hello&lt;/b&gt;' in home.rich_text
    help_card = overview(user, bot.theme, active={'encode', 'help', 'settings'}, help_mode=True)
    assert 'Only your own jobs.' in help_card.rich_text and '/encode' in help_card.rich_text
    assert 'North team &lt;private&gt;' in about_screen(user, bot.theme, active={'encode'}).rich_text
    other = Clone(bot_id=222222222, owner_id=999, token=TOKEN_A,
                  selected_plugins=('postmaker',), factory_template='community_manager')
    other_bot = AgentBot(ctx.clones.settings_for(other))
    assert other_bot.theme.worker_identity['name'] == 'Community Manager'
    assert 'North' not in str(other_bot.theme.worker_identity)
    assert ctx.settings.worker_identity is None
    assert bot.settings.owner_id == MEMBER


def test_factory_identity_validation_rejects_corruption_before_worker(tmp_path):
    ctx, _, _ = build(tmp_path)
    for value in ('x' * 1001, 'bad\x00text', {'forged': 'text'}):
        record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                       selected_plugins=('encoder',), welcome_text=value)
        with pytest.raises(CloneError):
            ctx.clones.settings_for(record)


def test_factory_identity_encrypted_registry_roundtrip(tmp_path):
    ctx, _, _ = build(tmp_path)
    record = Clone(bot_id=111111111, owner_id=MEMBER, token=TOKEN_A,
                   selected_plugins=('encoder',), welcome_text='Hello from North',
                   help_text='Use your own jobs.', about_text='North team')
    store = ctx.clones._store
    store.add(record)
    restored = CloneStore(store.path.parent, box=store._box).get(record.bot_id)
    assert (restored.welcome_text, restored.help_text, restored.about_text) == (
        record.welcome_text, record.help_text, record.about_text)


def test_factory_guided_identity_edits_validate_and_persist(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':identity:name')
        assert state.step == 'identity_name'
        await wizard.receive(None, FakeMessage('x' * 81))
        assert state.step == 'identity_name' and not state.name
        await wizard.receive(None, FakeMessage('North Studio'))
        assert state.step == 'plugin' and state.name == 'North Studio'
        await wizard.press(None, query(state), state.nonce + ':identity:welcome_text')
        await wizard.receive(None, FakeMessage('Hello from North'))
        await wizard.press(None, query(state), state.nonce + ':apply')
        await wizard.receive(None, FakeMessage('skip'))
        assert state.step == 'permissions'
        await wizard.press(None, query(state), state.nonce + ':permissions_continue')
        await wizard.press(None, query(state), state.nonce + ':create')
        record = wizard.store.all()[0]
        assert record.name == 'North Studio' and record.welcome_text == 'Hello from North'
        await ctx.clones.stop(record.bot_id)
    asyncio.run(scenario())


def test_factory_starts_with_template_before_requesting_any_secret(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard = ctx.clone_setup
        from test_clone_setup import api
        from unittest.mock import AsyncMock
        wizard.api = AsyncMock(side_effect=api)
        await wizard.begin(FakeMessage('/clone'))
        state = wizard.active(MEMBER)
        assert state.step == 'template' and not state.token
        wizard.api.assert_not_awaited()
        await wizard.press(None, query(state, user=999), state.nonce + ':preset:encoder_studio')
        assert state.step == 'template'
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        assert state.step == 'token' and state.factory_template == 'encoder_studio'
        await wizard.receive(None, FakeMessage(TOKEN_A))
        assert state.step == 'plugin' and state.factory_template == 'encoder_studio'
        assert wizard.plugins(state) == ('encoder',)
        await wizard.press(None, query(state), state.nonce + ':back_templates')
        assert state.step == 'plugin' and not state.factory_template
        assert state.token == TOKEN_A  # verified identity retained; never re-request it on template Back
        wizard.cancel(MEMBER)
        assert not state.token
    asyncio.run(scenario())


def test_factory_token_back_discards_unverified_draft_selection(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard = ctx.clone_setup
        await wizard.begin(FakeMessage('/clone'))
        state = wizard.active(MEMBER)
        await wizard.press(None, query(state), state.nonce + ':preset:ai_assistant')
        assert state.step == 'token'
        await wizard.press(None, query(state), state.nonce + ':token_back')
        assert state.step == 'template' and state.factory_template == ''
        assert not state.token and not state.ai_api_key
        await wizard.press(None, query(state), state.nonce + ':cancel')
        assert wizard.active(MEMBER) is None
    asyncio.run(scenario())


def test_factory_permissions_review_cannot_be_bypassed_by_create(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':apply')
        await wizard.receive(None, FakeMessage('skip'))
        assert state.step == 'permissions'
        await wizard.press(None, query(state), state.nonce + ':create')
        assert not wizard.store.all()
        await wizard.press(None, query(state, user=999), state.nonce + ':permissions_continue')
        assert state.step == 'permissions'
        await wizard.press(None, query(state), state.nonce + ':permissions_continue')
        assert state.step == 'confirm'
        await wizard.press(None, query(state), state.nonce + ':review_back')
        assert state.step == 'permissions'
        assert TOKEN_A not in wizard.permissions_review(state)
    asyncio.run(scenario())


def test_factory_copy_refuses_token_shaped_secrets_before_preview(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':identity:welcome_text')
        message = FakeMessage('My bot token is ' + TOKEN_A)
        await wizard.receive(None, message)
        assert not state.welcome_text
        assert state.step == 'identity_welcome_text'
        assert TOKEN_A not in ' '.join(message.replies)
    asyncio.run(scenario())


@pytest.mark.parametrize('step,plugins,expected', [
    ('music_consent', ('music',), 'plugin'),
    ('music_session', ('music',), 'music_consent'),
    ('ai_key', ('ai_agent',), 'plugin'),
    ('ai_key', ('music', 'ai_agent'), 'music_session'),
    ('ai_model', ('ai_agent',), 'ai_key'),
    ('log', ('encoder',), 'plugin'),
    ('log', ('ai_agent',), 'ai_model'),
    ('log', ('music',), 'music_session'),
    ('storage', ('filestore',), 'log'),
])
def test_setup_input_back_is_step_bound_and_revalidates_downstream(tmp_path, step, plugins, expected):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        wizard.select_plugins(state, plugins)
        state.factory_template = 'meiko_all_in_one'
        state.step = step
        state.ai_api_key, state.ai_model = 'private-key', 'private-model'
        state.assistant_session = 'private-session'
        state.log_channel, state.storage_channel = -100111, -100222
        before = state.expires
        await wizard.press(None, query(state, user=999), state.nonce + ':input_back:' + step)
        assert state.step == step
        await wizard.press(None, query(state), state.nonce + ':input_back:forged')
        assert state.step == step
        await wizard.press(None, query(state), state.nonce + ':input_back:' + step)
        assert state.step == expected and state.expires == before
        assert state.log_channel is None and state.storage_channel is None
        if expected in ('plugin', 'music_consent', 'music_session'):
            assert state.assistant_session == '' and state.ai_api_key == '' and state.ai_model == ''
        if expected == 'ai_key':
            assert state.ai_api_key == '' and state.ai_model == ''
        assert not wizard.store.all()
        assert state.token == TOKEN_A
        # Old-step controls cannot advance or rewind the new step.
        await wizard.press(None, query(state), state.nonce + ':input_back:' + step)
        assert state.step == expected
    asyncio.run(scenario())


def test_setup_input_prompts_keep_navigation_on_resume_and_validation_error(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':apply')
        assert state.step == 'log'
        bad = FakeMessage('not-a-channel')
        await wizard.receive(None, bad)
        assert state.step == 'log'
        assert any(b.callback_data.endswith(':input_back:log') for row in bad.markups[-1].inline_keyboard for b in row)
        resume = FakeMessage('/clone')
        await wizard.begin(resume)
        assert any(b.callback_data.endswith(':input_back:log') for row in resume.markups[-1].inline_keyboard for b in row)
    asyncio.run(scenario())


def test_clone_presentation_style_is_persisted_local_and_allowlisted(tmp_path):
    from agent.bot import AgentBot
    ctx, _, _ = build(tmp_path)
    clone = Clone(111111111, MEMBER, TOKEN_A, selected_plugins=('encoder',), presentation_style='unicode')
    store = ctx.clones._store
    store.add(clone)
    restored = CloneStore(store.path.parent, box=store._box).get(clone.bot_id)
    assert restored.presentation_style == 'unicode'
    first = AgentBot(ctx.clones.settings_for(restored))
    other = AgentBot(ctx.clones.settings_for(Clone(222222222, MEMBER, TOKEN_A, selected_plugins=('encoder',))))
    assert '<tg-emoji' not in first.theme.emoji('bot')
    assert '<tg-emoji' in other.theme.emoji('bot')
    clone.presentation_style = 'untrusted-theme-import'
    with pytest.raises(CloneError):
        ctx.clones.settings_for(clone)


def test_setup_presentation_style_choice_has_no_cross_clone_or_global_effect(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':identity:presentation_style')
        assert state.step == 'identity_presentation_style'
        await wizard.receive(None, FakeMessage('import remote theme'))
        assert state.step == 'identity_presentation_style'
        await wizard.receive(None, FakeMessage('unicode'))
        assert state.step == 'plugin' and state.presentation_style == 'unicode'
        assert '<tg-emoji' in ctx.theme.emoji('bot')
        assert not wizard.store.all()
    asyncio.run(scenario())


def test_template_preview_uses_current_extra_features_not_just_preset(tmp_path):
    async def scenario():
        ctx, _, _ = build(tmp_path)
        wizard, state = await identity_step(ctx)
        await wizard.press(None, query(state), state.nonce + ':preset:encoder_studio')
        await wizard.press(None, query(state), state.nonce + ':toggle:postmaker')
        assert 'postmaker' in wizard.plugins(state)
        assert 'Post maker' in wizard.template_review(state)
        await wizard.press(None, query(state), state.nonce + ':toggle:encoder')
        assert 'Encoder, Post maker' not in wizard.template_review(state)
        assert not wizard.store.all()
    asyncio.run(scenario())


def test_empty_factory_selection_never_falls_back_to_parent_plugins(tmp_path):
    from dataclasses import replace
    ctx, _, _ = build(tmp_path)
    ctx.clones._settings = replace(ctx.settings, plugins=('leech', 'encoder'),
                                   ai_api_key='parent-api-secret', session_string='parent-session')
    clone = Clone(111111111, MEMBER, TOKEN_A, selected_plugins=(),
                  factory_template='encoder_studio', profile='standard')
    settings = ctx.clones.settings_for(clone)
    assert settings.plugins == ()
    assert settings.ai_api_key is None and settings.session_string is None
    from agent.modules.clone.control_centre import CloneControlCentre
    assert CloneControlCentre(ctx, ctx.clones).destination_fields(clone) == ('log_channel',)
