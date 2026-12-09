"""Private, expiring clone setup. Reviewed feature templates and combined suites.

Music requires explicit session consent and PostgreSQL account exclusivity.
Tokens are validated against Telegram, never echoed or logged.
"""
from __future__ import annotations

from ...platform.commands import command_name

import asyncio
import html
import logging
import secrets
import time
from weakref import WeakValueDictionary
from dataclasses import dataclass, field, replace

import aiohttp
from pyrogram.enums import ButtonStyle
from pyrogram.types import InlineKeyboardMarkup as Keyboard

from ...ui.tables import kv_table, panel
from ...utils.rich import reply, edit
from .store import Clone, parse_token
from .manager import CloneError
from .catalog import (TEMPLATES, TEMPLATE_PLUGINS, plan_selection, selection_label,
                      FACTORY_TEMPLATES, describe_template, validate_identity_text)
from ...platform.credentials import validate_ai_key, validate_ai_model, CredentialError
from ...platform.selection import SelectionError
from .assistant import validate_session
from ...platform.voice import capability


logger = logging.getLogger(__name__)


class SetupError(RuntimeError):
    pass


async def telegram(token, method, **payload):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(f'https://api.telegram.org/bot{token}/{method}', json=payload) as response:
                body = await response.json()
        if not isinstance(body, dict) or not body.get('ok') or not isinstance(body.get('result'), dict):
            raise SetupError('Telegram did not confirm those credentials or permissions. Check them and retry.')
        return body['result']
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        raise SetupError('Telegram verification is unavailable. No clone was created.') from None


@dataclass
class Setup:
    user_id: int
    nonce: str = field(default_factory=lambda: secrets.token_hex(8))
    expires: float = field(default_factory=lambda: time.monotonic() + 600)
    step: str = 'token'
    token: str = field(default='', repr=False)
    bot_id: int = 0
    username: str = ''
    log_channel: int | None = None
    storage_channel: int | None = None
    template: str = 'files'
    factory_template: str = ''
    presentation_style: str = 'native'
    name: str = ''
    welcome_text: str = ''
    help_text: str = ''
    about_text: str = ''
    selected_plugins: tuple[str, ...] | None = None
    ai_api_key: str = field(default='', repr=False)
    ai_model: str = ''
    assistant_session: str = field(default='', repr=False)


