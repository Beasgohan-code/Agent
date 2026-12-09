"""Compatibility delivery for previously issued archive links only.

Archive creation commands, input parsers and upload workflows are retired.
"""

import re
import logging
from pyrogram.enums import ChatType, ChatMemberStatus
from ...utils.rich import reply

logger = logging.getLogger(__name__)
from ...platform.archive_links import database


def private(message):
    uid = getattr(getattr(message, "from_user", None), "id", None)
    chat = getattr(message, "chat", None)
    return (
        type(uid) is int
        and uid > 0
        and getattr(chat, "type", None) == ChatType.PRIVATE
        and chat.id == uid
        and getattr(message, "sender_chat", None) is None
    )


def build(ctx):
    async def redeem(client, message, token):
        if not private(message):
            await reply(
                message, "Open archive links in your private chat with this bot."
            )
            return
        delivered = 0
        claimed = False
        try:
            if not re.fullmatch(r"[A-Za-z0-9_-]{32}", token):
                raise ValueError("Archive link is invalid or expired.")
            if type(getattr(message, "id", None)) is not int or message.id <= 0:
                raise ValueError("A valid private command message is required.")
            db = database(ctx)
            async with db._pool.acquire(timeout=5) as conn:
                async with conn.transaction():
                    row = await conn.fetchrow(
                        "SELECT * FROM agent_archive_links WHERE tenant=$1 AND token=$2 AND expires_at>now() AND NOT revoked FOR UPDATE",
                        db.scope,
                        token,
                        timeout=5,
                    )
                    if row is None:
                        raise ValueError("Archive link is invalid or expired.")
                    if row["max_uses"] is not None and row["uses"] >= row["max_uses"]:
                        raise ValueError("Archive request limit reached.")
                    claimed = bool(
                        await conn.fetchval(
                            """INSERT INTO agent_archive_deliveries(tenant,token,user_id,message_id) VALUES($1,$2,$3,$4)
                        ON CONFLICT DO NOTHING RETURNING true""",
                            db.scope,
                            token,
                            message.from_user.id,
                            message.id,
                            timeout=5,
                        )
                    )
                    if claimed:
                        await conn.execute(
                            "UPDATE agent_archive_links SET uses=uses+1 WHERE tenant=$1 AND token=$2",
                            db.scope,
                            token,
                            timeout=5,
                        )
            if not claimed:
                raise ValueError(
                    "This delivery request was already recorded. It will not be automatically replayed."
                )
            chat = await client.get_chat(row["channel_id"])
            if getattr(chat, "type", None) != ChatType.CHANNEL or getattr(
                chat, "has_protected_content", False
            ):
                raise ValueError("Archive access or copying is no longer available.")
            me = await client.get_me()
            for uid in (row["owner_id"], me.id):
                member = await client.get_chat_member(row["channel_id"], uid)
                if member.status not in (
                    ChatMemberStatus.OWNER,
                    ChatMemberStatus.ADMINISTRATOR,
                ):
                    raise ValueError("Archive administrator access is no longer valid.")
            for mid in row["message_ids"] or range(row["first_id"], row["last_id"] + 1):
                async with db._pool.acquire(timeout=5) as conn:
                    valid = await conn.fetchval(
                        "SELECT 1 FROM agent_archive_links WHERE tenant=$1 AND token=$2 AND expires_at>now() AND NOT revoked",
                        db.scope,
                        token,
                        timeout=5,
                    )
                if not valid:
                    raise ValueError(
                        "Archive link expired or was revoked during delivery."
                    )
                async with db._pool.acquire(timeout=5) as conn:
                    await conn.execute(
                        "INSERT INTO agent_archive_delivery_items(tenant,token,user_id,message_id,source_id) VALUES($1,$2,$3,$4,$5)",
                        db.scope,
                        token,
                        message.from_user.id,
                        message.id,
                        mid,
                        timeout=5,
                    )
                try:
                    sent = await client.copy_message(
                        message.chat.id, row["channel_id"], mid
                    )
                    if type(getattr(sent, "id", None)) is not int or sent.id <= 0:
                        raise ValueError("Telegram did not confirm the next copy.")
                except Exception:
                    async with db._pool.acquire(timeout=5) as conn:
                        await conn.execute(
                            "UPDATE agent_archive_delivery_items SET outcome='unconfirmed' WHERE tenant=$1 AND token=$2 AND user_id=$3 AND message_id=$4 AND source_id=$5",
                            db.scope,
                            token,
                            message.from_user.id,
                            message.id,
                            mid,
                            timeout=5,
                        )
                    raise
                delivered += 1
                async with db._pool.acquire(timeout=5) as conn:
                    async with conn.transaction():
                        await conn.execute(
                            "UPDATE agent_archive_delivery_items SET outcome='applied',destination_id=$6 WHERE tenant=$1 AND token=$2 AND user_id=$3 AND message_id=$4 AND source_id=$5",
                            db.scope,
                            token,
                            message.from_user.id,
                            message.id,
                            mid,
                            sent.id,
                            timeout=5,
                        )
                        await conn.execute(
                            "UPDATE agent_archive_deliveries SET delivered=$5 WHERE tenant=$1 AND token=$2 AND user_id=$3 AND message_id=$4",
                            db.scope,
                            token,
                            message.from_user.id,
                            message.id,
                            delivered,
                            timeout=5,
                        )
            outcome = "applied"
        except Exception:
            outcome = "unconfirmed"
            if not claimed:
                await reply(
                    message,
                    "Archive link unavailable, expired, request limit reached, or this request was already recorded. No new copies attempted.",
                )
                return
        try:
            async with database(ctx)._pool.acquire(timeout=5) as conn:
                await conn.execute(
                    "UPDATE agent_archive_deliveries SET outcome=$5,delivered=$6 WHERE tenant=$1 AND token=$2 AND user_id=$3 AND message_id=$4",
                    database(ctx).scope,
                    token,
                    message.from_user.id,
                    message.id,
                    outcome,
                    delivered,
                    timeout=5,
                )
        except Exception:
            await reply(
                message,
                f"{delivered} copies confirmed by Telegram; saving the delivery outcome was unconfirmed. No automatic retry.",
            )
            return
        if outcome != "applied":
            await reply(
                message,
                f"{delivered} copies confirmed; remaining delivery unconfirmed. Check received messages before trying a new request. No automatic retry.",
            )

    router = getattr(ctx, "deeplinks", None)
    if router is not None:
        router.register("archive", redeem)
    return {}
