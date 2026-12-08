"""Premium accents are decorative and preserve navigation/fallback behavior."""
import pytest
from agent.ui.theme import Theme
from agent.ui.workers import overview, plugin_screen, about_screen, profile_screen, lookup
from agent.modules import MODULES


@pytest.mark.parametrize('custom', [True, False])
def test_all_worker_navigation_is_consistently_accented(custom):
    theme = Theme(worker_plugins=('encoder',)) if custom else Theme({}, worker_plugins=('encoder',))
    active = {c for m in MODULES for c in m.MANIFEST.commands}
    screens = [overview(None, theme, active=active), overview(None, theme, active=active, help_mode=True),
               plugin_screen(None, theme, 'moderation', active=active, page=1),
               about_screen(None, theme, active=active), profile_screen(None, theme, active=active),
               lookup('encode', None, theme, active=active)]
    for screen in screens:
        assert 'Meiko' not in screen.rich_text
        for row in screen.keyboard.inline_keyboard:
            assert len(row) <= 2
            for button in row:
                assert button.style is not None
                assert bool(button.callback_data) != bool(button.copy_text)
                if button.callback_data:
                    assert len(button.callback_data.encode()) <= 64
                else:
                    assert button.copy_text.text in {'/encode', '/compress'}
                assert '<tg-emoji' not in button.text
                if custom:
                    assert button.icon_custom_emoji_id
                else:
                    assert button.icon_custom_emoji_id is None
                    assert not button.text[0].isascii()


def test_theme_button_respects_explicit_styles_and_unknown_icon():
    from pyrogram.enums import ButtonStyle
    b = Theme().button('Remove', icon='trash', callback_data='safe:confirm', style=ButtonStyle.DANGER)
    assert b.style == ButtonStyle.DANGER
    assert b.icon_custom_emoji_id == '5879896690210639947'
    assert b.callback_data == 'safe:confirm'
    unknown = Theme().button('Action', icon='not_supplied', callback_data='safe:unknown')
    assert unknown.icon_custom_emoji_id is None and unknown.text == 'Action'


@pytest.mark.parametrize('rich', [True, False])
def test_rejected_button_icons_fall_back_without_mutating_original(rich):
    import asyncio
    from types import SimpleNamespace
    from agent.ui.screens import Screen
    from agent.utils.sender import ScreenSender
    from pyrogram.types import InlineKeyboardMarkup
    theme = Theme()
    keyboard = InlineKeyboardMarkup([[theme.button('Help', icon='question', callback_data='menu:help')]])
    calls = []
    async def send(**kwargs):
        calls.append(kwargs)
        if kwargs['reply_markup'].inline_keyboard[0][0].icon_custom_emoji_id:
            raise RuntimeError('CUSTOM_EMOJI_INVALID')
        return SimpleNamespace(id=5)
    client = SimpleNamespace(send_message=send)
    if rich:
        client.send_rich_message = send
    sender = ScreenSender(client, theme)
    result = asyncio.run(sender.send(5, Screen('<h2>Help</h2>', keyboard)))
    assert result.id == 5
    assert len(calls) == 2
    assert keyboard.inline_keyboard[0][0].icon_custom_emoji_id  # Source keyboard is immutable to retry.
    assert not calls[-1]['reply_markup'].inline_keyboard[0][0].icon_custom_emoji_id
    assert calls[-1]['reply_markup'].inline_keyboard[0][0].callback_data == 'menu:help'


