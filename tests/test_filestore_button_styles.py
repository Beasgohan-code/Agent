"""FileStore uses actual styled inline keyboard actions, not text markup."""
from types import SimpleNamespace as NS
import pytest
from pyrogram.enums import ButtonStyle
from agent.modules.filestore.channel_links import build
from agent.ui.theme import Theme
from test_archive_links import context, request


@pytest.mark.asyncio
async def test_retired_file_creation_has_no_generated_link_buttons():
    value = context(NS(connected=True, _pool=object()))
    value.theme = Theme(custom_emoji={})
    item = request()
    assert build(value) == {}
    item.reply.assert_not_awaited()
    assert value.deeplinks.handles('archive_' + 'a'*32)


def test_theme_url_button_preserves_native_url_and_icon_fallback():
    button = Theme(custom_emoji={}).button('Open file', icon='link', url='https://t.me/examplebot?start=x', style=ButtonStyle.SUCCESS)
    assert button.url == 'https://t.me/examplebot?start=x'
    assert button.callback_data is None and button.style == ButtonStyle.SUCCESS
    assert 'Open file' in button.text
