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
