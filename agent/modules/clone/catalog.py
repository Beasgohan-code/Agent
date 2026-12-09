"""Reviewed guided templates; credential-bearing templates require their own setup."""

# action -> (registered module slug, presentation name, archive channel required)
TEMPLATES = {
    "files": ("filestore", "FileStore", True),
    "encoder": ("encoder", "Encoder", False),
    "moderation": ("moderation", "Group Management", False),
    "postmaker": ("postmaker", "Post maker", False),
    "linkshare": ("linkshare", "Linkshare", False),
    "leech": ("leech", "Leech", False),
    "music": ("music", "Music", False),
    "ai_agent": ("ai_agent", "AI Agent", False),
}
ALLOWED_PLUGINS = frozenset(item[0] for item in TEMPLATES.values())


def selection_label(slugs):
    names = {
        slug: name
        for action, (slug, name, _) in TEMPLATES.items()
        if action not in ("file_suite", "full_suite")
    }
    return ", ".join(names.get(slug, "unsupported") for slug in slugs)


# Bundles are explicit, reviewed plugin sets, not arbitrary plugin imports.
FILE_SUITE = ("filestore", "encoder", "linkshare", "leech", "postmaker")
TEMPLATES["file_suite"] = ("filestore", "File tools suite", True)
FULL_SUITE = FILE_SUITE + ("moderation", "music", "ai_agent")
TEMPLATES["full_suite"] = ("filestore", "Full Meiko suite", True)
TEMPLATE_PLUGINS = {
    action: (FULL_SUITE if action == "full_suite" else FILE_SUITE if action == "file_suite" else (slug,))
    for action, (slug, _name, _archive) in TEMPLATES.items()
}
SUPPORTED_SELECTIONS = frozenset(TEMPLATE_PLUGINS.values())


def plan_selection(requested):
    """Canonical reviewed set, including validation of mandatory core compatibility.

    Structural planning intentionally precedes credential collection. Full
    requirements are checked by validate_selection before commit and construction.
    Mandatory core is injected by AgentBot.select; don't store it as optional slots.
    """
    from dataclasses import replace
    from ...modules import MODULES
    from ...platform.policy import GROUP_CORE
    from ...platform.selection import resolve_selection, normalize_slugs
    manifests = [replace(m.MANIFEST, required_credentials=(), required_capabilities=(),
                         premium_required=False) for m in MODULES]
    requested = normalize_slugs(requested)
    resolved = resolve_selection(requested, manifests=manifests, for_clone=True,
                                 mandatory=GROUP_CORE)
    explicit = {s.strip().lower() for s in requested}
    return tuple(s for s in resolved if s not in GROUP_CORE or s in explicit)


def validate_selection(requested, *, ai_api_key=None, ai_model=None,
                       assistant_session=None, capabilities=(), premium=False):
    from ...modules import MODULES
    from ...platform.credentials import validate_ai_key, validate_ai_model, CredentialError
    from ...platform.policy import GROUP_CORE
    from ...platform.selection import resolve_selection, SelectionError
    selection = plan_selection(requested)
    credentials = dict(ai_api_key=ai_api_key, ai_model=ai_model,
                       assistant_session=assistant_session)
    resolve_selection(selection, manifests=[m.MANIFEST for m in MODULES],
                      mandatory=GROUP_CORE, for_clone=True, credentials=credentials,
                      capabilities=capabilities, premium=premium)
    if 'ai_agent' in selection:
        try:
            validate_ai_key(ai_api_key)
            validate_ai_model(ai_model)
        except CredentialError as exc:
            raise SelectionError('invalid_credentials', plugin='ai_agent', fields=(exc.field,)) from None
    if 'music' in selection:
        from .assistant import validate_session
        try:
            validate_session(assistant_session)
        except Exception:
            raise SelectionError('invalid_credentials', plugin='music', fields=('assistant_session',)) from None
    return selection


# Factory presets are configuration inputs, not a parallel plugin registry.
# Legacy TEMPLATES actions above remain valid for outstanding setup callbacks.
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class FactoryTemplate:
    slug: str
    title: str
    description: str
    plugins: tuple[str, ...]
    command_priority: tuple[str, ...]
    welcome: str
    about: str
    setup_checklist: tuple[str, ...]
    dashboard_sections: tuple[str, ...] = ('overview', 'configuration', 'plugins', 'commands', 'diagnostics', 'activity')
    defaults: tuple[tuple[str, object], ...] = (('log_channel', None), ('storage_channel', None))


def _preset(slug, title, description, plugins, commands, checklist):
    return FactoryTemplate(slug, title, description, plugins, commands,
        f'Welcome to {title}. {description}',
        f'{title}: {description} Feature availability depends on configuration and permissions.',
        ('Connect your own bot securely.', *checklist, 'Review your selection and verify startup.'))


