"""Custom batches must contain exactly selected posts, not an archive range."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from agent.modules.filestore.conversation import ArchiveConversation
from test_archive_links import context, request, client
from test_filestore_clone_frontdoor import ctx
from agent.modules import filestore


@pytest.mark.asyncio
async def test_retired_custom_selection_does_not_collect_or_publish_forwarded_ids():
    generate = AsyncMock()
    flow = ArchiveConversation(context(), generate)
    await flow.start(None, request('/custom_batch'), 'custom_selection')
    for mid in (12, 10):
        item = request('', mid=mid)
        item.forward_from_chat, item.forward_from_message_id = NS(id=-100), mid
        await flow.receive(None, item)
    await flow.receive(None, request('/done'))
    generate.assert_not_awaited()
    assert flow.state is None


@pytest.mark.asyncio
async def test_retired_custom_selection_does_not_copy_duplicate_or_subsequent_uploads():
    value = context(NS(connected=True, _pool=object()))
    generate = AsyncMock()
    flow = ArchiveConversation(value, generate)
    bot = client()
    bot.copy_message.side_effect = [NS(id=50), NS(id=52)]
    await flow.start(bot, request('/custom_batch'), 'custom_selection')
    first = request('first post', mid=111)
    await flow.receive(bot, first)
    await flow.receive(bot, first)  # duplicate Telegram input is not another copy
    await flow.receive(bot, request('second post', mid=112))
    bot.copy_message.assert_not_awaited()
    generate.assert_not_awaited()
    await flow.receive(bot, request('/done'))
    generate.assert_not_awaited()
    await flow.receive(bot, request('/done'))
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_retired_selection_has_no_clone_or_controller_entrypoint():
    for scope in ('clone:111111111', 'main'):
        value = ctx(scope=scope)
        _, handlers = filestore.build(value)
        assert handlers == {}
        assert filestore.extra_handlers(value) == []
        assert not hasattr(value, '_filestore_conversation')


@pytest.mark.asyncio
async def test_selection_limit_and_failed_copy_never_publish_partial_batch():
    value = context(NS(connected=True, _pool=object()))
    generate = AsyncMock()
    flow = ArchiveConversation(value, generate)
    bot = client()
    await flow.start(bot, request('/custom_batch'), 'custom_selection')
    assert flow.state is None
    await flow.receive(bot, request('extra upload', mid=999))
    bot.copy_message.assert_not_awaited()
    assert flow.state is None
    bot.copy_message.side_effect = RuntimeError('PRIVATE_TOKEN')
    await flow.receive(bot, request('failed upload', mid=998))
    assert flow.state is None
    await flow.receive(bot, request('/done'))
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_retired_custom_selection_persists_no_new_archive_records():
    import os
    import uuid
    from agent.platform.db import Database
    if not os.environ.get('AGENT_TEST_DATABASE_URL'):
        pytest.skip('Database required')
    scope = 'custom-selection:' + uuid.uuid4().hex
    db = Database(os.environ['AGENT_TEST_DATABASE_URL'], scope=scope, required=True)
    assert await db.connect()
    try:
        value = ctx()
        value.db = db
        _, handlers = filestore.build(value)
        bot = client()
        bot.get_messages.return_value = [NS(id=12), NS(id=10)]
        assert handlers == {}
        flow = ArchiveConversation(value, AsyncMock())
        await flow.start(bot, request('/custom_batch'), 'custom_selection')
        for mid in (12, 10):
            item = request('', mid=mid)
            item.forward_from_chat, item.forward_from_message_id = NS(id=-100), mid
            await flow.receive(bot, item)
        await flow.receive(bot, request('/done'))
        assert flow.state is None
        bot.get_messages.assert_not_awaited()
        bot.copy_message.assert_not_awaited()
        async with db._pool.acquire() as conn:
            assert await conn.fetchval('SELECT count(*) FROM agent_archive_links WHERE tenant=$1', scope) == 0
    finally:
        await db.close()
