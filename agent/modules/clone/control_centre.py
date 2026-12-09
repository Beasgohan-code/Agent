"""Owner-private observations of the existing clone authority, never a second writer.

Views are read-only; confirmed lifecycle actions use durable owner/revision/
generation admission and the existing reconciler. Missing local telemetry is
not proof of fleet-wide offline state. No credentials enter cards.
"""
import base64
import logging
import hashlib
import re
import time
import secrets

from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from pyrogram.enums import ButtonStyle

from ...ui.tables import Table, kv_table, panel, markup
from ...utils import rich

logger = logging.getLogger(__name__)
PAGE_SIZE = 6

# Static interface labels only: never transform names, commands, URLs or tokens.
_COMPACT = str.maketrans(dict(zip('abcdefghijklmnopqrstuvwxyz',
    'ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘqʀꜱᴛᴜᴠᴡxʏᴢ')))


def compact_label(text):
    return text.lower().translate(_COMPACT)


class CloneControlCentre:
    def __init__(self, ctx, manager):
        self.ctx, self.manager, self.store = ctx, manager, manager._store
        self.identity_drafts = {}

    def ui_button(self, title, **kwargs):
        return self.ctx.theme.button(compact_label(title), **kwargs)

    def button(self, clone, title, view, icon='info', *, literal=False):
        factory = self.ctx.theme.button if literal else self.ui_button
        return factory(title, icon=icon, callback_data=f'cc:{clone.bot_id}:{view}')

    @staticmethod
    def date(value):
        return time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(value)) if value else 'Unavailable'

    def navigation(self, clone):
        return [self.button(clone, 'Dashboard', 'home', 'bot'),
                self.ui_button('My Bots', icon='back', callback_data='cc:list:all:0')]

    def confirmation(self, clone, action, revision, generation):
        body = panel(f'Confirm {action}', icon=self.ctx.theme.emoji('warn'),
            lines=[f'Apply {action} to bot {clone.bot_id}?',
                   ('Delete removes the managed record and requests local teardown. Delivered files/messages, revision history and retained worker data are not erased.' if action == 'delete' else
                    'Stop saves durable stop intent; remote controllers must observe it. Start, restart and reconcile can replace the worker and interrupt work.'),
                   f'Configuration revision {revision} · lifecycle generation {generation}.'],
            note='No changes have been made. Confirmation rechecks owner, revision, generation and start eligibility.')
        keyboard = InlineKeyboardMarkup([
            [self.ui_button(f'Confirm {action}', icon='ban' if action in ('stop', 'restart', 'delete') else 'bolt',
                style=ButtonStyle.DANGER if action in ('stop', 'restart', 'delete') else ButtonStyle.PRIMARY,
                callback_data=f'cc:{clone.bot_id}:run:{action}:{revision}:{generation}')],
            [self.button(clone, 'Cancel', 'home', 'back')]])
        return body, keyboard

    def guidance(self, clone, observation, metadata):
        """Deterministic local guidance, never a provider readiness verdict."""
        if clone.disabled:
            return ('Stop intent saved', 'Review configuration, then choose Start when you want this worker eligible again.')
        if metadata and metadata['configuration_status'] == 'failed':
            return ('Configuration needs attention', 'Open Diagnostics, review configuration and retry Reconcile when corrected.')
        if metadata and (metadata['pending_revision'] is not None or
                         metadata['desired_revision'] != metadata['applied_revision']):
            return ('Configuration awaiting application', 'Review the saved changes in Configuration, then confirm Reconcile.')
        if not observation['observed']:
            return ('No local worker observation', 'Check Diagnostics before using Start. A worker may be running in another controller.')
        if observation['connected'] == 'No':
            return ('Local client disconnected', 'Review Diagnostics before a confirmed Restart; restarting may interrupt work.')
        return ('Local worker observed', 'Explore Commands and feature guides. Provider readiness and group activation need separate checks.')

    async def render(self, clone, view, page=0, *, operation=None, command=None, command_scope='all', feature=None):
        if command_scope not in ('all', 'private', 'group'):
            raise ValueError('Invalid command scope')
        observation = self.manager.observe_worker(clone.bot_id)
        plugins = observation['plugins']
        metadata = await self.manager.configuration.read(clone.bot_id) if self.store._db is not None else None
        rows, keys = [], []
        from .catalog import FACTORY_TEMPLATES
        template = FACTORY_TEMPLATES.get(clone.factory_template)
        template_title = template.title if template else 'Custom / legacy configuration'
        if view == 'home':
            headline, next_step = self.guidance(clone, observation, metadata)
            rows = [('Workspace status', headline), ('Recommended next step', next_step)]
            rows += [('Template', template_title), ('Name', clone.name[:80] or 'Not saved'), ('Username', clone.handle[:80]), ('Telegram ID', str(clone.bot_id)),
                    ('Local lifecycle', self.manager.state(clone.bot_id).label),
                    ('Local worker', 'Observed in this controller' if observation['observed'] else 'Not observed in this controller'),
                    ('Desired intent', 'Stopped' if clone.disabled else 'Start eligible; subject to entitlement and validation'),
                    ('Configuration', metadata['configuration_status'] if metadata else 'Unavailable · legacy local record'),
                    ('Last activity', observation['activity'])]
            keys = [[self.button(clone, 'Next steps', 'guide', 'bolt'), self.button(clone, 'Refresh status', 'home', 'stats')],
                    [self.button(clone, 'Commands', 'commands:0', 'search'), self.button(clone, 'Plugins', 'plugins:0', 'gear')],
                    [self.button(clone, 'Configuration', 'configuration', 'gear'), self.button(clone, 'Diagnostics', 'diagnostics', 'stats')],
                    [self.button(clone, 'Refresh', 'home', 'stats'), self.button(clone, 'Recent activity', 'activity:0', 'info')]]
            if metadata and metadata['desired_revision'] > 0:
                actions = []
                for action, label, icon in (('start', 'Start', 'bolt'), ('stop', 'Stop', 'ban'),
                                            ('restart', 'Restart', 'gear'), ('reconcile', 'Reconcile', 'stats')):
                    actions.append(self.ui_button(label, icon=icon,
                        callback_data=f'cc:{clone.bot_id}:ask:{action}:{metadata["desired_revision"]}:{clone.lifecycle_generation}'))
                keys.extend([actions[:2], actions[2:]])
                keys.append([self.ui_button('Delete clone', icon='ban', style=ButtonStyle.DANGER,
                    callback_data=f'cc:{clone.bot_id}:ask:delete:{metadata["desired_revision"]}:{clone.lifecycle_generation}')])
            if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}', clone.username or ''):
                keys.append([InlineKeyboardButton(compact_label('Open bot'), url=f'https://t.me/{clone.username}',
                             icon_custom_emoji_id=self.ctx.theme.emoji_id('link'), style=ButtonStyle.PRIMARY)])
            if template:
                from ...platform.policy import GROUP_CORE
                active = [p for p in plugins or () if p['enabled'] and p['slug'] in
                          (set(clone.selected_plugins) | set(GROUP_CORE))]
                cards = [self.button(clone, p['name'], 'feature:' + p['slug'], 'gear') for p in active]
                keys.extend(cards[index:index+2] for index in range(0, len(cards), 2))
                rows.append(('Setup checklist', '\n'.join(template.setup_checklist)))
            note = 'Local observation is not fleet-wide online status. Registered commands do not prove provider readiness or group activation.'
        elif view == 'guide':
            headline, next_step = self.guidance(clone, observation, metadata)
            rows = [('Now', headline), ('Your next action', next_step),
                    ('1 · Personalize', 'Set the display name, welcome, help, about and emoji theme in Configuration.'),
                    ('2 · Review application', 'Compare desired and applied revisions. Saving is not worker application; Reconcile is separately confirmed.'),
                    ('3 · Check the worker', 'Diagnostics reports local observations only. Missing telemetry is not proof of fleet-wide downtime.'),
                    ('4 · Try a command', 'Open Commands, choose a scope and inspect a command. Send it to the clone, not this controller.'),
                    ('5 · Prepare groups', 'Grant only required admin rights. Optional group features need owner approval and group administrator activation.'),
                    ('6 · Keep control', 'Stop preserves configuration. Restart may interrupt work. Delete does not erase delivered messages or retained data.')]
            if template:
                rows.extend((f'Template check {i}', text) for i, text in enumerate(template.setup_checklist, 1))
            keys = [[self.button(clone, 'Configuration', 'configuration', 'gear'), self.button(clone, 'Diagnostics', 'diagnostics', 'stats')],
                    [self.button(clone, 'Explore commands', 'commands:0', 'search'), self.button(clone, 'Recent activity', 'activity:0', 'info')]]
            note = 'This checklist is guidance, not an automated readiness test. Opening a guide never starts a worker, changes configuration or sends a command.'
        elif view == 'configuration':
            rows = [('Template', template_title), ('Profile', clone.profile), ('Selected features', ', '.join(clone.selected_plugins) or ('Group Management only' if clone.factory_template else 'Legacy profile selection')),
                    ('Group Management', 'Mandatory · always available'),
                    ('Archive channel', str(clone.storage_channel) if clone.storage_channel else 'Not configured'),
                    ('Log channel', str(clone.log_channel) if clone.log_channel else 'Not configured'),
                    ('Desired revision', str(metadata['desired_revision']) if metadata else 'Unavailable'),
                    ('Applied revision', str(metadata['applied_revision']) if metadata else 'Unavailable'),
                    ('Pending revision', str(metadata['pending_revision']) if metadata and metadata['pending_revision'] is not None else 'None observed'),
                    ('Last applied', self.date(metadata['last_applied_at']) if metadata else 'Unavailable')]
            keys = [] if clone.factory_template else [[self.ui_button('Existing profile editor', icon='gear', callback_data=f'clone:{clone.bot_id}:profile')]]
            if metadata and metadata['desired_revision'] > 0:
                resets = [self.ui_button(label, icon='gear', callback_data=f'cc:{clone.bot_id}:reset:{field}:{metadata["desired_revision"]}:{clone.lifecycle_generation}')
                          for field, label in (('log_channel', 'Clear log channel'), ('storage_channel', 'Clear archive channel')) if getattr(clone, field) is not None]
                if resets:
                    keys.append(resets)
            if metadata and metadata['desired_revision'] > 0:
                edits = [self.ui_button(label, icon='gear',
                    callback_data=f'cc:{clone.bot_id}:identity:{"style" if field == "presentation_style" else field}:{metadata["desired_revision"]}:{clone.lifecycle_generation}')
                    for field, label in (('name', 'Display name'), ('welcome_text', 'Welcome'),
                                        ('help_text', 'Help introduction'), ('about_text', 'About'), ('presentation_style', 'Emoji theme'))]
                keys.extend(edits[index:index+2] for index in range(0, len(edits), 2))
            if metadata and metadata['desired_revision'] > 0:
                destinations = [self.ui_button('Set archive channel' if field == 'storage_channel' else 'Set log channel', icon='gear',
                    callback_data=f'cc:{clone.bot_id}:dest:{field}:{metadata["desired_revision"]}:{clone.lifecycle_generation}')
                    for field in self.destination_fields(clone)]
                keys.append(destinations)
            note = 'Channel resets preview before saving a pending revision; existing copies are retained. Apply using dashboard Reconcile when ready. Destination edits verify clone identity and channel administration at preview and save. Credential editing and command toggles are unavailable here.'
        elif view == 'diagnostics':
            registered = sum(len(p['commands']) for p in plugins) if plugins is not None else 'Unavailable'
            enabled = sum(len(p['commands']) for p in plugins if p['enabled']) if plugins is not None else 'Unavailable'
            rows = [('Local lifecycle', self.manager.state(clone.bot_id).label),
                    ('Startup attempts', str(self.manager.state(clone.bot_id).attempts)),
                    ('Last lifecycle failure', 'Recorded · inspect controller #Errors privately' if self.manager.state(clone.bot_id).last_error else 'None recorded locally'),
                    ('Connected client', observation['connected']), ('Health', observation['health']),
                    ('Last activity', observation['activity']),
                    ('Configuration status', metadata['configuration_status'] if metadata else 'Unavailable'),
                    ('Failed revision', str(metadata['last_failed_revision']) if metadata and metadata['last_failed_revision'] else 'None observed'),
                    ('Created', self.date(clone.created_at)),
                    ('Desired / applied revision', f"{metadata['desired_revision']} / {metadata['applied_revision']}" if metadata else 'Unavailable'),
                    ('Lifecycle generation', str(clone.lifecycle_generation)),
                    ('Registered / enabled commands', f'{registered} / {enabled}'),
                    ('Enabled plugins', str(sum(bool(p['enabled']) for p in plugins if p['slug'] != 'navigation')) if plugins is not None else 'Unavailable'),
                    ('Per-worker CPU / RAM', 'Unavailable · workers share this process'),
                    ('Worker logs', 'Unavailable · raw errors hidden'),
                    ('Lifecycle admission history', 'Available via Recent activity; not worker completion')]
            note = 'If configuration is pending or failed, review setup with the existing profile editor and lifecycle controls. Missing local observation is not proof of a remote failure. Raw errors and credentials are deliberately hidden.'
        elif view == 'feature':
            from .control_actions import ControlConflict
            from ...ui.workers import WORKFLOWS
            plugin = next((p for p in plugins or () if p['slug'] == feature and p['enabled']), None)
            if plugin is None:
                raise ControlConflict('This feature is not enabled in the observed local worker. Refresh the dashboard.')
            rows = [('Template', template_title), ('Feature', plugin['name']),
                    ('Local registration', 'Enabled · not a readiness or group-activation check'),
                    ('Declared scope', plugin['scope']),
                    ('Permissions', ', '.join(plugin['permissions']) or 'None declared'),
                    ('Required credential names', ', '.join(plugin['credentials']) or 'None declared'),
                    ('Configuration fields', ', '.join(plugin['fields']) or 'None declared'),
                    ('Registered commands', ' · '.join('/' + c for c in plugin['commands']) or 'None · existing-link delivery only')]
            rows.extend((f'Step {index}', text) for index, text in enumerate(WORKFLOWS.get(feature, ()), 1))
            keys = [[self.button(clone, 'Configuration', 'configuration', 'gear'),
                     self.button(clone, 'Diagnostics', 'diagnostics', 'stats')]]
            from ...platform.policy import GROUP_CORE
            if metadata and feature in clone.selected_plugins and feature not in GROUP_CORE:
                keys.append([self.ui_button('Remove this feature…', icon='ban', style=ButtonStyle.DANGER,
                    callback_data=f'cc:{clone.bot_id}:fr:{feature}:{metadata["desired_revision"]}:{clone.lifecycle_generation}')])
            note = 'Instructions reflect this enabled local module, not verified provider availability. Configuration edits and lifecycle operations remain owner-private and separately confirmed. No command is executed by opening this card.'
        elif view == 'command':
            from .control_actions import ControlConflict
            from ...platform.menu import DESCRIPTIONS
            plugin = next((p for p in plugins or () if p['enabled'] and command in p['commands']), None)
            if plugin is None:
                raise ControlConflict('Command is not available in this clone’s current local registry. Refresh Commands.')
            rows = [('Command', '/' + command), ('Description', DESCRIPTIONS.get(command, 'No usage description declared.')),
                    ('Plugin', plugin['name']), ('Scope', plugin['scope']),
                    ('Permissions', ', '.join(plugin['permissions']) or 'None declared'),
                    ('Dependencies', ', '.join(plugin['dependencies']) or 'None declared'),
                    ('Required credential names', ', '.join(plugin['credentials']) or 'None declared'),
                    ('Required capabilities', ', '.join(plugin['capabilities']) or 'None declared')]
            keys = [[self.button(clone, 'Back to Commands', 'commands:0', 'back')]]
            note = 'Read the command above and send it to this clone in the declared scope for current usage. Registry presence does not prove provider readiness, group approval or execution permission. No individual command toggles are supported.'
        elif view == 'activity':
            from .activity import read_activity
            events, has_next = await read_activity(self.store, clone.bot_id, clone.owner_id, page)
            rows = [(self.date(event['at']), event['action'].title() + ' · admitted (not completion)' +
                     f"\nRevision {event['revision']} · generation {event['generation']}")
                    if event else ('Unavailable receipt', 'Unsupported or malformed entry · raw data hidden') for event in events]
            if not rows:
                rows = [('No lifecycle admissions', 'No retained dashboard lifecycle requests found for this bot ID.')]
            paging = []
            if page:
                paging.append(self.button(clone, 'Previous', f'activity:{page-1}', 'back'))
            if has_next:
                paging.append(self.button(clone, 'Next', f'activity:{page+1}', 'arrow'))
            if paging:
                keys.append(paging)
            keys.append([self.button(clone, 'Refresh activity', 'activity:0', 'stats')])
            note = 'Lifecycle admission history only, not completion or worker logs. History is retained across deletion/recreation of this bot ID. Internal recovery and configuration writes are not included. Newest receipt first; no actor IDs, request IDs, credentials or raw errors displayed.'
        elif view in ('commands', 'plugins'):
            if plugins is None:
                rows = [('Registry', 'Unavailable · no inspectable local worker')]
                note = 'No command list is inferred from a saved profile. Start through the existing controls, then refresh after successful reconciliation.'
            else:
                items = [p for p in plugins] if view == 'plugins' else [(p, command) for p in plugins if p['enabled'] for command in p['commands']]
                if view == 'commands' and command_scope != 'all':
                    items = [(p, cmd) for p, cmd in items if p['scope'] in (command_scope, 'all')]
                pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
                if not 0 <= page < pages:
                    raise ValueError('Stale page')
                if view == 'plugins':
                    rows = [(p['name'], ('Enabled' if p['enabled'] else 'Disabled') + f" · {len(p['commands'])} registered commands\n" +
                             'Scope: ' + p['scope'] + '\nPermissions: ' + (', '.join(p['permissions']) or 'None declared') +
                             '\nDependencies: ' + (', '.join(p['dependencies']) or 'None declared') +
                             '\nConfiguration fields: ' + (', '.join(p['fields']) or 'None declared') +
                             '\nRequired credential names: ' + (', '.join(p['credentials']) or 'None declared') +
                             '\nRequired capabilities: ' + (', '.join(p['capabilities']) or 'None declared')) for p in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
                else:
                    from ...platform.menu import DESCRIPTIONS
                    rows = [(markup(f'<code>/{command}</code>'), DESCRIPTIONS.get(command, 'Send this command for current usage.') + '\nPlugin: ' + p['name'] + '\nScope: ' + p['scope'] + '\nPermissions: ' + (', '.join(p['permissions']) or 'None declared')) for p, command in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
                if view == 'commands':
                    command_buttons = [self.button(clone, '/' + cmd, 'command:' + cmd, 'info', literal=True)
                                       for _, cmd in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
                    keys.extend(command_buttons[i:i+2] for i in range(0, len(command_buttons), 2))
                    if not items:
                        rows.append(('No commands in this scope', 'Choose another scope. No commands are inferred for an unobserved worker.'))
                    keys.extend([[self.button(clone, label, f'cmds:{value}:0', 'search') for value, label in pair]
                        for pair in ((('all', 'All scopes'), ('private', 'Private')), (('group', 'Groups'),))])
                paging = []
                if page:
                    paging.append(self.button(clone, 'Previous', f'cmds:{command_scope}:{page-1}' if view == 'commands' else f'{view}:{page-1}', 'back'))
                if page + 1 < pages:
                    paging.append(self.button(clone, 'Next', f'cmds:{command_scope}:{page+1}' if view == 'commands' else f'{view}:{page+1}', 'arrow'))
                if paging:
                    keys.append(paging)
                rows.append(('Page', f'{page+1} / {pages} · {len(items)} entries'))
                if view == 'commands':
                    rows.append(('Declared scope filter', command_scope.title()))
                note = 'Snapshot of this clone’s actual local registry. Disabled plugin commands are excluded from Commands. Individual command toggles are not supported here; plugin runtime and group approval are separate.'
        else:
            raise ValueError('Stale view')
        keys.append(self.navigation(clone))
        return panel((template_title + ' · ' + view.title()) if template else ('Clone dashboard · ' + view.title()), icon=self.ctx.theme.emoji('bot'),
                     subtitle=f'ᴏᴡɴᴇʀ ᴡᴏʀᴋꜱᴘᴀᴄᴇ · Bot {clone.bot_id}', table=kv_table(rows) if view not in ('commands', 'plugins') else Table(headers=('Item', 'Details'), rows=tuple(rows)),
                     lines=[operation] if operation else [], note=note, footer='Owner-private · existing in-process workers · no OS sandbox'), InlineKeyboardMarkup(keys)

    @staticmethod
    def search_text(value):
        value = value.strip()
        if len(value.encode('utf-8')) > 24 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError('Search must be at most 24 UTF-8 bytes without control characters.')
        return value

    async def render_directory(self, uid, mode, page, search=''):
        """Canonical owner-only read; callers enforce private Telegram origin."""
        from .catalog import FACTORY_TEMPLATES
        await self.store.aall()
        search = self.search_text(search)
        suffix = ':' + base64.urlsafe_b64encode(search.encode()).decode().rstrip('=') if search else ''
        owned = sorted((c for c in self.store.all() if c.owner_id == uid), key=lambda c: c.bot_id)
        matches = [c for c in owned if mode == 'all' or (c.disabled if mode == 'stopped' else not c.disabled)]
        if search:
            term = search.casefold().removeprefix('@')
            matches = [c for c in matches if term in c.name.casefold() or term in c.username.casefold() or term in str(c.bot_id)]
        pages = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
        if page >= pages:
            raise ValueError('That page changed. Open My Bots again.')
        rows, keys = [], []
        for clone in matches[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
            rows.append((clone.name[:48] or clone.handle[:48],
                f'Bot {clone.bot_id} · ' + ('Saved stop intent' if clone.disabled else 'Saved start eligibility') +
                '\nTemplate: ' + ((FACTORY_TEMPLATES.get(clone.factory_template).title) if clone.factory_template in FACTORY_TEMPLATES else 'Custom / legacy') +
                '\nLocal worker: ' + ('observed' if self.manager.is_running(clone.bot_id) else 'not observed')))
            keys.append([self.button(clone, (clone.name or clone.handle)[:40], 'home', 'bot', literal=True)])
        for pair in ((('all', 'All'), ('eligible', 'Start eligible')), (('stopped', 'Stop intent'), (mode, 'Refresh'))):
            keys.append([self.ui_button(label, icon='stats' if label == 'Refresh' else 'search',
                callback_data=f'cc:list:{value}:0{suffix}') for value, label in pair])
        paging = []
        if page:
            paging.append(self.ui_button('Previous', icon='back', callback_data=f'cc:list:{mode}:{page-1}{suffix}'))
        if page + 1 < pages:
            paging.append(self.ui_button('Next', icon='arrow', callback_data=f'cc:list:{mode}:{page+1}{suffix}'))
        if paging:
            keys.append(paging)
        if search:
            keys.append([self.ui_button('Clear search', icon='search', callback_data='cc:list:all:0')])
        keys.append([self.ui_button('Controller panel', icon='back', callback_data='clone:refresh')])
        body = panel('My Bots', icon=self.ctx.theme.emoji('bot'),
            subtitle=f'{len(matches)} matching · {len(owned)} owned · Page {page+1} / {pages}',
            table=kv_table(rows) if rows else None,
            lines=([f'Search: {search}'] if search else []) + ([] if rows else ['No clones match this filter. Choose All or use /clone to begin setup.']),
            note='Filters show saved intent, not fleet-wide online status. Start eligibility is still subject to Premium and validation. Local worker observation only describes this controller.',
            footer='Owner-private · search with /mybots <name, @username or bot ID> (24 UTF-8 bytes)')
        return body, InlineKeyboardMarkup(keys)

    async def directory(self, query, uid, mode, page, search=''):
        try:
            body, keys = await self.render_directory(uid, mode, page, search)
            try:
                await rich.edit(query, body, reply_markup=keys)
            except MessageNotModified:
                pass
            await query.answer()
        except Exception as exc:
            logger.warning('#Errors Clone directory unavailable (%s)', type(exc).__name__)
            notice = str(exc) if isinstance(exc, ValueError) else 'Saved bots could not be read safely. Retry My Bots after checking controller availability.'
            await query.answer(notice, show_alert=True)

    async def reset_channel(self, query, uid, match):
        """Narrow, non-secret editor; never reconfigure workers inside a save."""
        from .configuration import ConfigurationWriteError
        from .revisions import RevisionConflict
        try:
            bot_id, stage, field, revision, generation = int(match[1]), match[2], match[3], int(match[4]), int(match[5])
            await self.store.aall()
            clone = self.store.get(bot_id)
            if (self.store._db is None or clone is None or clone.owner_id != uid or revision <= 0 or
                    (clone.configuration_revision, clone.lifecycle_generation) != (revision, generation)):
                raise ConfigurationWriteError('Configuration access refused or stale. Refresh My Bots.')
            if stage == 'reset':
                if getattr(clone, field) is None:
                    raise ConfigurationWriteError('This channel is already unset. Refresh configuration.')
                label = 'Archive channel' if field == 'storage_channel' else 'Log channel'
                body = panel('Preview channel reset', icon=self.ctx.theme.emoji('warn'),
                    table=kv_table([('Field', label), ('Current', str(getattr(clone, field))),
                                    ('Proposed', 'Not configured'), ('Expected revision', str(revision))]),
                    note='No change saved. Clearing the archive channel removes the saved durable-copy destination; clearing the log channel removes the saved log destination. Existing copies are not deleted. Save creates pending configuration; workers must reconcile separately.')
                keys = InlineKeyboardMarkup([
                    [self.ui_button('Save reset', icon='gear', style=ButtonStyle.DANGER,
                        callback_data=f'cc:{bot_id}:save:{field}:{revision}:{generation}')],
                    [self.button(clone, 'Cancel', 'configuration', 'back')]])
            else:
                await query.answer('Validating configuration…')
                request_id = hashlib.sha256(f'{uid}:{query.data}'.encode()).hexdigest()
                result = await self.manager.configuration.write(bot_id, actor_id=uid, expected_revision=revision,
                    request_id=request_id, changes={field: None}, owner_only=True, expected_generation=generation)
                await self.store.aall()
                current = self.store.get(bot_id)
                if current is None or current.owner_id != uid:
                    raise ConfigurationWriteError('Configuration saved but clone changed. Refresh My Bots.')
                body, keys = await self.render(current, 'configuration',
                    operation=f'Saved desired revision {result["desired_revision"]}. Worker application is pending; review and use Reconcile from the dashboard when ready.')
            try:
                await rich.edit(query, body, reply_markup=keys)
            except MessageNotModified:
                pass
            if stage == 'reset':
                await query.answer()
        except Exception as exc:
            logger.warning('#Errors Clone configuration reset unconfirmed (%s)', type(exc).__name__)
            notice = str(exc) if isinstance(exc, (ConfigurationWriteError, RevisionConflict)) else 'Result unconfirmed. Refresh configuration before retrying.'
            await query.answer(notice, show_alert=True)

    async def remove_feature(self, query, uid, match):
        from .configuration import ConfigurationWriteError
        from .catalog import ALLOWED_PLUGINS, plan_selection
        from ...platform.policy import GROUP_CORE
        try:
            bot_id, stage, slug, revision, generation = int(match[1]), match[2], match[3], int(match[4]), int(match[5])
            await self.store.aall()
            clone = self.store.get(bot_id)
            if (self.store._db is None or clone is None or clone.owner_id != uid or revision <= 0
                    or (clone.configuration_revision, clone.lifecycle_generation) != (revision, generation)
                    or slug not in ALLOWED_PLUGINS or slug in GROUP_CORE or slug not in clone.selected_plugins):
                raise ConfigurationWriteError('Feature control is unavailable or stale.')
            plugin = next((p for p in self.manager.observe_worker(bot_id)['plugins'] or ()
                           if p['slug'] == slug and p['enabled']), None)
            if plugin is None:
                raise ConfigurationWriteError('Feature is not enabled in the observed worker.')
            remaining = plan_selection(tuple(p for p in clone.selected_plugins if p != slug))
            if stage in ('feature_remove', 'fr'):
                body = panel('Remove feature from desired configuration?',
                    table=kv_table([('Feature', plugin['name']), ('Remaining optional modules', ', '.join(remaining) or 'None'),
                                    ('Expected revision', str(revision))]),
                    note='No change saved. Save creates a pending revision; use Reconcile separately to apply it. Existing files and links are not deleted. Removing AI or Music clears its unused credential from desired configuration; retained encrypted revision history is not erased.')
                keys = InlineKeyboardMarkup([[self.ui_button('Confirm removal', icon='ban', style=ButtonStyle.DANGER,
                    callback_data=f'cc:{bot_id}:fs:{slug}:{revision}:{generation}')],
                    [self.button(clone, 'Cancel', 'home', 'back')]])
            else:
                changes = dict(selected_plugins=remaining, profile='tiny')
                if slug == 'ai_agent':
                    changes.update(ai_api_key=None, ai_model=None)
                if slug == 'music':
                    changes.update(assistant_session=None)
                result = await self.manager.configuration.write(bot_id, actor_id=uid, expected_revision=revision,
                    expected_generation=generation, request_id=hashlib.sha256(f'{uid}:{match[0]}'.encode()).hexdigest(),
                    changes=changes, owner_only=True)
                await self.store.aall()
                current = self.store.get(bot_id)
                if current is None or current.owner_id != uid:
                    raise ConfigurationWriteError('Clone changed. Refresh My Bots.')
                body, keys = await self.render(current, 'home',
                    operation=f'Saved desired revision {result["desired_revision"]}. Removal is pending until Reconcile; the observed worker may still run the old revision.')
            await rich.edit(query, body, reply_markup=keys)
            await query.answer()
        except Exception:
            logger.warning('#Errors Clone feature removal unconfirmed')
            await query.answer('Feature control unavailable or stale. Refresh the dashboard before retrying.', show_alert=True)

    def destination_fields(self, clone):
        from .profiles import plugins_for
        selected = clone.selected_plugins if clone.selected_plugins or clone.factory_template else plugins_for(clone.profile, self.manager._settings)
        return ('log_channel', 'storage_channel') if 'filestore' in selected else ('log_channel',)

    async def validate_destination(self, clone, field, text):
        """Verify only this clone's Telegram identity and destination authority.

        Reused at preview and save; never uses the controller's bot credential.
        The existing setup API owns transport bounds and safe error messages.
        """
        from .setup import SetupError
        if field not in self.destination_fields(clone) or not isinstance(text, str) or not re.fullmatch(r'-[1-9][0-9]{0,18}', text):
            raise SetupError('Send a valid negative channel ID for an available destination.')
        channel = int(text)
        if not -(2**63) < channel < 0:
            raise SetupError('Channel ID is outside the supported range.')
        api = self.ctx.clone_setup.api
        me = await api(clone.token, 'getMe')
        if me.get('id') != clone.bot_id or me.get('is_bot') is not True:
            raise SetupError('The clone bot identity was not confirmed.')
        chat = await api(clone.token, 'getChat', chat_id=channel)
        if chat.get('id') != channel or chat.get('type') != 'channel':
            raise SetupError('That destination was not confirmed as the requested channel.')
        for uid in (clone.owner_id, clone.bot_id):
            member = await api(clone.token, 'getChatMember', chat_id=channel, user_id=uid)
            if member.get('status') not in ('administrator', 'creator'):
                raise SetupError('Both the clone and its saved owner must administer the channel.')
            if uid == clone.bot_id and member.get('status') != 'creator' and member.get('can_post_messages') is not True:
                raise SetupError('The clone must have permission to post in the channel.')
        return channel

    def current_draft(self, uid, draft):
        return self.identity_drafts.get(uid) is draft and draft['expires'] > time.monotonic()

    async def receive_identity(self, client, message):
        """Collect non-secret configuration input; saving requires a fenced callback."""
        user = getattr(message, 'from_user', None)
        uid = getattr(user, 'id', None)
        if type(uid) is not int or uid <= 0 or getattr(user, 'is_bot', False) or getattr(message, 'sender_chat', None) is not None:
            return False
        draft = self.identity_drafts.get(uid)
        if not draft or getattr(getattr(message, 'chat', None), 'id', None) != uid:
            return False
        if draft['expires'] <= time.monotonic():
            self.identity_drafts.pop(uid, None)
            await rich.reply(message, 'Identity edit expired; reopen Configuration. Nothing was saved.')
            return True
        text = (getattr(message, 'text', None) or '').strip()
        if text == '/cancel':
            self.identity_drafts.pop(uid, None)
            await rich.reply(message, 'Identity edit cancelled. Nothing was saved.')
            return True
        if text.startswith('/'):
            return False
        # A new input invalidates prior confirmations before any storage/network yield.
        draft['input_version'] = draft.get('input_version', 0) + 1
        input_version = draft['input_version']
        draft['value'] = None
        draft['nonce'] = secrets.token_hex(8)
        limit = 80 if draft['field'] == 'name' else 1000
        if not text or len(text) > limit or any(ord(c) < 32 and c not in '\n\t' for c in text):
            await rich.reply(message, f'Send plain text of at most {limit} characters, default, or /cancel.')
            return True
        try:
            await self.store.aall()
            clone = self.store.get(draft['bot_id'])
            if (clone is None or clone.owner_id != uid or
                    (clone.configuration_revision, clone.lifecycle_generation) != (draft['revision'], draft['generation'])):
                raise ValueError('stale')
        except Exception:
            if self.identity_drafts.get(uid) is not draft:
                return True
            self.identity_drafts.pop(uid, None)
            await rich.reply(message, 'Clone ownership or configuration changed, or storage is unavailable. Reopen Configuration. Nothing was saved.')
            return True
        if not self.current_draft(uid, draft) or draft['input_version'] != input_version:
            return True
        is_destination = draft['field'] in ('log_channel', 'storage_channel')
        if is_destination:
            try:
                value = await self.validate_destination(clone, draft['field'], text)
            except Exception:
                await rich.reply(message, 'Channel verification failed. Check the ID and both administrators’ rights, then retry or cancel. Nothing saved.')
                return True
        else:
            from .catalog import validate_identity_text
            try:
                validate_identity_text(draft['field'], text)
                if any(secret and secret in text for secret in (clone.token, clone.ai_api_key, clone.assistant_session)):
                    raise ValueError
            except ValueError:
                try:
                    await message.delete()
                except Exception:
                    pass
                await rich.reply(message, 'Use plain presentation text, never credentials. Nothing was saved.')
                return True
            value = ('native' if draft['field'] == 'presentation_style' else '') if text.lower() == 'default' else text
        if not self.current_draft(uid, draft) or draft['input_version'] != input_version:
            return True
        # Each preview invalidates all earlier Save buttons, including pending inputs.
        draft['value'] = value
        draft['nonce'] = secrets.token_hex(8)
        body = panel('Preview destination change' if is_destination else 'Preview identity change', table=kv_table([
            ('Field', draft['field'].replace('_', ' ')), ('Proposed value', str(draft['value']) if is_destination else draft['value'] or 'Template default'),
            ('Expected revision', str(draft['revision']))]),
            note='Not saved yet. Save creates a pending revision; use Reconcile separately to apply it. This does not change the Telegram profile.')
        keys = InlineKeyboardMarkup([[self.ui_button('Save change', icon='gear',
            callback_data=f'cc:{clone.bot_id}:identity_save:{draft["nonce"]}')],
            [self.ui_button('Cancel edit', icon='back', callback_data=f'cc:{clone.bot_id}:identity_cancel:{draft.get("cancel_nonce", draft["nonce"])}')]])
        await rich.reply(message, body, reply_markup=keys)
        return True

    async def edit_identity(self, query, uid, opening, saving):
        """Owner-only, expiring copy editor; the existing writer owns persistence."""
        from .configuration import ConfigurationWriteError
        try:
            await self.store.aall()
            match = opening or saving
            clone = self.store.get(int(match[1]))
            if self.store._db is None or clone is None or clone.owner_id != uid:
                raise ConfigurationWriteError('Identity editing is unavailable to you. Refresh My Bots.')
            if opening:
                field, revision, generation = ('presentation_style' if opening[2] == 'style' else opening[2]), int(opening[3]), int(opening[4])
                if revision <= 0 or (clone.configuration_revision, clone.lifecycle_generation) != (revision, generation):
                    raise ConfigurationWriteError('This editor is stale. Refresh Configuration.')
                if getattr(self.ctx, 'clone_setup', None) and self.ctx.clone_setup.active(uid):
                    raise ConfigurationWriteError('Finish or cancel your active clone setup first.')
                is_destination = field in ('log_channel', 'storage_channel')
                if is_destination and field not in self.destination_fields(clone):
                    raise ConfigurationWriteError('That destination is not used by this clone.')
                now = time.monotonic()
                self.identity_drafts = {user: item for user, item in self.identity_drafts.items() if item['expires'] > now}
                if len(self.identity_drafts) >= 100 and uid not in self.identity_drafts:
                    raise ConfigurationWriteError('Identity editing is busy. Try later.')
                self.identity_drafts[uid] = dict(bot_id=clone.bot_id, field=field, revision=revision,
                    generation=generation, expires=now+600, nonce=secrets.token_hex(8), cancel_nonce=secrets.token_hex(8), value=None)
                await rich.edit(query, panel('Edit channel destination' if is_destination else 'Edit clone identity', lines=[
                    *(['Send the negative channel ID. You and this clone must administer it; the clone must be able to post.',
                       'Channel access is checked now and again on Save. Use existing Clear controls to unset a destination.'] if is_destination else []),
                    ('Send native or unicode for the emoji theme.' if field == 'presentation_style' else 'Send plain text for ' + field.replace('_', ' ') + '.'),
                    'Limit: ' + ('80' if field == 'name' else '1000') + ' characters. HTML is displayed as text.',
                    ('Send /cancel to discard this edit. Expires in ten minutes.' if is_destination else
                     'Send default to restore template copy, or /cancel. Expires in ten minutes.')],
                    note='Your next text becomes a preview only. Credentials are never needed here.'),
                    reply_markup=InlineKeyboardMarkup([[self.ui_button('Cancel edit', icon='back',
                        callback_data=f'cc:{clone.bot_id}:identity_cancel:{self.identity_drafts[uid]["cancel_nonce"]}')], self.navigation(clone)]))
            else:
                draft = self.identity_drafts.get(uid)
                accepted_nonces = ((draft['nonce'], draft.get('cancel_nonce', draft['nonce']))
                                   if draft and saving[2] == 'identity_cancel' else (draft['nonce'],) if draft else ())
                if (not draft or draft['bot_id'] != clone.bot_id or draft['expires'] <= time.monotonic()
                        or not any(secrets.compare_digest(nonce, saving[3]) for nonce in accepted_nonces)):
                    raise ConfigurationWriteError('This identity draft expired or was replaced. Reopen Configuration.')
                if saving[2] == 'identity_cancel':
                    self.identity_drafts.pop(uid, None)
                    body, keys = await self.render(clone, 'configuration', operation='Identity edit cancelled. Nothing saved.')
                else:
                    if getattr(self.ctx, 'clone_setup', None) and self.ctx.clone_setup.active(uid):
                        self.identity_drafts.pop(uid, None)
                        raise ConfigurationWriteError('Finish or cancel active clone setup first.')
                    if draft['value'] is None:
                        raise ConfigurationWriteError('Send text and review the preview before saving.')
                    value, nonce = draft['value'], draft['nonce']
                    if draft['field'] in ('log_channel', 'storage_channel'):
                        await self.validate_destination(clone, draft['field'], str(value))
                    if not self.current_draft(uid, draft) or draft['nonce'] != nonce or draft['value'] != value:
                        raise ConfigurationWriteError('The preview changed. Review the latest preview before saving.')
                    result = await self.manager.configuration.write(clone.bot_id, actor_id=uid,
                        expected_revision=draft['revision'], expected_generation=draft['generation'],
                        request_id='identity_' + draft['nonce'], changes={draft['field']: value}, owner_only=True)
                    if self.identity_drafts.get(uid) is draft:
                        self.identity_drafts.pop(uid, None)
                    await self.store.aall()
                    current = self.store.get(clone.bot_id)
                    if current is None or current.owner_id != uid:
                        raise ConfigurationWriteError('Clone changed. Refresh My Bots before retrying.')
                    body, keys = await self.render(current, 'configuration',
                        operation=f'Saved desired revision {result["desired_revision"]}. Application is pending; use Reconcile when ready.')
                await rich.edit(query, body, reply_markup=keys)
            await query.answer()
        except Exception:
            logger.warning('#Errors Clone identity edit unconfirmed')
            await query.answer('Identity edit unavailable or stale. Refresh Configuration before retrying. No worker application is implied.', show_alert=True)

    async def press(self, client, query, rest):
        user = getattr(query, 'from_user', None)
        uid = getattr(user, 'id', None)
        origin = getattr(query, 'message', None)
        if (type(uid) is not int or uid <= 0 or getattr(user, 'is_bot', False)
                or getattr(origin, 'sender_chat', None) is not None
                or getattr(getattr(origin, 'chat', None), 'id', None) != uid):
            await query.answer('Open /mybots privately as yourself.', show_alert=True)
            return
        removal = re.fullmatch(r'([0-9]{6,12}):(feature_remove|feature_save|fr|fs):([a-z_]{1,24}):([0-9]{1,12}):([0-9]{1,12})', rest)
        if removal:
            self.identity_drafts.pop(uid, None)
            await self.remove_feature(query, uid, removal)
            return
        destination_open = re.fullmatch(r'([0-9]{6,12}):dest:(log_channel|storage_channel):([0-9]{1,12}):([0-9]{1,12})', rest)
        if destination_open:
            await self.edit_identity(query, uid, destination_open, None)
            return
        identity_open = re.fullmatch(r'([0-9]{6,12}):identity:(name|welcome_text|help_text|about_text|presentation_style|style):([0-9]{1,12}):([0-9]{1,12})', rest)
        identity_save = re.fullmatch(r'([0-9]{6,12}):(identity_save|identity_cancel):([a-f0-9]{16})', rest)
        if identity_open or identity_save:
            await self.edit_identity(query, uid, identity_open, identity_save)
            return
        # Leaving the editor must not capture the owner's next unrelated private message.
        self.identity_drafts.pop(uid, None)
        directory_match = re.fullmatch(r'list:(all|eligible|stopped):([0-9]{1,4})(?::([A-Za-z0-9_-]{1,32}))?', rest)
        if directory_match:
            try:
                encoded = directory_match[3]
                search = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_', validate=True).decode('utf-8') if encoded else ''
                search = self.search_text(search)
                if encoded and base64.urlsafe_b64encode(search.encode()).decode().rstrip('=') != encoded:
                    raise ValueError('Noncanonical search')
            except (ValueError, UnicodeError):
                await query.answer('That search control is stale. Use /mybots to search again.', show_alert=True)
                return
            await self.directory(query, uid, directory_match[1], int(directory_match[2]), search)
            return
        reset_match = re.fullmatch(r'([0-9]{6,12}):(reset|save):(log_channel|storage_channel):([0-9]{1,12}):([0-9]{1,12})', rest)
        if reset_match:
            await self.reset_channel(query, uid, reset_match)
            return
        feature_match = re.fullmatch(r'([0-9]{6,12}):feature:([a-z_]{1,24})', rest)
        scope_match = re.fullmatch(r'([0-9]{6,12}):cmds:(all|private|group):([0-9]{1,4})', rest)
        command_match = re.fullmatch(r'([0-9]{6,12}):command:([a-z0-9_]{1,32})', rest)
        action_match = re.fullmatch(r'([0-9]{6,12}):(ask|run):(start|stop|restart|reconcile|delete):([0-9]{1,12}):([0-9]{1,12})', rest)
        match = re.fullmatch(r'([0-9]{6,12}):(home|guide|configuration|diagnostics|commands|plugins|activity)(?::([0-9]{1,4}))?', rest)
        if not feature_match and not scope_match and not command_match and not action_match and (not match or ((match[2] in ('commands', 'plugins', 'activity')) != (match[3] is not None))):
            await query.answer('That dashboard control is stale.', show_alert=True)
            return
        try:
            await self.store.aall()  # Canonical reload before ownership check, including after deletion/transfer.
            clone = self.store.get(int(feature_match[1] if feature_match else scope_match[1] if scope_match else command_match[1] if command_match else action_match[1] if action_match else match[1]))
            if clone is None or clone.owner_id != uid:
                await query.answer('This clone is unavailable to you. Refresh My Bots.', show_alert=True)
                return
            result = None
            if action_match:
                from .control_actions import ControlConflict
                stage, action, revision, generation = action_match[2], action_match[3], int(action_match[4]), int(action_match[5])
                if self.store._db is None or revision <= 0 or (clone.configuration_revision, clone.lifecycle_generation) != (revision, generation):
                    raise ControlConflict('Lifecycle control is unavailable or stale. Refresh the dashboard.')
                if stage == 'ask':
                    body, keyboard = self.confirmation(clone, action, revision, generation)
                else:
                    await query.answer('Validating lifecycle request…')
                    request_id = hashlib.sha256(f'{uid}:{rest}'.encode()).hexdigest()
                    result = await self.manager.control(clone.bot_id, action, actor_id=uid,
                        expected_revision=revision, expected_generation=generation, request_id=request_id)
                    await self.store.aall()
                    current = self.store.get(clone.bot_id)
                    if action == 'delete':
                        body = panel('Clone removed', icon=self.ctx.theme.emoji('info'), lines=[result],
                            note='This removes the managed record, not messages/files already delivered or all retained worker data.')
                        keyboard = InlineKeyboardMarkup([[self.ui_button('My Bots', icon='back', callback_data='cc:list:all:0')]])
                    elif current is None or current.owner_id != uid:
                        raise ControlConflict('Clone changed during the operation. Refresh My Bots.')
                    else:
                        body, keyboard = await self.render(current, 'home', operation=result)
            elif feature_match:
                body, keyboard = await self.render(clone, 'feature', feature=feature_match[2])
            elif scope_match:
                body, keyboard = await self.render(clone, 'commands', int(scope_match[3]), command_scope=scope_match[2])
            elif command_match:
                body, keyboard = await self.render(clone, 'command', command=command_match[2])
            else:
                body, keyboard = await self.render(clone, match[2], int(match[3] or 0))
            try:
                await rich.edit(query, body, reply_markup=keyboard)
            except MessageNotModified:
                pass
            if result is None:
                await query.answer()
        except Exception as exc:
            logger.warning('#Errors Clone dashboard unavailable (%s)', type(exc).__name__)
            from .control_actions import ControlConflict
            from .manager import CloneError
            notice = str(exc) if isinstance(exc, (ControlConflict, CloneError)) else 'Result could not be confirmed. Refresh My Bots before retrying.'
            await query.answer(notice, show_alert=True)
