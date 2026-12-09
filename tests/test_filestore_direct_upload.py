"""Direct uploads only opt in on specialized FileStore clones."""
from types import SimpleNamespace as NS
import pytest
from agent.modules import filestore
from test_filestore_clone_frontdoor import ctx
from test_archive_links import request, client


@pytest.mark.asyncio
@pytest.mark.parametrize('scope,uid,media', [
    ('clone:111111111', 11, True),
    ('main', 11, True),
    ('clone:111111111', 22, True),
    ('clone:111111111', 11, False),
])
async def test_direct_upload_scope_and_authorization(scope, uid, media):
    value = ctx(scope=scope)
    value.db = NS(connected=True, _pool=object())
    filestore.build(value)
    assert not hasattr(value, '_filestore_conversation')
    assert filestore.extra_handlers(value) == []
    item = request('', uid=uid, mid=123)
    item.document = NS(file_id='file') if media else None
    bot = client()
    bot.copy_message.assert_not_awaited()
    item.reply.assert_not_awaited()
