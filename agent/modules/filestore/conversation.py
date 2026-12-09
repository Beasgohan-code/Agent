"""Import compatibility for the retired archive-creation conversation.

No upload/download, archive copy, state admission or grant creation is supported.
The runtime does not construct this adapter or attach any message watcher.
"""
from ...utils.rich import reply


class ArchiveConversation:
    """Refuse obsolete integrations instead of silently recreating old features."""

    def __init__(self, ctx, generate=None, **kwargs):
        self.state = None

    async def start(self, client, message, mode=None):
        await reply(message, 'Archive creation has been permanently removed. Existing issued archive links can still be opened in private chat.')
        return False

    async def receive(self, client, message):
        return False
