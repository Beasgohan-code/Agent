"""Retired archive-creation adapters never admit input or invoke generators."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from agent.modules.filestore.conversation import ArchiveConversation
from test_archive_links import request, context, client


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['genlink', 'batch', 'custom_batch', 'custom_selection'])
async def test_retired_creation_modes_refuse_without_state_or_generator(mode):
    generate = AsyncMock()
    flow = ArchiveConversation(context(), generate)
    bot = client()
    start = request('/' + mode)
    assert await flow.start(bot, start, mode) is False
    assert 'permanently removed' in str(start.reply.await_args.args[0])
    assert flow.state is None
    for uid in (11, 22):
        item = request('', uid=uid)
        item.forward_from_chat, item.forward_from_message_id = NS(id=-100), 10
        assert await flow.receive(bot, item) is False
        assert flow.state is None
    generate.assert_not_awaited()
    bot.copy_message.assert_not_awaited()
    bot.get_messages.assert_not_awaited()


@pytest.mark.asyncio
async def test_done_cancel_and_expiry_cannot_reactivate_a_retired_collector():
    generate = AsyncMock()
    clock = [0]
    flow = ArchiveConversation(context(), generate, clock=lambda: clock[0])
    await flow.start(None, request('/custom_batch'), 'custom_batch')
    for text in ('/done', '/cancel', '/batch', '/custom_batch', 'https://t.me/c/123/10'):
        for uid in (11, 22):
            await flow.receive(None, request(text, uid=uid))
            assert flow.state is None
    clock[0] = 301
    await flow.receive(None, request('/done'))
    generate.assert_not_awaited()