def test_edit_rejected_button_icon_falls_back_once():
    import asyncio
    from types import SimpleNamespace
    from agent.ui.screens import Screen
    from agent.utils.sender import ScreenSender
    from pyrogram.types import InlineKeyboardMarkup
    calls = []
    async def edit(**kwargs):
        calls.append(kwargs)
        if kwargs['reply_markup'].inline_keyboard[0][0].icon_custom_emoji_id:
            raise RuntimeError('CUSTOM_EMOJI_INVALID')
    theme = Theme()
    screen = Screen('<h2>Tools</h2>', InlineKeyboardMarkup([[theme.button('Help', icon='question', callback_data='menu:help')]]))
    sender = ScreenSender(SimpleNamespace(send_rich_message=lambda: None), theme)
    assert asyncio.run(sender.edit(SimpleNamespace(edit_message_text=edit), screen)) is True
    assert len(calls) == 2
    assert not calls[-1]['reply_markup'].inline_keyboard[0][0].icon_custom_emoji_id


def test_worker_screens_have_navigation_not_slash_command_buttons():
    from agent.ui.workers import overview, plugin_screen, callback
    from agent.ui.theme import Theme
    from types import SimpleNamespace
    theme = Theme(worker_plugins=('encoder',))
    active = {'encode', 'compress', 'mediainfo'}
    screens = [overview(SimpleNamespace(first_name='Alex'), theme, active=active),
               plugin_screen(None, theme, 'encoder', active=active),
               callback('worker:guide:encoder', None, theme, active=active),
               callback('worker:cmd:encode', None, theme, active=active)]
    for screen in screens:
        for row in screen.keyboard.inline_keyboard:
            for button in row:
                assert '/' not in button.text
                assert not button.copy_text
    assert '/encode' in screens[1].rich_text


def test_worker_home_is_task_first_but_help_keeps_command_examples():
    theme = Theme(worker_plugins=('linkshare',))
    active = {'genlink', 'batch', 'links', 'revoke', 'settings'}
    home = overview(None, theme, active=active)
    help_page = overview(None, theme, active=active, help_mode=True)
    assert 'channel' in home.rich_text.lower()
    assert 'Share files with links' not in home.rich_text
    assert '/genlink' not in home.rich_text
    assert '/genlink' in help_page.rich_text
    assert 'worker:linkshare:0' in str(home.keyboard)
    assert 'worker:guide:linkshare' in str(home.keyboard)
    assert not any(b.copy_text for row in home.keyboard.inline_keyboard for b in row)


def test_fiona_inspired_home_groups_tools_without_duplicate_help_navigation():
    theme = Theme(worker_plugins=('encoder', 'linkshare', 'ai_agent'))
    screen = overview(None, theme, active={'encode', 'genlink', 'ask', 'warn'})
    rows = screen.keyboard.inline_keyboard
    assert rows[0][0].callback_data == 'worker:guide:encoder'
    tool_rows = [row for row in rows if any((b.callback_data or '').startswith(('worker:encoder:', 'worker:linkshare:', 'worker:ai_agent:', 'worker:moderation:')) for b in row)]
    assert [len(row) for row in tool_rows] == [2, 2]
    assert sum(b.callback_data == 'menu:help' for row in rows for b in row) <= 1
    assert all(not b.copy_text and '/' not in b.text for row in rows for b in row)
    help_page = overview(None, theme, active={'encode', 'warn'}, help_mode=True)
    assert not any(b.callback_data == 'menu:help' for row in help_page.keyboard.inline_keyboard for b in row)
    assert any(b.callback_data == 'menu:home' for row in help_page.keyboard.inline_keyboard for b in row)


def test_controller_help_separates_channel_links_from_media_without_command_buttons():
    from agent.ui.screens import help_lookup_screen, help_section_screen, HELP_SECTIONS
    theme = Theme()
    assert all(title != 'Encoding & files' for _, title, _ in HELP_SECTIONS)
    active = {'genlink', 'links', 'revoke', 'encode', 'rename'}
    screen = help_lookup_screen('genlink', None, theme, active=active)
    assert 'Encoding &amp; files' not in screen.rich_text
    links = help_section_screen('Channel links', None, theme, active=active)
    assert '/genlink' in links.rich_text and '/encode' not in links.rich_text
    assert 'Tap a command below' not in links.rich_text
    assert not any(b.text.startswith('/') for row in links.keyboard.inline_keyboard for b in row)
