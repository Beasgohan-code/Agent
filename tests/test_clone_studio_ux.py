"""Creation controls stay compact, themed and bound to the current setup."""
from pyrogram.enums import ButtonStyle
from agent.modules.clone.setup import Setup
from test_clone import build, MEMBER


def test_studio_actions_have_one_primary_and_preserve_nonce(tmp_path):
    ctx, _, _ = build(tmp_path)
    setup = ctx.clone_setup
    state = Setup(MEMBER, factory_template='encoder_studio')
    for keyboard, primary in ((setup.preview_keyboard(state), 'apply'),
                              (setup.review_keyboard(state), 'create')):
        buttons = [button for row in keyboard.inline_keyboard for button in row]
        assert all(len(row) <= 2 for row in keyboard.inline_keyboard)
        assert all(button.callback_data.startswith(f'csetup:{state.nonce}:') for button in buttons)
        assert all(len(button.callback_data.encode()) <= 64 for button in buttons)
        primaries = [button for button in buttons if button.style == ButtonStyle.PRIMARY]
        assert len(primaries) == 1
        assert primaries[0].callback_data.endswith(':' + primary)
        assert buttons[-1].callback_data.endswith(':cancel')
        assert len({button.callback_data for button in buttons}) == len(buttons)
    assert 'currently designing' in setup.template_review(state)
    assert 'Final review' in setup.review(state)


def test_wizard_steps_cover_all_inputs_without_showing_credentials(tmp_path):
    ctx, _, _ = build(tmp_path)
    setup = ctx.clone_setup
    expected = {'template': 1, 'token': 2, 'plugin': 3, 'identity_name': 3,
                'music_consent': 4, 'music_session': 4, 'ai_key': 4, 'ai_model': 4,
                'log': 5, 'storage': 5, 'permissions': 6, 'confirm': 7, 'starting': 7}
    state = Setup(MEMBER, token='NEVER_SHOW_TOKEN', ai_api_key='NEVER_SHOW_KEY')
    for step, number in expected.items():
        state.step = step
        text = setup.wizard_panel(state, 'Setup', lines=['Use the current controls.'])
        assert f'Step {number} of 7' in text
        assert state.token not in text and state.ai_api_key not in text
    state.step = 'unknown'
    assert '/clone' in setup.wizard_progress(state)


def test_wzgram_wizard_native_controls_and_unicode_fallback(tmp_path):
    from agent.ui.theme import Theme
    ctx, _, _ = build(tmp_path)
    ctx.theme = Theme(custom_emoji={})
    state = Setup(MEMBER, step='permissions')
    keyboard = ctx.clone_setup.permissions_keyboard(state)
    assert keyboard.inline_keyboard[0][0].style == ButtonStyle.PRIMARY
    for row in keyboard.inline_keyboard:
        assert len(row) <= 2
        for button in row:
            assert button.__class__.__module__.startswith('pyrogram.')
            assert button.icon_custom_emoji_id is None
            assert len(button.callback_data.encode()) <= 64
    assert keyboard.inline_keyboard[-1][0].callback_data.endswith(':cancel')
