"""Focused worker front doors. Presentation only, never an authorization source."""
import base64
import re
import difflib

from pyrogram.types import InlineKeyboardMarkup as Keyboard
from pyrogram.enums import ButtonStyle

from ..platform.policy import GROUP_CORE
from .keyboards import CB_HOME, CB_HELP
from .tables import Table, markup, panel

# Reviewed native icons only: no arbitrary document IDs or upstream execution.
PROFILES = {
    'filestore': ('FileStore', 'lock', 'Your files, one link away. Open a file link from this bot to receive its contents here. Complete any access verification shown before delivery.'),
    'encoder': ('Encoder', 'gear', 'A compact studio for your videos. Reply to a video or document to encode, compress, inspect or extract audio. You can cancel your own jobs.'),
    'moderation': ('Group Management', 'shield', 'Keep your community organised and protected. Add this bot as an administrator, then choose your group’s rules with /settings. Only grant the rights you need.'),
    'postmaker': ('Post maker', 'sparkles', 'Turn a message into a prepared post. Use the publishing tools below; destination and administrator permissions are checked before posting.'),
    'linkshare': ('Linkshare', 'link', 'Share managed channels through normal or request-access bot links. Choose manual or automatic approval per channel, and revoke bot links when access should end.'),
    'leech': ('Leech', 'link', 'Bring a public download into Telegram. Send a supported public file link, then personalise uploads with your own caption and thumbnail. Private-network addresses are blocked.'),
    'music': ('Music', 'music', 'Music controls for your group call. A configured assistant and active group plugin are required. Remote URL, YouTube and search playback remain disabled; supported downloaded local media only.'),
    'ai_agent': ('AI Agent', 'bot', 'A place for your questions. Use /ask to talk to the configured AI provider. Private auto-chat is opt-in; group replies require a mention or reply to this bot. Never send secrets.'),
    'renamer': ('Renamer', 'gear', 'Give your files a fresh name. Reply to supported media to apply this chat’s filename template, and manage your caption or thumbnail preferences.'),
    'utilities': ('Utilities', 'info', 'Useful details, without the clutter. Find the identity, time and information commands available in this bot below.'),
}

# Short task descriptions for landing screens; command syntax belongs in Help.
TASKS = {
    'filestore': 'Open previously issued archive links; creation is retired.',
    'encoder': 'Compress, inspect or convert your video.',
    'moderation': 'Manage group safety, rules and member tools.',
    'postmaker': 'Prepare posts and review publishing options.',
    'linkshare': 'Manage channel links and join-request approval.',
    'leech': 'Download supported public files into Telegram.',
    'music': 'Manage playback and the group-call queue.',
    'ai_agent': 'Ask questions or manage private auto-chat.',
    'renamer': 'Rename files and manage captions or thumbnails.',
    'utilities': 'Find account, chat and time information.',
}

