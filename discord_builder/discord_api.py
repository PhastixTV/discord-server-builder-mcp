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

    async def guild(self, guild_id: int | str):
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
        document["roles"].append(serialize_role(role))

    for category in sorted(guild.categories, key=lambda item: item.position):
        category_data = {
            "name": category.name,
            "overwrites": serialize_overwrites(guild, category.overwrites),
            "channels": [],
        }
        for channel in sorted(category.channels, key=lambda item: item.position):
            category_data["channels"].append(serialize_channel(guild, channel))
        document["categories"].append(category_data)

    for channel in sorted(guild.channels, key=lambda item: item.position):
        if isinstance(channel, discord.CategoryChannel) or channel.category is not None:
            continue
        document["top_level_channels"].append(serialize_channel(guild, channel))

    return document


def serialize_role(role) -> dict[str, Any]:
    return {
        "name": role.name,
        "color": f"#{role.color.value:06X}" if role.color.value else None,
        "permissions": serialize_permissions(role.permissions),
        "hoist": role.hoist,
        "mentionable": role.mentionable,
    }


def serialize_channel(guild, channel) -> dict[str, Any]:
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
        "overwrites": serialize_overwrites(guild, channel.overwrites),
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
    if channel_type == "forum":
        tags = [serialize_forum_tag(tag) for tag in getattr(channel, "available_tags", [])]
        if tags:
            data["available_tags"] = tags
    return data


def serialize_permissions(permissions) -> list[str]:
    return sorted(normalize_permission(name) for name, enabled in permissions if enabled)


def serialize_overwrites(guild, overwrites) -> list[dict[str, Any]]:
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
                "allow": serialize_permissions(allow),
                "deny": serialize_permissions(deny),
            }
        )
    return sorted(serialized, key=lambda item: item["target"])


def serialize_forum_tag(tag) -> dict[str, Any]:
    emoji = getattr(tag, "emoji", None)
    if hasattr(emoji, "id") and getattr(emoji, "id", None):
        emoji_value: Any = {"id": str(emoji.id), "name": getattr(emoji, "name", None)}
    elif hasattr(emoji, "name"):
        emoji_value = getattr(emoji, "name", None)
    else:
        emoji_value = emoji
    tag_id = getattr(tag, "id", None)
    data: dict[str, Any] = {
        "id": str(tag_id) if tag_id not in {None, 0} else None,
        "name": tag.name,
        "emoji": emoji_value,
        "moderated": bool(getattr(tag, "moderated", False)),
    }
    return {key: value for key, value in data.items() if value is not None}


def serialize_welcome_screen(screen) -> dict[str, Any]:
    channels = []
    for welcome_channel in getattr(screen, "channels", []) or []:
        channel = getattr(welcome_channel, "channel", None)
        channels.append(
            {
                "channel_id": str(getattr(channel, "id", "")) if channel is not None else None,
                "channel_name": getattr(channel, "name", None),
                "description": getattr(welcome_channel, "description", None),
                "emoji": _serialize_emoji(getattr(welcome_channel, "emoji", None)),
            }
        )
    return {
        "enabled": bool(getattr(screen, "enabled", False)),
        "description": getattr(screen, "description", None),
        "welcome_channels": channels,
    }


def serialize_onboarding(onboarding) -> dict[str, Any]:
    return {
        "enabled": bool(getattr(onboarding, "enabled", False)),
        "mode": _enum_name(getattr(onboarding, "mode", None)),
        "default_channel_ids": [str(channel_id) for channel_id in getattr(onboarding, "default_channel_ids", [])],
        "default_channels": [_snowflake_summary(channel) for channel in getattr(onboarding, "default_channels", [])],
        "prompts": [_serialize_onboarding_prompt(prompt) for prompt in getattr(onboarding, "prompts", [])],
    }


def _serialize_onboarding_prompt(prompt) -> dict[str, Any]:
    return {
        "id": str(prompt.id) if getattr(prompt, "id", None) is not None else None,
        "type": _enum_name(getattr(prompt, "type", None)),
        "title": getattr(prompt, "title", None),
        "single_select": bool(getattr(prompt, "single_select", False)),
        "required": bool(getattr(prompt, "required", False)),
        "in_onboarding": bool(getattr(prompt, "in_onboarding", False)),
        "options": [_serialize_onboarding_option(option) for option in getattr(prompt, "options", [])],
    }


def _serialize_onboarding_option(option) -> dict[str, Any]:
    return {
        "id": str(option.id) if getattr(option, "id", None) is not None else None,
        "title": getattr(option, "title", None),
        "description": getattr(option, "description", None),
        "emoji": _serialize_emoji(getattr(option, "emoji", None)),
        "channel_ids": [str(channel_id) for channel_id in getattr(option, "channel_ids", [])],
        "role_ids": [str(role_id) for role_id in getattr(option, "role_ids", [])],
        "channels": [_snowflake_summary(channel) for channel in getattr(option, "channels", [])],
        "roles": [_snowflake_summary(role) for role in getattr(option, "roles", [])],
    }


def _serialize_emoji(emoji) -> Any:
    if emoji is None:
        return None
    if hasattr(emoji, "id") and getattr(emoji, "id", None):
        return {"id": str(emoji.id), "name": getattr(emoji, "name", None)}
    if hasattr(emoji, "name"):
        return getattr(emoji, "name", None)
    return emoji


def _snowflake_summary(item) -> dict[str, Any]:
    return {
        "id": str(getattr(item, "id", "")),
        "name": getattr(item, "name", None),
    }


def _enum_name(value) -> str | None:
    return getattr(value, "name", None) if value is not None else None
