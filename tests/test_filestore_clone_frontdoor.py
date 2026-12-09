"""FileStore clones retain issued-link delivery, never retired creation entrypoints."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from agent.modules import filestore, linkshare
from agent.modules.filestore.conversation import ArchiveConversation
from agent.platform.manifest import PluginRegistry
from agent.ui.theme import Theme
from agent.ui.workers import commands, overview
from test_archive_links import context, request


def ctx(scope='clone:111111111', plugins=('filestore',)):
    value = context()
    value.settings.db_scope, value.settings.plugins = scope, plugins
    value.storage = NS()
    return value


def test_archive_compatibility_has_no_creation_commands_in_any_bot_mode():
    for value in (ctx(), ctx(scope='main'), ctx(plugins=('filestore', 'linkshare'))):
        manifest, handlers = filestore.build(value)
        assert manifest.commands == () and handlers == {}
        registry = PluginRegistry()
        registry.register(manifest, handlers)
        assert registry.active_commands() == []
        assert value.deeplinks.handles('archive_' + 'a'*32)
        assert filestore.extra_handlers(value) == []
        assert not hasattr(value, '_filestore_conversation')
        assert commands('filestore', set()) == ()
        for help_mode in (False, True):
            home = overview(None, Theme(worker_plugins=('filestore',)), active=set(), help_mode=help_mode)
            assert 'creation is retired' in home.rich_text
            assert '/get' not in home.rich_text and '/genlink' not in home.rich_text
    assert 'genlink' in linkshare.MANIFEST.commands


@pytest.mark.asyncio
async def test_retired_single_archive_prompt_never_admits_a_forwarded_item():
    generate = AsyncMock()
    flow = ArchiveConversation(context(), generate)
    start = request('/genlink')
    assert await flow.start(None, start, 'genlink') is False
    assert 'permanently removed' in str(start.reply.await_args.args[0])
    for uid in (11, 22):
        item = request('', uid=uid)
        item.forward_from_chat, item.forward_from_message_id = NS(id=-100), 10
        assert await flow.receive(None, item) is False
        assert flow.state is None
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_retired_clone_genlink_has_no_private_or_foreign_owner_entrypoint():
    value = ctx()
    manifest, handlers = filestore.build(value)
    assert not {'genlink', 'batch', 'custom_batch', 'get'} & set(handlers)
    assert manifest.commands == ()
    assert filestore.extra_handlers(value) == []
    assert not hasattr(value, '_filestore_conversation')


@pytest.mark.asyncio
async def test_existing_clone_archive_ticket_redeems_without_reintroducing_creation():
    import os
    import uuid
    from agent.platform.db import Database
    from agent.platform.archive_links import create
    from test_archive_links import client
    if not os.environ.get('AGENT_TEST_DATABASE_URL'):
        pytest.skip('Database required')
    scope = 'fs-clone:' + uuid.uuid4().hex
    db = Database(os.environ['AGENT_TEST_DATABASE_URL'], scope=scope, required=True)
    assert await db.connect()
    try:
        value = ctx()
        value.db = db
        _, handlers = filestore.build(value)
        assert handlers == {} and filestore.extra_handlers(value) == []
        # Fixture for a ticket issued before retirement, not a bot creation path.
        token = await create(value, 11, -100, 10, 10)
        bot = client()
        await value.deeplinks.dispatch(bot, request('/start', uid=22), 'archive_' + token)
        bot.copy_message.assert_awaited_once_with(22, -100, 10)
        assert bot.get_chat_member.await_count == 2
        async with db._pool.acquire() as conn:
            assert await conn.fetchval('SELECT count(*) FROM agent_archive_links WHERE tenant=$1', scope) == 1
        assert not hasattr(value, '_filestore_conversation')
    finally:
        await db.close()