# Prefer useful first actions over manifest ordering (which may start with aliases).
QUICK_START = {
    'filestore': (),
    'encoder': ('encode', 'compress', 'mediainfo'),
    'moderation': ('settings', 'setwelcome', 'warn'),
    'postmaker': ('post',),
    'linkshare': ('genlink', 'batch', 'links', 'revoke'),
    'leech': ('leech', 'mirror', 'set_caption'),
    'music': ('play', 'queue', 'stop'),
    'ai_agent': ('ask', 'autochat'),
    'renamer': ('rename', 'autorename', 'testrename'),
    'utilities': ('id', 'info', 'time'),
}
# Read-only onboarding: copying a command never executes a privileged action.
WORKFLOWS = {
    'filestore': ('Open an existing archive link issued by this bot in private chat.', 'Delivery checks the retained link, channel rights and expiry before copying.', 'New archive creation, direct uploads and get/batch/custom_batch creation commands are permanently retired.'),
    'encoder': ('Send a supported video or document.', 'Reply to that media with an encoding command; open /help encode for options.', 'Watch the job result. Use /cancel to stop your own active job.'),
    'moderation': ('Add this bot to your group with only the administrator rights you need.', 'Open /settings in the group to choose rules, greetings and protection.', 'Review your settings before using moderation actions on members.'),
    'postmaker': ('Prepare the text or media you want to publish.', 'Open /help post for the supported composition format.', 'Check the content and destination before publishing. Permissions still apply.'),
    'linkshare': ('Open /settings privately as this bot’s Owner to add channels you and the bot administer.', 'Use /genlink with a managed channel ID for normal and request bot links.', 'Choose manual or auto approval per channel in /settings. Existing file links still redeem; /links and /revoke manage legacy grants.'),
    'leech': ('Choose a supported public file URL; do not include secrets.', 'Send /leech followed by the URL, or reply to one URL with /leech.', 'Receive the file here. Use /cancel to stop your own active transfer.'),
    'music': ('Ask the Owner to configure this bot’s own assistant.', 'An admin must activate the approved Music plugin for the group.', 'Use only supported downloaded local media. Remote URL, YouTube and search playback remain disabled.'),
    'ai_agent': ('Write a question without credentials or private secrets.', 'Send /ask followed by your question. Only that message goes to the configured provider.', 'Verify important answers. Auto-chat is opt-in; the assistant cannot perform Telegram actions.'),
    'renamer': ('Send supported media to this bot.', 'Review this chat’s filename template, then reply with /rename; open /help rename for details.', 'Check the resulting filename. Manage caption and thumbnail preferences with the installed tools.'),
    'utilities': ('Choose the detail you need from the commands below.', 'Copy a command and send it in this chat.', 'Use /help command to check usage. Private and administrator-only actions stay restricted.'),
}
# Reviewed against the existing handlers, not executable command templates.
# Placeholders are explanatory text and never supplied to Telegram methods here.
COMMAND_GUIDES = {
    'encode': ('/encode balanced', 'Reply to a supported video or document. Choose fast, balanced or quality; the original is not modified.'),
    'compress': ('/compress', 'Reply to a supported video. This requests the fast compression workflow; output size is not guaranteed.'),
    'post': ('/post Title | body', 'Use a group where you have moderator permission. Prepare the text, or reply to a message; review any destination before publishing.'),
    'leech': ('/leech <public_http_url>', 'Replace the placeholder with a supported public file URL. Never include credentials or private-network addresses.'),
    'mirror': ('/mirror <public_http_url>', 'Replace the placeholder with a supported public file URL. Normal transfer limits and access checks apply.'),
    'ask': ('/ask <question>', 'Replace the placeholder with your question. Only the triggering text goes to the configured external AI provider; never send secrets.'),
    'rename': ('/rename', 'Reply to a supported file. The current chat filename template is used; review template settings before sending.'),
    'play': ('/play', 'Use a group with Music active and its assistant configured. Reply to supported downloaded local media; remote URL, YouTube and search playback remain disabled.'),
    'settings': ('/settings', 'Open this in the group you administer. Inspect settings before changing protection or greetings.'),
}
PAGE_SIZE = 8


def selected(theme):
    requested = getattr(theme, 'worker_plugins', None)
    if requested is None:
        return None
    if tuple(requested) == ('*',):
        from ..modules import MODULES
        compatible = {module.MANIFEST.slug for module in MODULES if module.MANIFEST.clone_compatible}
        return tuple(slug for slug in PROFILES if slug in compatible and slug not in GROUP_CORE)
    return tuple(dict.fromkeys(slug for slug in requested if slug in PROFILES and slug not in GROUP_CORE))


def commands(slug, active):
    from ..modules import MODULES
    manifests = {module.MANIFEST.slug: module.MANIFEST for module in MODULES}
    slugs = GROUP_CORE if slug == 'moderation' else (slug,)
    candidates = tuple(dict.fromkeys(command for key in slugs if key in manifests for command in manifests[key].commands))
    if slug == 'linkshare' and active is not None and 'batch' in active:
        candidates = (*candidates, 'batch')
    # Unknown registry state is not evidence that optional commands are loaded.
    return tuple(command for command in candidates if active is not None and command in active)


def allowed(theme, slug):
    configured = selected(theme)
    return configured is not None and (slug in configured or slug == 'moderation')


def button(theme, slug, *, page=0):
    title, icon, _ = PROFILES[slug]
    return theme.button(title, icon=icon, callback_data=f'worker:{slug}:{page}',
                        style=ButtonStyle.PRIMARY)


def navigation(theme):
    return [theme.button('Home', icon='bot', callback_data=CB_HOME),
            theme.button('All tools', icon='search', callback_data=CB_HELP, style=ButtonStyle.PRIMARY)]