class CloneSetup:
    def __init__(self, ctx, store, manager, entitled, quota, api=telegram):
        self.ctx, self.store, self.manager = ctx, store, manager
        self.entitled, self.quota, self.api = entitled, quota, api
        self.sessions = {}
        self._managed_offers = {}
        self._managed_versions = {}
        self._locks = WeakValueDictionary()
        self._finish_lock = asyncio.Lock()

    def active(self, user_id):
        state = self.sessions.get(user_id)
        if state and state.step != 'starting' and state.expires <= time.monotonic():
            self.sessions.pop(user_id, None)
            state.token = ''
            state.ai_api_key = ''
            state.assistant_session = ''
            return None
        return state

    def cancel(self, user_id, *, expected=None):
        if expected is not None and self.sessions.get(user_id) is not expected:
            return
        state = self.sessions.pop(user_id, None)
        if state is not None:
            state.token = ''
            state.ai_api_key = ''
            state.assistant_session = ''

    def _at_step(self, state, step):
        """A detached/expired draft is never a valid mutation target."""
        return self.active(state.user_id) is state and state.step == step

    async def _eligible_step(self, state, step):
        allowed = await self.entitled(state.user_id)
        # Eligibility may yield while /cancel, expiry or another update wins.
        if not self._at_step(state, step):
            return False
        if not allowed:
            self.cancel(state.user_id)
            return False
        return True

    @staticmethod
    def wizard_progress(state):
        """Presentation of the existing state machine, not a new authority."""
        stages = ('Template', 'Connect bot', 'Design', 'Credentials if needed',
                  'Channels', 'Permissions', 'Final review')
        step = state.step
        index = {'template': 0, 'token': 1, 'plugin': 2,
                 'music_consent': 3, 'music_session': 3, 'ai_key': 3, 'ai_model': 3,
                 'log': 4, 'storage': 4, 'permissions': 5,
                 'confirm': 6, 'starting': 6}.get(step, 2 if step.startswith('identity_') else None)
        if index is None:
            return 'Setup · use /clone to resume'
        return f'Step {index + 1} of {len(stages)} · {stages[index]}'

    def wizard_panel(self, state, title, **kwargs):
        subtitle = kwargs.pop('subtitle', None)
        progress = self.wizard_progress(state)
        kwargs['subtitle'] = progress + (' · ' + subtitle if subtitle else '')
        return panel(title, **kwargs)

    def step_help(self, state):
        """Only static guidance and expiry metadata; never draft credentials."""
        guidance = {
            'token': 'Use a bot token from BotFather, not a user session. Send it only in this private chat. Verification does not prove human BotFather ownership.',
            'music_consent': 'A user session grants account access, not just voice access. Use a dedicated account you control and continue only with its holder’s consent.',
            'music_session': 'Send only an authorized dedicated-account session. Never send a phone number, password or OTP. Revoke exposed sessions in Telegram Devices.',
            'ai_key': 'Use your own provider API key. Setup does not make a paid test request. Provider charges and model access depend on your account.',
            'ai_model': 'Enter a provider model identifier, not another API key. Model availability and billing depend on your provider.',
            'log': 'A log channel is optional: send its negative numeric ID or type skip. You and the clone must administer a supplied channel.',
            'storage': 'The archive destination is required for the selected FileStore setup. You and the clone must administer it, and the bot must be able to post.',
            'permissions': 'Review the declared permissions before continuing. Group tools still require separate owner approval and administrator activation.',
            'confirm': 'Create rechecks credentials, identity, capacity and channel rights. Creation can start work; opening help does not create anything.',
        }
        text = guidance.get(state.step, 'Use the current buttons to choose your configuration. Back may clear dependent inputs so they can be validated again.')
        if state.step.startswith('identity_'):
            text = 'Use plain presentation text, never credentials. Name allows 80 characters; welcome, help and about allow 1000. Theme accepts native or unicode. Type default to restore the template value.'
        return self.wizard_panel(state, 'Help for this step', icon=self.ctx.theme.emoji('info'),
            lines=[text], table=kv_table([('Draft time remaining', f'{max(0, int(state.expires - time.monotonic()))} seconds')]),
            note='Opening help does not extend expiry or save configuration. Credential-message deletion is best effort. Drafts do not survive a controller restart.',
            footer='Return to continue · /cancel discards this private draft')

    def keyboard(self, state, options):
        rows = [[self.ctx.theme.button(label, icon='back' if action.startswith(('input_back:', 'token_back', 'identity_back')) else 'arrow',
                    style=ButtonStyle.PRIMARY if action in ('apply', 'permissions_continue', 'music_consent') else ButtonStyle.DEFAULT,
                    callback_data=f'csetup:{state.nonce}:{action}')] for label, action in options]
        rows.append([self.ctx.theme.button('Help for this step', icon='info', callback_data=f'csetup:{state.nonce}:help:{state.step}')])
        rows.append([self.ctx.theme.button('Cancel setup', icon='back', callback_data=f'csetup:{state.nonce}:cancel')])
        return Keyboard(rows)

    def previous_input_step(self, state):
        plugins = self.plugins(state)
        return {
            'music_consent': 'plugin', 'music_session': 'music_consent',
            'ai_key': 'music_session' if 'music' in plugins else 'plugin',
            'ai_model': 'ai_key',
            'log': 'ai_model' if 'ai_agent' in plugins else 'music_session' if 'music' in plugins else 'plugin',
            'storage': 'log',
        }.get(state.step)

    def input_keyboard(self, state):
        options = [('Back', 'input_back:' + state.step)] if self.previous_input_step(state) else []
        if state.step == 'music_consent':
            options.insert(0, ('I control this dedicated account — continue', 'music_consent'))
        return self.keyboard(state, options)

    def token_options(self):
        # Read Telegram's cached capability; never add a startup/network lookup.
        me = getattr(getattr(self.ctx, 'client', None), 'me', None)
        return ([('Create a bot with Telegram', 'managed_create')]
                if getattr(me, 'can_manage_bots', None) is True else [])

    async def managed_creation(self, client, query, state):
        """Show a native creation request, never a token export or clone start."""
        from pyrogram.types import KeyboardButton, KeyboardButtonRequestManagedBot, ReplyKeyboardMarkup

        lock = self._locks.setdefault(state.user_id, asyncio.Lock())
        async with lock:
            allowed = await self.entitled(state.user_id)
            if (not allowed or self.active(state.user_id) is not state or state.step != 'token'
                    or getattr(getattr(client, 'me', None), 'can_manage_bots', None) is not True
                    or not self.store.encrypted() or self.store.count() >= self.ctx.settings.clone_limit
                    or len(self.store.by_owner(state.user_id)) >= self.quota(state.user_id)):
                await query.answer('Native bot creation is unavailable. Use /clone for private manual setup.', show_alert=True)
                return
            await query.answer('Open Telegram’s creation form below. Import still requires your consent.')
            # Acknowledgement yields; do not send a creation request after access changes.
            allowed = await self.entitled(state.user_id)
            if (not allowed or self.active(state.user_id) is not state or state.step != 'token'
                    or getattr(getattr(client, 'me', None), 'can_manage_bots', None) is not True
                    or not self.store.encrypted() or self.store.count() >= self.ctx.settings.clone_limit
                    or len(self.store.by_owner(state.user_id)) >= self.quota(state.user_id)):
                return
            await client.send_message(
                state.user_id,
                'Tap Create bot below to open Telegram’s native form. After creation, wait for the '
                'private managed-bot notice and use its /clone managed instruction to consent to '
                'credential import. Creating a Telegram bot alone does not create or start a clone. '
                'You can instead send a BotFather token privately, or /cancel this draft. '
                'Some Telegram clients may not support this button.',
                parse_mode=None,
                reply_markup=ReplyKeyboardMarkup(
                    [[KeyboardButton('Create bot', request_managed_bot=KeyboardButtonRequestManagedBot(
                        button_id=secrets.randbelow(2**31 - 1) + 1,
                        suggested_name='My Assistant',
                        suggested_username='Assistant' + secrets.token_hex(6) + 'Bot',
                    ))]],
                    resize_keyboard=True, one_time_keyboard=True,
                ),
            )

    def plugins(self, state):
        return state.selected_plugins if state.selected_plugins is not None else TEMPLATE_PLUGINS[state.template]

    def select_plugins(self, state, requested):
        """Edit a live draft only; validation precedes any mutation."""
        if self.active(state.user_id) is not state or state.step == 'starting':
            raise SetupError('Clone draft is no longer editable.')
        selection = plan_selection(requested)
        if not selection:
            # Explicit group-core-only guided selection, not legacy profile fallback.
            selection = ('moderation',)
        state.selected_plugins = selection
        if 'ai_agent' not in selection:
            state.ai_api_key, state.ai_model = '', ''
        if 'music' not in selection:
            state.assistant_session = ''
        return selection

    def selection_keyboard(self, state):
        selected = self.plugins(state)
        options = [(('✓ ' if slug in selected else '+ ') + name, 'toggle:' + slug)
                   for action, (slug, name, _) in TEMPLATES.items()
                   if action not in ('moderation', 'file_suite', 'full_suite')]
        return self.keyboard(state, options + [('Continue with selected plugins', 'apply')])

    def factory_keyboard(self, state):
        buttons = [self.ctx.theme.button(item.title, icon='bot',
                    callback_data=f'csetup:{state.nonce}:preset:{slug}')
                   for slug, item in FACTORY_TEMPLATES.items()]
        rows = [buttons[index:index+2] for index in range(0, len(buttons), 2)]
        rows.append([self.ctx.theme.button('Cancel setup', icon='back', callback_data=f'csetup:{state.nonce}:cancel')])
        return Keyboard(rows)

    def identity_options(self):
        return [('Display name', 'identity:name'), ('Welcome text', 'identity:welcome_text'),
                ('Help introduction', 'identity:help_text'), ('About text', 'identity:about_text'),
                ('Emoji theme', 'identity:presentation_style')]

    def preview_keyboard(self, state):
        def button(label, action, icon='gear', style=None):
            return self.ctx.theme.button(label, icon=icon, style=style,
                callback_data=f'csetup:{state.nonce}:{action}')
        rows = [[button('Continue', 'apply', 'arrow', ButtonStyle.PRIMARY)]]
        edits = [button(label, action) for label, action in self.identity_options()]
        rows.extend(edits[i:i+2] for i in range(0, len(edits), 2))
        rows.append([button('Extra features', 'extras'), button('Choose another template', 'back_templates', 'back')])
        rows.append([button('Cancel setup', 'cancel', 'back')])
        return Keyboard(rows)

    def template_review(self, state):
        info = describe_template(state.factory_template)
        item = info['template']
        manifests = self.selected_manifests(state)
        permissions = ', '.join(sorted({p for m in manifests for p in m.permissions})) or 'None declared'
        credentials = ', '.join(sorted({p for m in manifests for p in m.required_credentials})) or 'None declared'
        return self.wizard_panel(state, item.title, icon=self.ctx.theme.emoji('bot'),
            subtitle='Personalize your template · currently designing',
            lines=[html.escape(item.description), '<b>Setup checklist</b>',
                   *[html.escape(step) for step in info['checklist']]],
            table=kv_table([('Selected modules', selection_label(self.plugins(state))),
                            ('Permission requirements', permissions),
                            ('Credential names required', credentials)]),
            note='This is a configuration preview, not a readiness check. Group Management remains mandatory; optional group tools require approval and activation.')

    def selected_manifests(self, state):
        from ...modules import MODULES
        from ...platform.policy import GROUP_CORE
        selection = set(self.plugins(state)) | set(GROUP_CORE)
        return [m.MANIFEST for m in MODULES if m.MANIFEST.slug in selection]

    def permissions_review(self, state):
        manifests = self.selected_manifests(state)
        return self.wizard_panel(state, 'Review permissions', icon=self.ctx.theme.emoji('shield'),
            table=kv_table([('Selected features', selection_label(self.plugins(state))),
                ('Declared permissions', ', '.join(sorted({p for m in manifests for p in m.permissions})) or 'None declared'),
                ('Credential names required', ', '.join(sorted({p for m in manifests for p in m.required_credentials})) or 'None declared')]),
            lines=['Grant only the administrator rights needed for the features you use.',
                   'Optional group plugins still need owner approval and administrator activation.',
                   'Channel access is rechecked on creation. Registration is not a live provider or voice readiness test.'],
            footer='Continue to final review · no clone has been created')

    def permissions_keyboard(self, state):
        return self.keyboard(state, [('Continue to review', 'permissions_continue'), ('Back to features', 'permissions_back')])

    def review_keyboard(self, state):
        def button(label, action, icon, style=None):
            return self.ctx.theme.button(label, icon=icon, style=style,
                callback_data=f'csetup:{state.nonce}:{action}')
        rows = [[button('Create clone', 'create', 'bolt', ButtonStyle.PRIMARY)],
                [button('Edit plugins', 'edit_plugins', 'gear')]]
        if state.factory_template:
            rows[-1].append(button('Back to permissions', 'review_back', 'back'))
        rows.append([button('Cancel setup', 'cancel', 'back')])
        return Keyboard(rows)

    def review(self, state):
        return self.wizard_panel(state, 'Clone review', icon=self.ctx.theme.emoji('diamond'),
            subtitle=f"{self.ctx.theme.emoji('shield')} Final review · create only when you are ready",
            table=kv_table([
                ('Bot', '@' + state.username if state.username else str(state.bot_id)),
                ('Owner', str(state.user_id)), ('Plugins', selection_label(self.plugins(state))),
                ('Template', FACTORY_TEMPLATES[state.factory_template].title if state.factory_template else 'Custom selection'),
                ('Display name', state.name or 'Template default'),
                ('Emoji theme', state.presentation_style),
                ('Log channel', str(state.log_channel) if state.log_channel else 'not configured'),
                ('Archive channel', str(state.storage_channel) if state.storage_channel else 'not configured'),
                ('Credentials', 'held privately for setup; never displayed'),
            ]),
            note='The authenticated token sender becomes Owner. Group use still needs approval and activation. '
                 'Creating does not prove human BotFather ownership or live voice playback.',
            footer='Create rechecks identity, channel permissions and capacity · /cancel discards the draft')

    async def resume(self, message, state):
        if state.step == 'starting':
            await reply(message, 'Creation is already starting. Do not resend credentials; check /mybots for the result.')
            return
        prompts = {
            'token': 'Send the bot token from @BotFather in this private chat.',
            'plugin': 'Choose the feature for this isolated clone.',
            'music_consent': 'Music uses your own authorized assistant session. Continue only with the account holder’s consent.',
            'music_session': 'Send your authorized assistant session only. Never send a phone number, password or OTP.',
            'ai_key': 'Send your own provider API key. Never share someone else’s credentials.',
            'ai_model': 'Send the model name for your provider credentials.',
            'log': 'Send a log channel ID or skip. You and the clone must administer the channel.',
            'storage': 'Send the FileStore archive channel ID. You and the clone must administer it.',
        }
        if state.step == 'permissions':
            await reply(message, self.permissions_review(state), reply_markup=self.permissions_keyboard(state))
            return
        if state.step == 'template':
            await reply(message, self.wizard_panel(state, 'Choose your bot template', lines=['Choose a starting point. No credentials have been saved.']),
                        reply_markup=self.factory_keyboard(state))
            return
        options = []
        if state.step == 'token':
            options = ([('Back', 'token_back')] if state.factory_template else []) + self.token_options()
        elif state.step == 'plugin':
            options = [(value[1], key) for key, value in TEMPLATES.items()]
        elif state.step == 'music_consent':
            options = [('I consent · continue', 'music_consent')]
        elif state.step == 'confirm':
            options = [('Edit plugins', 'edit_plugins'), ('Create clone', 'create')]
        if state.step == 'plugin' and state.factory_template:
            await reply(message, self.template_review(state), reply_markup=self.preview_keyboard(state))
            return
        if state.step.startswith('identity_'):
            await reply(message, 'Send plain text for ' + state.step.removeprefix('identity_').replace('_', ' ') + '. Limit 80 for name, 1000 for other text; default restores template copy.',
                        reply_markup=self.keyboard(state, [('Back', 'identity_back')]))
            return
        if self.previous_input_step(state):
            options = [('Back', 'input_back:' + state.step)] + options
        body = self.review(state) if state.step == 'confirm' else self.wizard_panel(state,
            'Resume clone setup', icon=self.ctx.theme.emoji('bot'),
            table=kv_table([('Current step', state.step.replace('_', ' ')),
                            ('Time remaining', f'{max(0, int(state.expires - time.monotonic()))} seconds')]),
            lines=[prompts.get(state.step, 'Use the current setup controls.')],
            note='Your draft was preserved; expiry was not extended. Credential messages are deleted best-effort, not guaranteed.',
            footer='/cancel discards this draft · /clone resumes it')
        await reply(message, body, reply_markup=self.factory_keyboard(state) if state.step == 'plugin' and not state.factory_template else (self.review_keyboard(state) if state.step == 'confirm' else self.keyboard(state, options)))

    async def begin(self, message, *, managed_import=False):
        user_id = getattr(getattr(message, 'from_user', None), 'id', None)
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            await reply(message, 'Use your personal Telegram identity in private chat to set up a clone.')
            return
        if message.chat.id != user_id:
            await reply(message, 'Open this bot privately and send /clone. Never send tokens in groups.')
            return
        if not await self.entitled(user_id):
            await reply(message, 'Clone setup requires bot premium, including for Owner and sudo users.')
            return
        existing = self.active(user_id)
        if existing is not None:
            await self.resume(message, existing)
            return
        if self.store.count() >= self.ctx.settings.clone_limit or len(self.store.by_owner(user_id)) >= self.quota(user_id):
            await reply(message, 'Clone capacity is reached. No token is needed; use /mybots to manage existing clones.')
            return
        if not self.store.encrypted():
            await reply(message, panel('Clone encryption needs setup', icon=self.ctx.theme.emoji('lock'),
                table=kv_table([('Status', 'No encryption key configured'),
                                ('Who sets it', 'Deployment Owner only'),
                                ('Other commands', 'Available without clone encryption setup')]),
                lines=['<code>TOKEN_KEY</code> encrypts stored clone bot tokens, AI keys and assistant sessions.',
                       'It is not your BotFather token, Telegram password or OTP. Clone users do not supply this key.'],
                note='Deployment Owner: configure a stable random TOKEN_KEY in the hosting environment and keep a secure backup. '
                     'Do not send it in Telegram or chat. Do not replace an existing key without a migration plan.',
                footer='No credentials requested · no draft created · /mybots manages existing clones'))
            return
        # Bound abandoned secrets in memory; restarting cancels all setup drafts.
        for uid in tuple(self.sessions):
            self.active(uid)
        if len(self.sessions) >= 100 and user_id not in self.sessions:
            await reply(message, 'Setup is busy. Please try again later.')
            return
        self.cancel(user_id)
        state = Setup(user_id, step='token' if managed_import else 'template')
        self.sessions[user_id] = state
        if not managed_import:
            await reply(message, self.wizard_panel(state, 'Choose your bot template', icon=self.ctx.theme.emoji('bot'),
                lines=['Choose a starting point before sharing credentials. Every template uses registered clone-compatible modules.',
                       'Your private draft expires in 10 minutes. Cancel discards it.']),
                reply_markup=self.factory_keyboard(state))
            return
        await reply(message, self.wizard_panel(state, 'Clone studio', icon=self.ctx.theme.emoji('bot'),
            lines=[f"{self.ctx.theme.emoji('diamond')} Premium setup · {self.ctx.theme.emoji('shield')} Private credentials",
                   ('Managed credential import requested. I will verify the bot before asking for configuration.'
                    if managed_import else 'Send the token from @BotFather. I will verify the bot before asking for configuration.'),
                   'Setup expires in 10 minutes. Send /cancel to discard it.'],
            footer='The authenticated person completing setup becomes the clone owner.'),
            reply_markup=self.keyboard(state, self.token_options() if not managed_import else []))

    def offer_managed(self, user_id, bot_id):
        """Remember only Telegram-attested identities, never tokens, for ten minutes."""
        now = time.monotonic()
        self._managed_offers = {key: expiry for key, expiry in self._managed_offers.items()
                                if expiry > now}
        self._managed_versions = {key: nonce for key, nonce in self._managed_versions.items()
                                  if key in self._managed_offers}
        key = (user_id, bot_id)
        if (type(user_id) is not int or user_id <= 0 or type(bot_id) is not int
                or bot_id <= 0 or bot_id == self.ctx.settings.bot_id or self.store.get(bot_id)):
            return False
        if len(self._managed_offers) >= 100 and key not in self._managed_offers:
            return False
        self._managed_offers[key] = now + 600
        self._managed_versions[key] = secrets.token_hex(12)
        return True

    def _managed_current(self, key, version):
        return (bool(version) and self._managed_offers.get(key, 0) > time.monotonic()
                and secrets.compare_digest(self._managed_versions.get(key, ''), version))

    def managed_payload(self, user_id, bot_id):
        key = (user_id, bot_id)
        version = self._managed_versions.get(key)
        if self._managed_current(key, version):
            return f'managed_{bot_id}_{version}'
        return None

    async def open_managed_link(self, client, message, rest):
        # Treat a link as untrusted input, not proof of who pressed it.
        bot, sep, nonce = rest.partition('_')
        if (not sep or not bot.isascii() or not bot.isdigit() or len(bot) > 20
                or len(nonce) != 24 or any(c not in '0123456789abcdef' for c in nonce)):
            await reply(message, 'This managed-bot import link is invalid. Use your latest private notice or /clone.')
            return
        await self.import_managed(client, message, int(bot), offer_version=nonce)

    async def _accept_token(self, message, state, token, *, expected_bot_id=None, offer_version=None):
        user_id = state.user_id
        if not isinstance(token, str):
            raise SetupError('Telegram did not return a valid bot credential.')
        ok, _, bot_id = parse_token(token)
        if not ok or (expected_bot_id is not None and bot_id != expected_bot_id):
            raise SetupError('That token format or managed bot identity is invalid.')
        if bot_id == self.ctx.settings.bot_id or self.store.get(bot_id):
            raise SetupError('That bot is already managed here or is the main bot.')
        allowed = await self.entitled(user_id)
        if not allowed or self.active(user_id) is not state or state.step != 'token':
            return False
        me = await self.api(token, 'getMe')
        allowed = await self.entitled(user_id)
        if not allowed or self.active(user_id) is not state or state.step != 'token':
            return False
        if (expected_bot_id is not None
                and not self._managed_current((user_id, expected_bot_id), offer_version)):
            raise SetupError('Managed import consent expired or a newer notice replaced it. No credential was saved.')
        if (not self.store.encrypted() or self.store.count() >= self.ctx.settings.clone_limit
                or len(self.store.by_owner(user_id)) >= self.quota(user_id)):
            raise SetupError('Clone encryption or capacity is no longer available. No credential was saved.')
        if bot_id == self.ctx.settings.bot_id or self.store.get(bot_id):
            raise SetupError('That bot is already managed here or is the main bot.')
        if me.get('is_bot') is not True or me.get('id') != bot_id:
            raise SetupError('Telegram did not confirm a matching bot identity.')
        state.token, state.bot_id = token, bot_id
        state.username = str(me.get('username') or '')
        state.step = 'plugin'
        if state.factory_template:
            await reply(message, self.template_review(state), reply_markup=self.preview_keyboard(state))
            return True
        await reply(message, self.wizard_panel(state, 'Choose clone features', icon=self.ctx.theme.emoji('sparkles'),
            lines=[f"Verified bot: <b>@{html.escape(state.username)}</b>",
                   'Mandatory group moderation stays available with every template.'],
            footer='Music requires a dedicated assistant session. AI requires your own provider key and model.'),
            reply_markup=self.factory_keyboard(state))
        return True

    async def import_managed(self, client, message, bot_id, *, offer_version=None):
        """Explicit private consent imports only a recent Telegram-attested bot.

        This never revokes a token or replaces an existing clone's credentials.
        The regular setup's final create confirmation remains required.
        """
        user = getattr(message, 'from_user', None)
        user_id = getattr(user, 'id', None)
        if (getattr(user, 'is_bot', False) or getattr(message, 'sender_chat', None) is not None
                or type(user_id) is not int or user_id <= 0 or type(bot_id) is not int or bot_id <= 0
                or getattr(getattr(message, 'chat', None), 'id', None) != user_id):
            return
        key = (user_id, bot_id)
        version = offer_version if offer_version is not None else self._managed_versions.get(key)
        if not self._managed_current(key, version):
            await reply(message, 'No recent managed-bot event matches your identity and that bot. Use /clone for manual private setup.')
            return
        if self.active(user_id) is None:
            await self.begin(message, managed_import=True)
        state = self.active(user_id)
        if state is None:
            return
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            if self.active(user_id) is state and state.step == 'template':
                state.step = 'token'  # explicit managed-import consent may precede template choice
            if self.active(user_id) is not state or state.step != 'token':
                await reply(message, 'A setup is already in progress. Finish it or /cancel before importing another bot.')
                return
            if (not self._managed_current(key, version)
                    or not await self.entitled(user_id) or not self.store.encrypted()
                    or self.store.count() >= self.ctx.settings.clone_limit
                    or len(self.store.by_owner(user_id)) >= self.quota(user_id)
                    or self.store.get(bot_id) or bot_id == self.ctx.settings.bot_id):
                await reply(message, 'Managed import is no longer available. Check access and capacity with /mybots.')
                return
            if (self.active(user_id) is not state or state.step != 'token'
                    or not self._managed_current(key, version)):
                return
            try:
                # Never use the revoke/replace API. Avoid exception text containing credentials.
                try:
                    token = await asyncio.wait_for(client.get_managed_bot_token(bot_id), timeout=15)
                except Exception:
                    raise SetupError('Telegram could not export that managed bot credential. No clone was created.') from None
                if self.active(user_id) is not state:
                    return
                if not self._managed_current(key, version):
                    await reply(message, 'Managed import expired or a newer notice replaced it. Use your latest private notice; no credential was saved.')
                    return
                if await self._accept_token(message, state, token, expected_bot_id=bot_id, offer_version=version):
                    # A newer event arriving during the feature-panel send remains usable.
                    if self._managed_versions.get(key) == version:
                        self._managed_offers.pop(key, None)
                        self._managed_versions.pop(key, None)
            except SetupError as exc:
                await reply(message, str(exc))

    async def receive(self, client, message):
        user_id = getattr(getattr(message, 'from_user', None), 'id', None)
        if user_id is None or getattr(getattr(message, 'chat', None), 'id', None) != user_id:
            return
        state = self.active(user_id)
        if state is None:
            return
        step = state.step
        text = (getattr(message, 'text', '') or '').strip()
        if command_name(text) == 'cancel':
            if state.step == 'starting':
                await reply(message, 'Creation is already starting. Manage the result through /mybots.')
                return
            self.cancel(user_id)
            await reply(message, 'Clone setup cancelled; the draft was discarded.')
            return
        if command_name(text) is not None and state.step not in ('ai_key', 'music_session'):
            return
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            if not self._at_step(state, step):
                return
            allowed = await self.entitled(user_id)
            if not self._at_step(state, step):
                return
            if not allowed:
                self.cancel(user_id)
                await reply(message, 'Clone access is no longer available. Setup cancelled.')
                return
            try:
                if state.step == 'template':
                    try:
                        await message.delete()
                    except Exception:
                        pass
                    if not parse_token(text)[0]:
                        await reply(message, 'Choose a template using the current buttons before sending credentials.')
                        return
                    state.step = 'token'
                    await self._accept_token(message, state, text)
                elif state.step == 'token':
                    try:
                        await message.delete()
                    except Exception:
                        pass  # best effort: Telegram/cloud history is not a secret vault
                    await self._accept_token(message, state, text)
                elif state.step.startswith('identity_'):
                    field = state.step.removeprefix('identity_')
                    limit = 80 if field == 'name' else 1000
                    if (not text or len(text) > limit or any(ord(c) < 32 and c not in '\n\t' for c in text)):
                        raise SetupError('Send nonempty plain text within the stated limit, or default.')
                    try:
                        validate_identity_text(field, text)
                        if any(secret and secret in text for secret in (state.token, state.ai_api_key, state.assistant_session)):
                            raise ValueError
                    except ValueError:
                        try:
                            await message.delete()
                        except Exception:
                            pass
                        raise SetupError('Use plain presentation text, never credentials. Nothing was saved.') from None
                    setattr(state, field, ('native' if field == 'presentation_style' else '') if text.lower() == 'default' else text)
                    state.step = 'plugin'
                    await reply(message, self.template_review(state), reply_markup=self.preview_keyboard(state))
                elif state.step == 'music_session':
                    try:
                        await message.delete()
                    except Exception:
                        pass
                    if not self._at_step(state, step) or not await self._eligible_step(state, step):
                        return
                    try:
                        normalized = validate_session(text)
                    except Exception:
                        raise SetupError('That session is unsupported. Use a production Telethon IPv4 StringSession on port 443; never send a phone number, password or OTP.') from None
                    state.assistant_session = normalized
                    if 'ai_agent' in self.plugins(state):
                        state.step = 'ai_key'
                        await reply(message, self.wizard_panel(state, 'Continue setup', lines=['Session structure accepted, not yet authorized. Account identity and exclusivity are checked at startup. Next send this clone’s own OpenAI API key; it will be encrypted. Messages are deleted best-effort, not guaranteed. No paid validation request is made.']), reply_markup=self.input_keyboard(state))
                    else:
                        state.step = 'log'
                        await reply(message, self.wizard_panel(state, 'Continue setup', lines=['Session structure accepted, not yet authorized. Account identity and exclusivity are checked at startup. Send a log channel id, or skip.']), reply_markup=self.input_keyboard(state))
                elif state.step == 'ai_key':
                    try:
                        await message.delete()
                    except Exception:
                        pass
                    if not self._at_step(state, step) or not await self._eligible_step(state, step):
                        return
                    try:
                        validate_ai_key(text)
                    except CredentialError:
                        raise SetupError('Send an OpenAI API key beginning with sk-. It is not validated with a paid request.')
                    state.ai_api_key = text
                    state.step = 'ai_model'
                    await reply(message, self.wizard_panel(state, 'Continue setup', lines=['Send the OpenAI model id to use. Compatibility and billing depend on your provider account. No test request is made during setup.']), reply_markup=self.input_keyboard(state))
                elif state.step == 'ai_model':
                    try:
                        validate_ai_model(text)
                    except CredentialError:
                        raise SetupError('Send a model id of at most 128 letters, numbers or model-id punctuation, without spaces.')
                    state.ai_model = text
                    state.step = 'log'
                    await reply(message, self.wizard_panel(state, 'Continue setup', lines=['Send a log channel id, or skip. Your AI key will not appear in logs or setup panels.']), reply_markup=self.input_keyboard(state))
                elif state.step in ('log', 'storage'):
                    if state.step == 'log' and text.lower() == 'skip':
                        state.log_channel = None
                    else:
                        try:
                            channel = int(text)
                        except ValueError:
                            raise SetupError('Send a numeric Telegram channel id, such as -1001234567890.') from None
                        if not -(2**63) < channel < 0:
                            raise SetupError('A negative Telegram channel id is required.')
                        chat = await self.api(state.token, 'getChat', chat_id=channel)
                        if not self._at_step(state, step):
                            return
                        if chat.get('type') != 'channel':
                            raise SetupError('Choose a channel, not a user or group.')
                        for uid in (state.bot_id, user_id):
                            member = await self.api(state.token, 'getChatMember', chat_id=channel, user_id=uid)
                            if not self._at_step(state, step):
                                return
                            if member.get('status') not in ('administrator', 'creator'):
                                raise SetupError('Both you and the clone bot must administer this channel.')
                            if uid == state.bot_id and member.get('status') != 'creator' and not member.get('can_post_messages'):
                                raise SetupError('Grant the clone bot permission to post in this channel.')
                        if not await self._eligible_step(state, step):
                            return
                        if state.step == 'log':
                            state.log_channel = channel
                        else:
                            state.storage_channel = channel
                    if state.step == 'log' and ('filestore' in self.plugins(state)):
                        state.step = 'storage'
                        await reply(message, self.wizard_panel(state, 'Continue setup', lines=['Send the FileStore archive channel id. Add the clone bot as an administrator with permission to post. You must administer it too.']), reply_markup=self.input_keyboard(state))
                    else:
                        if state.factory_template:
                            state.step = 'permissions'
                            await reply(message, self.permissions_review(state), reply_markup=self.permissions_keyboard(state))
                        else:
                            state.step = 'confirm'
                            await reply(message, self.review(state), reply_markup=self.review_keyboard(state))
                else:
                    await reply(message, 'Use the buttons on the latest setup panel, or /cancel.')
            except (SetupError, SelectionError, CloneError) as exc:
                await reply(message, str(exc), reply_markup=self.input_keyboard(state))

    async def press(self, client, query, rest):
        user_id = getattr(getattr(query, 'from_user', None), 'id', None)
        state = self.active(user_id)
        origin = getattr(getattr(query, 'message', None), 'chat', None)
        nonce, _, action = rest.partition(':')
        if not state or nonce != state.nonce or getattr(origin, 'id', None) != user_id:
            await query.answer('This setup is expired or belongs to someone else.', show_alert=True)
            return
        step = state.step
        allowed = await self.entitled(user_id)
        if not self._at_step(state, step):
            await query.answer('This setup changed or expired. Use /clone to resume the current draft.', show_alert=True)
            return
        if not allowed:
            self.cancel(user_id)
            await query.answer('Clone access is no longer available.', show_alert=True)
            return
        if action.startswith(('help:', 'resume:')):
            kind, _, source = action.partition(':')
            if source != state.step or state.step == 'starting':
                await query.answer('Use the current setup step. Open /clone to resume.', show_alert=True)
                return
            if kind == 'help':
                await edit(query, self.step_help(state), reply_markup=Keyboard([
                    [self.ctx.theme.button('Return to this step', icon='back',
                        callback_data=f'csetup:{state.nonce}:resume:{state.step}')],
                    [self.ctx.theme.button('Cancel setup', icon='back', callback_data=f'csetup:{state.nonce}:cancel')]]))
            else:
                await self.resume(query.message, state)
            await query.answer()
            return
        if action == 'managed_create':
            await self.managed_creation(client, query, state)
            return
        if action == 'cancel':
            if state.step == 'starting':
                await query.answer('Creation is already starting. Manage the result through /mybots.', show_alert=True)
                return
            self.cancel(user_id)
            await query.answer('Setup cancelled.')
            return
        if action.startswith('input_back:'):
            source = action.partition(':')[2]
            target = self.previous_input_step(state)
            if source != state.step or target is None:
                await query.answer('Use the current setup step.', show_alert=True)
                return
            # Re-entered inputs must be validated again. Never echo saved credentials.
            state.log_channel = state.storage_channel = None
            if target in ('plugin', 'music_consent', 'music_session'):
                state.assistant_session = state.ai_api_key = state.ai_model = ''
            elif target == 'ai_key':
                state.ai_api_key = state.ai_model = ''
            elif target == 'ai_model':
                state.ai_model = ''
            state.step = target
            await self.resume(query.message, state)
            await query.answer('Back. Re-enter any cleared input; credentials are never displayed.')
            return
        if action == 'permissions_continue' and state.step == 'permissions':
            state.step = 'confirm'
            await edit(query, self.review(state), reply_markup=self.review_keyboard(state))
            await query.answer()
            return
        if action == 'review_back' and state.step == 'confirm' and state.factory_template:
            state.step = 'permissions'
            await edit(query, self.permissions_review(state), reply_markup=self.permissions_keyboard(state))
            await query.answer()
            return
        if action == 'permissions_back' and state.step == 'permissions':
            state.step = 'plugin'
            await edit(query, self.template_review(state), reply_markup=self.preview_keyboard(state))
            await query.answer()
            return
        if action == 'token_back' and state.step == 'token' and state.factory_template:
            state.factory_template = ''
            state.selected_plugins = None
            state.step = 'template'
            await edit(query, self.wizard_panel(state, 'Choose your bot template', lines=['No credentials have been saved.']),
                       reply_markup=self.factory_keyboard(state))
            await query.answer()
            return
        if action.startswith('preset:') and state.step == 'template':
            key = action.partition(':')[2]
            if key not in FACTORY_TEMPLATES:
                await query.answer('This template is unavailable.', show_alert=True)
                return
            self.select_plugins(state, FACTORY_TEMPLATES[key].plugins)
            state.factory_template = key
            state.step = 'token'
            await edit(query, self.wizard_panel(state, 'Connect your own bot', lines=[
                'Selected: ' + FACTORY_TEMPLATES[key].title,
                'Send the token from BotFather in this private chat. It will be verified, never displayed.',
                'Credential message deletion is best effort. Setup expires after ten minutes.']),
                reply_markup=self.keyboard(state, [('Back', 'token_back'), *self.token_options()]))
            await query.answer()
            return
        if action == 'back_templates' and state.step == 'plugin':
            state.factory_template = ''
            await edit(query, self.wizard_panel(state, 'Choose your bot template', lines=['Choose a starting point. Every template uses existing registered modules.']),
                       reply_markup=self.factory_keyboard(state))
            await query.answer()
            return
        if action.startswith('preset:') and state.step == 'plugin':
            key = action.partition(':')[2]
            item = FACTORY_TEMPLATES.get(key)
            if item is None:
                await query.answer('This template is unavailable. Reopen the current setup.', show_alert=True)
                return
            self.select_plugins(state, item.plugins)
            state.factory_template = key
            await edit(query, self.template_review(state), reply_markup=self.keyboard(state,
                [('Continue', 'apply'), ('Extra features', 'extras'), *self.identity_options(),
                 ('Choose another template', 'back_templates')]))
            await query.answer()
            return
        if action == 'extras' and state.step == 'plugin':
            await edit(query, self.wizard_panel(state, 'Extra features', lines=['Only registered clone-compatible modules can be selected. Group Management is always included.']),
                       reply_markup=self.selection_keyboard(state))
            await query.answer()
            return
        if action.startswith('identity:') and state.step == 'plugin' and state.factory_template:
            field = action.partition(':')[2]
            if field not in ('name', 'welcome_text', 'help_text', 'about_text', 'presentation_style'):
                await query.answer('Unknown identity field.', show_alert=True)
                return
            state.step = 'identity_' + field
            await edit(query, self.wizard_panel(state, 'Personalize your bot', lines=[
                ('Send native or unicode for the emoji theme.' if field == 'presentation_style' else 'Send plain text for ' + field.replace('_', ' ') + '.'),
                'Limit: ' + ('80' if field == 'name' else '1000') + ' characters. HTML is displayed as text.',
                'Send default to restore the template default. No Telegram profile is changed.']),
                reply_markup=self.keyboard(state, [('Back', 'identity_back')]))
            await query.answer()
            return
        if action == 'identity_back' and state.step.startswith('identity_'):
            state.step = 'plugin'
            await edit(query, self.template_review(state), reply_markup=self.preview_keyboard(state))
            await query.answer()
            return
        if action == 'music_consent' and state.step == 'music_consent':
            state.step = 'music_session'
            await edit(query, self.wizard_panel(state, 'Private assistant session', icon=self.ctx.theme.emoji('gear'),
                lines=['Send a pre-generated Telethon StringSession for a dedicated account you control.',
                       'Never send a phone number, password, recovery code or OTP. Use /cancel to stop.']), reply_markup=self.input_keyboard(state))
            await query.answer()
            return
        if action == 'edit_plugins' and state.step == 'confirm':
            state.step = 'plugin'
            await edit(query, self.wizard_panel(state, 'Select clone plugins', lines=[
                'Group Management is always included. Toggle optional plugins, then continue.',
                'New selections recheck credentials and channels before creation.']),
                reply_markup=self.selection_keyboard(state))
            await query.answer()
            return
        if action.startswith('toggle:') and state.step == 'plugin':
            slug = action.partition(':')[2]
            choices = {value[0] for key, value in TEMPLATES.items()
                       if key not in ('moderation', 'file_suite', 'full_suite')}
            if slug not in choices:
                await query.answer('Unsupported optional plugin.', show_alert=True)
                return
            selected = set(self.plugins(state))
            selected.symmetric_difference_update({slug})
            self.select_plugins(state, selected)
            await edit(query, self.wizard_panel(state, 'Select clone plugins', lines=[
                'Group Management is always included.', selection_label(self.plugins(state))]),
                reply_markup=self.selection_keyboard(state))
            await query.answer()
            return
        if (action in TEMPLATES or action == 'apply') and state.step == 'plugin':
            if action in TEMPLATES:
                self.select_plugins(state, TEMPLATE_PLUGINS[action])
                state.template = action
            if 'music' in self.plugins(state):
                ok, _ = capability('dependency-check-only')
                db = getattr(self.ctx, 'db', None)
                if not ok or db is None or not db.connected or not self.ctx.settings.database_url:
                    await query.answer('Music setup requires an available database and installed voice dependencies. Do not send a session.', show_alert=True)
                    return
                state.step = 'music_consent'
                await edit(query, self.wizard_panel(state, 'Assistant account consent', icon=self.ctx.theme.emoji('shield'),
                    lines=['A session string grants access to a Telegram USER account, not just voice calls.',
                           'Use only a dedicated account you control. Never use your personal account.',
                           'The session is encrypted at rest, but the running service must decrypt it.',
                           'Telegram messages are deleted best-effort; chat history is not a credential vault.',
                           'You can cancel now. Revoke the session in Telegram Devices to invalidate access.']),
                    reply_markup=self.input_keyboard(state))
                await query.answer()
                return
            if 'ai_agent' in self.plugins(state):
                state.step = 'ai_key'
                await edit(query, self.wizard_panel(state, 'Private AI credentials', icon=self.ctx.theme.emoji('gear'),
                    lines=['Send your own OpenAI API key here. It will be encrypted with TOKEN_KEY.',
                           'Only explicit questions go to the provider; no group history or autonomous actions.',
                           'Messages are deleted best-effort. Telegram history is not a secret vault; cancel if you prefer not to send credentials here.']), reply_markup=self.input_keyboard(state))
                await query.answer()
                return
            state.step = 'log'
            await edit(query, self.wizard_panel(state, 'Clone log channel', icon=self.ctx.theme.emoji('gear'),
                lines=['Send a log channel id, or send <code>skip</code>. Both you and the clone must administer the channel.']), reply_markup=self.input_keyboard(state))
            await query.answer()
            return
        if action != 'create' or state.step != 'confirm':
            await query.answer('Use the current setup step.', show_alert=True)
            return
        snapshot = replace(state)
        await query.answer('Checking and starting your clone…')
        async with self._finish_lock:
            if not self._at_step(state, 'confirm') or not await self._eligible_step(state, 'confirm'):
                return
            if state != snapshot:
                return
            limit = self.quota(user_id)
            if len(self.store.by_owner(user_id)) >= limit or self.store.count() >= self.ctx.settings.clone_limit:
                await reply(query.message, 'Clone capacity was reached. No clone was created.')
                return
            # Revalidate identity immediately before persisting/starting.
            try:
                me = await self.api(state.token, 'getMe')
                if not self._at_step(state, 'confirm') or state != snapshot:
                    return
                if me.get('id') != state.bot_id or me.get('is_bot') is not True or self.store.get(state.bot_id):
                    raise SetupError('Bot identity or availability changed. Restart setup.')
                for channel in (state.log_channel, state.storage_channel):
                    if channel is None:
                        continue
                    for uid in (state.bot_id, user_id):
                        member = await self.api(state.token, 'getChatMember', chat_id=channel, user_id=uid)
                        if not self._at_step(state, 'confirm') or state != snapshot:
                            return
                        if member.get('status') not in ('administrator', 'creator'):
                            raise SetupError('Channel administrator permissions changed. Restart setup.')
                        if uid == state.bot_id and member.get('status') != 'creator' and not member.get('can_post_messages'):
                            raise SetupError('The clone can no longer post in the configured channel.')
                if not await self._eligible_step(state, 'confirm') or state != snapshot:
                    return
                if self.store.get(state.bot_id):
                    raise SetupError('That bot was added while setup was running. No duplicate was created.')
                # Validation occurs before persistence; Premium was just rechecked.
                candidate = Clone(bot_id=state.bot_id, owner_id=user_id, token=state.token,
                    selected_plugins=self.plugins(state), factory_template=state.factory_template,
                    name=state.name, welcome_text=state.welcome_text, help_text=state.help_text, about_text=state.about_text, presentation_style=state.presentation_style, ai_api_key=state.ai_api_key or None,
                    ai_model=state.ai_model or None, assistant_session=state.assistant_session or None)
                self.manager.settings_for(candidate, premium=True)
                if not await self._eligible_step(state, 'confirm') or state != snapshot:
                    return
                limit = self.quota(user_id)
                if len(self.store.by_owner(user_id)) >= limit or self.store.count() >= self.ctx.settings.clone_limit:
                    raise SetupError('Clone capacity changed during validation. No clone was created.')
                state.step = 'starting'
                record = Clone(bot_id=state.bot_id, owner_id=user_id, token=state.token,
                    username=state.username, assistant_session=state.assistant_session or None, ai_api_key=state.ai_api_key or None, ai_model=state.ai_model or None, profile='tiny', selected_plugins=self.plugins(state), factory_template=state.factory_template, managed_owner=True,
                    name=state.name, welcome_text=state.welcome_text, help_text=state.help_text, about_text=state.about_text, presentation_style=state.presentation_style,
                    log_channel=state.log_channel, storage_channel=state.storage_channel)
                await self.store.aadd(record, owner_limit=limit, total_limit=self.ctx.settings.clone_limit)
                try:
                    username = await self.manager.start(record)
                except (Exception, asyncio.CancelledError) as exc:
                    try:
                        await self.store.aremove(record.bot_id)
                    except Exception as cleanup_error:
                        logger.warning('#Errors Clone startup cleanup unconfirmed (%s)', type(cleanup_error).__name__)
                        if isinstance(exc, asyncio.CancelledError):
                            raise exc from None
                        raise
                    if isinstance(exc, asyncio.CancelledError):
                        self.cancel(user_id, expected=state)
                        raise
                    raise SetupError('The clone did not start. The draft was discarded; check bot credentials and deployment availability.') from None
                self.cancel(user_id, expected=state)
            except asyncio.CancelledError:
                # Saving may have committed before cancellation reached us. Never
                # retry/delete an uncertain save or keep an immortal starting draft.
                self.cancel(user_id, expected=state)
                raise
            except (SetupError, SelectionError, CloneError) as exc:
                self.cancel(user_id, expected=state)
                await reply(query.message, str(exc))
                return
            except Exception:
                self.cancel(user_id, expected=state)
                await reply(query.message, 'Creation could not be confirmed. Check /mybots before retrying; the setup draft was discarded.')
                return
        # Startup has been confirmed and the draft discarded. Telegram delivery
        # is separate from creation and must not hold the global creation lock.
        try:
            await reply(query.message, panel('Clone ready', icon=self.ctx.theme.emoji('sparkles'),
                lines=[f'Bot id: <code>{record.bot_id}</code>', f'Bot: @{html.escape(username or record.username)}',
                       f'Owner: <code>{record.owner_id}</code>', f'{selection_label(record.selected_plugins)} is configured. Manage it with /mybots.',
                       'Group use still requires approval and activation through /plugin and group /plugins.']))
        except Exception as delivery_error:
            # Delivery can be uncertain: no second message or creation rollback.
            logger.warning('#Errors Clone ready notification unconfirmed (%s)', type(delivery_error).__name__)
