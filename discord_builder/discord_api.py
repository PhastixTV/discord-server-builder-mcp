"""Discord API serialization and session helpers."""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager
from typing import Any

from .permissions import normalize_permission


class DiscordSession(AbstractAsyncContextManager):
    def __init__(self, token: str, *, timeout: int = 30):
        self.token = token
        self.timeout = timeout
        self.client = None
        self._task = None

    async def __aenter__(self):
        import discord

        intents = discord.Intents.default()
        intents.guilds = True
        self.client = discord.Client(intents=intents)
        ready = asyncio.Event()

        @self.client.event
        async def on_ready():
            ready.set()

        self._task = asyncio.create_task(self.client.start(self.token))
        await asyncio.wait_for(ready.wait(), timeout=self.timeout)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if self.client:
            await self.client.close()
        if self._task:
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def guild(self, guild_id: int):
        if not self.client:
            raise RuntimeError("Discord session is not connected.")
        guild = self.client.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError(f"Bot is not connected to guild {guild_id}.")
        return guild


def serialize_guild(guild) -> dict[str, Any]:
    import discord

    document: dict[str, Any] = {
        "version": 1,
        "guild": {"id": str(guild.id), "name": guild.name},
        "roles": [],
        "categories": [],
        "top_level_channels": [],
    }

    for role in sorted(guild.roles, key=lambda item: item.position):
        if role.is_default() or role.managed:
            continue
        document["roles"].append(
            {
                "name": role.name,
                "color": f"#{role.color.value:06X}" if role.color.value else None,
                "permissions": _serialize_permissions(role.permissions),
                "hoist": role.hoist,
                "mentionable": role.mentionable,
            }
        )

    for category in sorted(guild.categories, key=lambda item: item.position):
        category_data = {
            "name": category.name,
            "overwrites": _serialize_overwrites(guild, category.overwrites),
            "channels": [],
        }
        for channel in sorted(category.channels, key=lambda item: item.position):
            category_data["channels"].append(_serialize_channel(guild, channel))
        document["categories"].append(category_data)

    for channel in sorted(guild.channels, key=lambda item: item.position):
        if isinstance(channel, discord.CategoryChannel) or channel.category is not None:
            continue
        document["top_level_channels"].append(_serialize_channel(guild, channel))

    return document


def _serialize_channel(guild, channel) -> dict[str, Any]:
    import discord

    channel_type = "text"
    if isinstance(channel, discord.VoiceChannel):
        channel_type = "voice"
    elif isinstance(channel, discord.StageChannel):
        channel_type = "stage"
    elif isinstance(channel, discord.ForumChannel):
        channel_type = "forum"

    data: dict[str, Any] = {
        "name": channel.name,
        "type": channel_type,
        "overwrites": _serialize_overwrites(guild, channel.overwrites),
    }
    if getattr(channel, "topic", None):
        data["topic"] = channel.topic
    if getattr(channel, "nsfw", False):
        data["nsfw"] = True
    if getattr(channel, "slowmode_delay", 0):
        data["slowmode_seconds"] = channel.slowmode_delay
    if getattr(channel, "bitrate", None):
        data["bitrate"] = channel.bitrate
    if getattr(channel, "user_limit", None):
        data["user_limit"] = channel.user_limit
    return data


def _serialize_permissions(permissions) -> list[str]:
    return sorted(normalize_permission(name) for name, enabled in permissions if enabled)


def _serialize_overwrites(guild, overwrites) -> list[dict[str, Any]]:
    serialized = []
    for target, overwrite in overwrites.items():
        if target == guild.default_role:
            target_name = "@everyone"
        else:
            target_name = target.name
        allow, deny = overwrite.pair()
        serialized.append(
            {
                "target": target_name,
                "allow": _serialize_permissions(allow),
                "deny": _serialize_permissions(deny),
            }
        )
    return sorted(serialized, key=lambda item: item["target"])