def overview(user, theme, *, active=None, help_mode=False):
    from .screens import Screen, display_name
    from richgram import rich_esc
    configured = selected(theme)
    primary = configured or ('moderation',)
    identity = PROFILES[primary[0]][0] if len(primary) == 1 else 'Multi-plugin'
    icon = PROFILES[primary[0]][1] if len(primary) == 1 else 'bot'
    copy = getattr(theme, 'worker_identity', {})
    identity = rich_esc(copy.get('name') or identity)
    title = f'{identity}' + (' · Help' if help_mode else '')
    visible = [slug for slug in (*primary, 'moderation') if allowed(theme, slug) and (commands(slug, active) or slug == 'filestore')]
    visible = list(dict.fromkeys(visible))
    rows = []
    for slug in dict.fromkeys((*primary, 'moderation')):
        name, accent, _ = PROFILES[slug]
        available = commands(slug, active)
        preferred = [command for command in QUICK_START[slug] if command in available]
        examples = (' · '.join('/' + command for command in (preferred or available[:3]))
                    if available else 'Unknown' if active is None else 'Not registered')
        summary = TASKS[slug] if slug == 'filestore' else examples if help_mode else (TASKS[slug] if available else
            'Availability unknown · refresh to check.' if active is None else 'Not registered in this bot.')
        rows.append((markup(f'{theme.emoji(accent)} {rich_esc(name)}'), summary))
    lines = [f'{theme.emoji("wave")} Welcome, <b>{rich_esc(display_name(user) or "there")}</b>.']
    custom_intro = copy.get('help' if help_mode else 'welcome')
    if custom_intro:
        lines.append(rich_esc(custom_intro))
    elif len(primary) == 1:
        lines.append(PROFILES[primary[0]][2])
    else:
        lines.append('Choose a workspace below. Each tool has its own getting-started guide and command list.')
    if not visible:
        lines.append('Command registration is unknown. Open Availability and refresh.' if active is None else
                     'No tools are currently registered. Ask this bot’s owner to check its configuration.')
    body = panel(title, icon=theme.emoji(icon), subtitle='Explore your tools' if help_mode else 'Quick start', table=Table(headers=('Tools', 'Try' if help_mode else 'What you can do'), rows=tuple(rows)),
                 lines=lines, note='Choose a tool below for instructions.' if not help_mode else 'Group actions require administrator permissions. Optional tools require owner approval and group activation.',
                 footer='/help command · More detail for any available command')
    # One primary action, paired workspaces, then secondary navigation.
    # Labels navigate to real screens; no slash-command/copy shortcuts.
    keys = []
    if visible and not help_mode:
        keys.append([theme.button('Get started', icon='bolt', callback_data=f'worker:guide:{visible[0]}', style=ButtonStyle.PRIMARY)])
    tools = [button(theme, slug) for slug in visible]
    keys.extend(tools[index:index+2] for index in range(0, len(tools), 2))
    keys.append([theme.button('Availability', icon='stats', callback_data='worker:availability'),
                 theme.button('About', icon='info', callback_data='worker:about')])
    keys.append([theme.button('Home' if help_mode else 'How to use',
                             icon='home' if help_mode else 'question',
                             callback_data=CB_HOME if help_mode else CB_HELP,
                             style=ButtonStyle.PRIMARY)])
    return Screen(body, Keyboard(keys))


def plugin_screen(user, theme, slug, *, active=None, page=0):
    from .screens import Screen
    from ..platform.menu import DESCRIPTIONS
    if slug not in PROFILES or not allowed(theme, slug):
        return None
    available = commands(slug, active)
    if slug == 'filestore':
        if page != 0:
            return None
        return Screen(panel('FileStore · Existing links', icon=theme.emoji('lock'),
            lines=list(WORKFLOWS[slug]),
            note='No archive creation commands are installed. This guide does not prove the stored link or channel remains available.',
            footer='Existing links only · open Help for available group tools.'),
            Keyboard([[theme.button('Get started', icon='bolt', callback_data='worker:guide:filestore')], navigation(theme)]))
    if not available:
        return None
    pages = (len(available) + PAGE_SIZE - 1) // PAGE_SIZE
    if not 0 <= page < pages:
        return None
    title, icon, introduction = PROFILES[slug]
    rows = tuple((markup(f'<code>/{command}</code>'), DESCRIPTIONS.get(command, 'Open this command for its current usage and permission checks.'))
                 for command in available[page * PAGE_SIZE:(page + 1) * PAGE_SIZE])
    body = panel(f'{title} · Commands', icon=theme.emoji(icon),
                 table=Table(headers=('Command', 'Usage'), rows=rows), lines=[introduction],
                 note='Send /help followed by a command name for details. Administrator actions still require the appropriate permissions.',
                 footer=f'Page {page + 1} of {pages} · {len(available)} commands · /help command')
    paging = []
    if page:
        paging.append(theme.button('Previous', icon='back', callback_data=f'worker:{slug}:{page - 1}'))
    if page + 1 < pages:
        paging.append(theme.button('Next', icon='arrow', callback_data=f'worker:{slug}:{page + 1}', style=ButtonStyle.PRIMARY))
    keys = ([paging] if paging else []) + [[theme.button('Get started', icon='bolt', callback_data=f'worker:guide:{slug}', style=ButtonStyle.PRIMARY)]] + [navigation(theme)]
    return Screen(body, Keyboard(keys))


