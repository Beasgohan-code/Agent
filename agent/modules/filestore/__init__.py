"""Retired archive creation surface; existing archive links remain redeemable.

No vault commands, creation conversations or upload watcher are registered.
Linkshare owns channel /batch independently of this compatibility module.
"""
from ...platform.manifest import PluginManifest
from .channel_links import build as build_archive_redemption

MANIFEST = PluginManifest(
    group_compatible=False,
    clone_compatible=True,
    slug="filestore",
    name="Archive link compatibility",
    version="2.0.0",
    description="Redeem previously issued archive links; no creation commands.",
    commands=(),
    permissions=("messages.send",),
    scope="private",
)


def build(ctx):
    build_archive_redemption(ctx)
    return MANIFEST, {}


def extra_handlers(ctx):
    return []
