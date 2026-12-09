"""Native archive link controls use the issued bot-specific link."""
from types import SimpleNamespace as NS
import pytest
from agent.modules.filestore.channel_links import build
from agent.modules import filestore
from test_archive_links import context, request, client
from test_filestore_clone_frontdoor import ctx


@pytest.mark.asyncio
async def test_retired_link_creation_has_no_card_or_bearer_link_to_copy():
    value = context(NS(connected=True, _pool=object()))
    item = request()
    assert build(value) == {}
    assert filestore.extra_handlers(value) == []
    item.reply.assert_not_awaited()
    assert value.deeplinks.handles('archive_' + 'a'*32)


@pytest.mark.asyncio
async def test_retired_generation_cannot_fetch_messages_during_configuration_change():
    value = context(NS(connected=True, _pool=object()))
    bot = client()
    async def changed(*args):
        value.settings.storage_channel = -200
        return [NS(id=i) for i in range(10, 13)]
    bot.get_messages.side_effect = changed
    assert build(value) == {}
    assert filestore.extra_handlers(value) == []
    bot.get_messages.assert_not_awaited()
    bot.copy_message.assert_not_awaited()
    assert value.settings.storage_channel == -100


@pytest.mark.asyncio
async def test_retired_genlink_reply_has_no_ingest_collector():
    value = ctx()
    _, handlers = filestore.build(value)
    assert 'genlink' not in handlers
    assert not hasattr(value, '_filestore_conversation')
    assert filestore.extra_handlers(value) == []