def callback(data, user, theme, *, active=None):
    search = re.fullmatch(r'worker:find:([0-9]{1,4}):([A-Za-z0-9_-]{1,32})', data)
    if search:
        try:
            encoded = search[2]
            query = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_', validate=True).decode('utf-8')
            if not query or len(query.encode()) > 24 or any(ord(c) < 32 for c in query):
                return None
            if base64.urlsafe_b64encode(query.encode()).decode().rstrip('=') != encoded:
                return None
        except (ValueError, UnicodeError):
            return None
        return search_screen(user, theme, query, active=active, page=int(search[1]))
    if data == 'worker:availability':
        return availability_screen(user, theme, active=active) if selected(theme) is not None else None
    command = re.fullmatch(r'worker:cmd:([a-z][a-z0-9_]{0,31})', data)
    if command:
        return command_screen(user, theme, command[1], active=active)
    guide = re.fullmatch(r'worker:guide:([a-z_]{1,32})', data)
    if guide:
        return guide_screen(user, theme, guide[1], active=active)
    if data == 'worker:about':
        return about_screen(user, theme, active=active) if theme.worker_plugins is not None else None
    match = re.fullmatch(r'worker:([a-z_]{1,32}):([0-9]{1,3})', data)
    if not match:
        return None
    return plugin_screen(user, theme, match[1], active=active, page=int(match[2]))


def about_screen(user, theme, *, active=None):
    """Worker-owned About panel, without controller promotion or infrastructure details."""
    from .screens import Screen
    from richgram import rich_esc
    copy = getattr(theme, 'worker_identity', {})
    configured = selected(theme) or ('moderation',)
    identity = PROFILES[configured[0]][0] if len(configured) == 1 else 'Multi-plugin'
    rows = tuple((markup(f'{theme.emoji(PROFILES[slug][1])} {PROFILES[slug][0]}'), str(len(commands(slug, active))))
                 for slug in dict.fromkeys((*configured, 'moderation')) if commands(slug, active))
    identity = rich_esc(copy.get('name') or identity)
    body = panel(f'About · {identity}', icon=theme.emoji('info'), subtitle='Purpose & available tools',
                 lines=[rich_esc(copy['about'])] if copy.get('about') else [PROFILES[slug][2] for slug in configured],
                 table=Table(headers=('Tools', 'Commands'), rows=rows),
                 note='Availability depends on this bot’s configuration. Private data and administrator actions remain permission-protected.',
                 footer='Open Help for usage and available commands.')
    return Screen(body, Keyboard([navigation(theme)]))


def lookup(argument, user, theme, *, active=None):
    """Resolve only this bot's tools; never fall through to controller categories."""
    query = (argument or '').strip().lstrip('/!.#$%&?').lower()[:64]
    slug = next((key for key, (name, _, _) in PROFILES.items() if query in (key, name.lower())), None)
    if slug:
        screen = plugin_screen(user, theme, slug, active=active)
        if screen is not None:
            return screen
    direct = command_screen(user, theme, query, active=active)
    if direct is not None:
        return direct
    return search_screen(user, theme, query, active=active)