FACTORY_TEMPLATES = MappingProxyType({item.slug: item for item in (
    _preset('filestore_pro', 'FileStore Pro',
        'Compatibility delivery for previously issued archive links. New archive creation and uploads are retired.',
        ('filestore',), (), ('Existing archive data is required for delivery.', 'Confirm access to the original archive channel.')),
    _preset('media_downloader', 'Media Downloader',
        'Download supported public files and manage personal upload captions and thumbnails.',
        ('leech',), ('leech', 'mirror'), ('Review download limits and blocked private-network destinations.',)),
    _preset('encoder_studio', 'Encoder Studio',
        'Encode, compress and inspect supported media with your own cancellable jobs.',
        ('encoder',), ('encode', 'compress', 'mediainfo'), ('Confirm media dependencies and available job capacity.',)),
    _preset('music_assistant', 'Music Assistant',
        'Manage group-call playback and queues using a dedicated assistant you control.',
        ('music',), ('play', 'queue', 'voicehealth'), ('Provide a dedicated authorized assistant session.', 'Verify voice dependencies and group plugin approval.')),
    _preset('group_guardian', 'Group Guardian',
        'Manage group protection, member moderation, rules and anti-spam policies.',
        ('moderation',), ('settings', 'warn', 'antispam'), ('Add the bot to your group with only the required administrator rights.',)),
    _preset('community_manager', 'Community Manager',
        'Manage group greetings, rules, reports and community posts.',
        ('moderation', 'postmaker'), ('settings', 'setwelcome', 'setrules', 'post'), ('Verify group administration and publishing destinations.',)),
    _preset('ai_assistant', 'AI Assistant',
        'Answer explicit questions with your own provider credentials; private auto-chat is opt-in.',
        ('ai_agent',), ('ask', 'autochat'), ('Provide your own provider API key and model.', 'Review what questions are sent to the provider.')),
    _preset('link_sharing_hub', 'Link Sharing Hub',
        'Share managed channels through normal and request-access bot links with per-channel approval policy.',
        ('linkshare',), ('genlink', 'batch', 'settings'), ('Register channels where you and the bot have invite authority.',)),
    _preset('creator_studio', 'Creator Studio',
        'Prepare media and compose posts with existing clone-compatible creator tools.',
        ('encoder', 'postmaker'), ('encode', 'post'), ('Review media limits and verify publishing permissions.',)),
    _preset('meiko_all_in_one', 'Meiko All-in-One',
        'Combine the supported media, channel, community, AI and music tools; each retains its own requirements.',
        ('filestore', 'leech', 'encoder', 'postmaker', 'linkshare', 'moderation', 'music', 'ai_agent'),
        ('help', 'settings', 'jobs'), ('Provide separate AI credentials and a dedicated assistant session.', 'Verify media/voice dependencies, channel rights and optional group activation.')),
)})


def describe_template(template_id, *, enabled_plugins=None):
    """Project current source capabilities; registration is not live readiness.

    An explicit enabled set filters commands for an observed worker. None is
    source-level preview only. No controller operations or credentials included.
    """
    from ...modules import MODULES
    from ...platform.policy import GROUP_CORE
    template = FACTORY_TEMPLATES[template_id]
    plugins = plan_selection(template.plugins)
    manifests = {module.MANIFEST.slug: module.MANIFEST for module in MODULES}
    selected = tuple(dict.fromkeys((*plugins, *GROUP_CORE)))
    if enabled_plugins is not None:
        enabled = frozenset(enabled_plugins)
        selected = tuple(slug for slug in selected if slug in enabled)
    commands = tuple(dict.fromkeys(c for slug in selected for c in manifests[slug].commands))
    preferred = tuple(c for c in template.command_priority if c in commands)
    ordered = (*preferred, *(c for c in commands if c not in preferred))
    return dict(template=template, plugins=plugins, commands=tuple(ordered), ready=None,
                permissions=tuple(sorted({p for slug in selected for p in manifests[slug].permissions})),
                required_credentials=tuple(sorted({p for slug in selected for p in manifests[slug].required_credentials})),
                required_capabilities=tuple(sorted({p for slug in selected for p in manifests[slug].required_capabilities})),
                defaults=dict(template.defaults), welcome=template.welcome, about=template.about,
                checklist=template.setup_checklist, dashboard_sections=template.dashboard_sections)


def validate_identity_text(field, value):
    """Plain text only, bounded, with common accidentally-pasted credentials refused."""
    import re
    if field == 'presentation_style':
        if value not in ('native', 'unicode', 'default'):
            raise ValueError('Choose native or unicode.')
        return value
    limit = 80 if field == 'name' else 1000
    if (not isinstance(value, str) or len(value) > limit
            or any(ord(c) < 32 and c not in '\n\t' for c in value)
            or re.search(r'\b[0-9]{6,12}:[A-Za-z0-9_-]{25,}', value)
            or re.search(r'\bsk-[A-Za-z0-9_-]{20,}', value)):
        raise ValueError('Invalid or credential-like clone presentation text.')
    return value


def worker_identity(clone):
    """Validate plain-text tenant copy; never interpret HTML or copy parent identity."""
    item = FACTORY_TEMPLATES.get(clone.factory_template)
    for field in ('name', 'welcome_text', 'help_text', 'about_text'):
        value = validate_identity_text(field, getattr(clone, field))
        if any(secret and secret in value for secret in (clone.token, clone.ai_api_key, clone.assistant_session)):
            raise ValueError('Credentials cannot be presentation text.')
    validate_identity_text('presentation_style', clone.presentation_style)
    return dict(style=clone.presentation_style, name=clone.name or (item.title if item else ''),
                welcome=clone.welcome_text or (item.welcome if item else ''),
                help=clone.help_text,
                about=clone.about_text or (item.about if item else ''))