def search_screen(user, theme, query, *, active=None, page=0):
    from .screens import Screen
    from ..platform.menu import DESCRIPTIONS
    query = query.casefold()
    if selected(theme) is None:
        return None
    if (not query or len(query.encode('utf-8')) > 24 or any(ord(c) < 32 for c in query)):
        if page:
            return None
        return Screen(panel('Find a command', icon=theme.emoji('search'),
            lines=['Search with /help followed by 1–24 UTF-8 bytes without control characters.'],
            note='Exact command and tool names can still be opened directly.'), Keyboard([navigation(theme)]))
    candidates = sorted(name for name in discoverable(theme, active) if name in DESCRIPTIONS)
    matches = sorted((name for name in candidates if query in name or query in DESCRIPTIONS[name].casefold()),
                     key=lambda name: (0 if name.startswith(query) else 1 if query in name else 2, name)) if len(query) >= 3 else []
    fuzzy = False
    if not matches and len(query) >= 3:
        matches = difflib.get_close_matches(query, candidates, n=6, cutoff=0.7)
        fuzzy = bool(matches)
    pages = max(1, (len(matches) + 5) // 6)
    if not 0 <= page < pages:
        return None
    current = matches[page * 6:(page + 1) * 6]
    from richgram import rich_esc
    body = panel('Find a command', icon=theme.emoji('search'),
                 subtitle=f'Results for {rich_esc(query)}',
                 table=Table(headers=('Command', 'What it does'), rows=tuple(
                     (markup(f'<code>/{name}</code>'), DESCRIPTIONS[name]) for name in current)) if current else None,
                 lines=[] if current else ['No matching commands in this bot’s selected, registered tools. Try another /help query.'],
                 note='Similar spelling suggestions; not exact matches.' if fuzzy else 'Command name matches first, then description matches. Send /help followed by a command name for details; search does not execute actions.',
                 footer=f'Page {page+1} / {pages} · {len(matches)} matches · selected, registered commands only')
    keys = []
    encoded = base64.urlsafe_b64encode(query.encode()).decode().rstrip('=')
    paging = []
    if page:
        paging.append(theme.button('Previous', icon='back', callback_data=f'worker:find:{page-1}:{encoded}'))
    if page + 1 < pages:
        paging.append(theme.button('Next', icon='arrow', callback_data=f'worker:find:{page+1}:{encoded}'))
    if paging:
        keys.append(paging)
    return Screen(body, Keyboard(keys + [navigation(theme)]))


def discoverable(theme, active):
    """Intersection of live registry and this worker's feature/navigation boundary."""
    configured = selected(theme)
    if configured is None or active is None:
        return set()
    candidates = {'start', 'help', 'menu', 'about', 'ping'}
    for slug in (*configured, 'moderation'):
        candidates.update(commands(slug, active))
    if configured:
        candidates.update(('plugin', 'plugins'))
    if set(configured) & {'encoder', 'leech', 'renamer'}:
        candidates.update(('jobs', 'cancel'))
    return candidates & set(active)


def command_screen(user, theme, name, *, active=None):
    from .screens import Screen
    from ..platform.menu import DESCRIPTIONS
    if name not in discoverable(theme, active) or name not in DESCRIPTIONS:
        return None
    configured = selected(theme) or ()
    owner = next((slug for slug in (*configured, 'moderation') if name in commands(slug, active)), None)
    from ..modules import MODULES
    slugs = GROUP_CORE if owner == 'moderation' else (owner,) if owner else ()
    manifest = next((module.MANIFEST for module in MODULES
                     if module.MANIFEST.slug in slugs and (name in module.MANIFEST.commands or
                        (owner == 'linkshare' and name == 'batch'))), None)
    description = DESCRIPTIONS[name]
    rows = [(markup(f'<code>/{name}</code>'), description)]
    guide = COMMAND_GUIDES.get(name)
    if name == 'genlink' and owner == 'linkshare':
        guide = ('/genlink -1001234567890', 'Owner, private: register a managed channel in /settings first. Creates normal and request bot links, not file links.')
    if name == 'batch' and owner == 'linkshare':
        guide = ('/batch -1001234567890 -1009876543210', 'Owner, private: provide 1–5 unique managed enabled channel IDs. All targets are checked before issuing normal/request bot links. No replied file is needed.')
    if guide:
        rows.extend([('How to use', guide[0]), ('Before sending', guide[1])])
    rows.append(('Registered here', 'Yes · registration does not prove activation or permission'))
    if manifest is not None:
        rows.extend([('Tool', PROFILES[owner][0]), ('Chat scope', manifest.scope),
                     ('Permissions', ', '.join(manifest.permissions) or 'None declared'),
                     ('Dependencies', ', '.join(manifest.dependencies) or 'None declared'),
                     ('Required credential names', ', '.join(manifest.required_credentials) or 'None declared'),
                     ('Required capabilities', ', '.join('persistent storage' if item=='postgresql' else item for item in manifest.required_capabilities) or 'None declared')])
    else:
        rows.append(('Tool', 'Built-in navigation · no feature requirements declared here'))
    body = panel(f'/{name}', icon=theme.emoji(PROFILES[owner][1] if owner else 'question'),
                 subtitle='Command details',
                 table=Table(headers=('Detail', 'Information'), rows=tuple(rows)),
                 note='Declared requirements are not a readiness check or access grant. Group tools may require Owner approval, admin activation and Telegram rights. Read the usage above and add required arguments before sending.',
                 footer='Send the command for its current usage. Never include passwords or secret tokens.')
    keys = []
    if owner:
        page = commands(owner, active).index(name) // PAGE_SIZE
        keys.append([theme.button('Back to commands', icon='back', callback_data=f'worker:{owner}:{page}'),
                     theme.button('Get started', icon='bolt', callback_data=f'worker:guide:{owner}')])
    keys.append(navigation(theme))
    return Screen(body, Keyboard(keys))


def profile_screen(user, theme, *, active=None):
    from .screens import Screen, display_name
    body = panel('Your profile', icon=theme.emoji('info'), subtitle='Your Telegram details',
                 table=Table(headers=('Detail', 'Value'), rows=(
                     ('Name', display_name(user) or 'Not provided'),
                     ('Telegram ID', str(getattr(user, 'id', None) or 'Not provided')),
                     ('Language', getattr(user, 'language_code', None) or 'Not provided'),
                 )),
                 note='These details come from your Telegram profile, not a paid plan.',
                 footer='Personal settings and access are managed by this bot.')
    return Screen(body, Keyboard([navigation(theme)]))


def guide_screen(user, theme, slug, *, active=None):
    """A live-selected, read-only workflow with safe copy-command shortcuts."""
    from .screens import Screen
    if slug not in PROFILES or not allowed(theme, slug):
        return None
    available = commands(slug, active)
    if not available and slug != 'filestore':
        return None
    title, icon, _ = PROFILES[slug]
    steps = WORKFLOWS[slug]
    rows = tuple((markup(f'{theme.emoji(number)} Step {index}'), text)
                 for index, (number, text) in enumerate(zip(('one', 'two', 'three'), steps), 1))
    body = panel(f'{title} · Get started', icon=theme.emoji(icon), subtitle='A simple path from start to result',
                 table=Table(headers=('Step', 'What to do'), rows=rows),
                 note='Follow the steps above, then send the command when ready. Access checks still apply.',
                 footer='Need exact syntax? Send /help followed by a command name.')
    keys = []
    if available:
        keys.append([theme.button('Browse commands', icon='search', callback_data=f'worker:{slug}:0', style=ButtonStyle.PRIMARY)])
    keys.append(navigation(theme))
    return Screen(body, Keyboard(keys))


def availability_screen(user, theme, *, active=None):
    """Read-only registration facts, never credentials, group grants or live health."""
    from .screens import Screen
    configured = selected(theme)
    if configured is None:
        return None
    rows = []
    for slug in dict.fromkeys((*(configured or ('moderation',)), 'moderation')):
        name, icon, _ = PROFILES[slug]
        count = len(commands(slug, active))
        status = 'Existing-link delivery only · no creation commands' if slug == 'filestore' else 'Unknown' if active is None else 'Commands registered' if count else 'Not registered'
        rows.append((markup(f'{theme.emoji(icon)} {name}'), status, str(count) if active is not None else 'Unknown'))
    body = panel('Tool availability', icon=theme.emoji('stats'), subtitle='Selected tools · current command registration',
                 table=Table(headers=('Tool', 'State', 'Commands'), rows=tuple(rows)),
                 lines=['Not registered can mean disabled runtime, missing setup, or a module that could not load. This screen does not diagnose the cause.'],
                 note='Registration does not prove provider connectivity, Telegram permissions, Owner approval or group activation. Ask the bot’s owner to inspect configuration privately.',
                 footer='Refresh reads the current command registry. No credentials or internal errors are shown.')
    links = [button(theme, slug) for slug in dict.fromkeys((*(configured or ('moderation',)), 'moderation'))
             if allowed(theme, slug) and commands(slug, active)]
    keys = [links[index:index+2] for index in range(0, len(links), 2)]
    keys.extend([[theme.button('Refresh availability', icon='stats', callback_data='worker:availability', style=ButtonStyle.PRIMARY)], navigation(theme)])
    return Screen(body, Keyboard(keys))
