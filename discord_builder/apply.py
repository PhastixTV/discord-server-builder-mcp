"""Apply validated blueprints to Discord guilds."""

from __future__ import annotations

from typing import Any, Callable, Awaitable

from .discord_api import serialize_guild
from .permissions import normalize_permission
from .validation import validate_blueprint

ProgressCallback = Callable[[str], Awaitable[None]]


async def apply_blueprint_to_guild(
    guild,
    blueprint: dict[str, Any],
    *,
    allow_delete: bool = False,
    allow_admin: bool = False,
    allow_privileged: bool = False,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    validation = validate_blueprint(
        blueprint,
        allow_delete=allow_delete,
        allow_admin=allow_admin,
        allow_privileged=allow_privileged,
    )
    if not validation.ok:
        messages = "; ".join(f"{message.path}: {message.message}" for message in validation.errors)
        raise ValueError(f"Blueprint is not safe to apply: {messages}")

    safety = blueprint.get("safety") or {}
    if (safety.get("delete_unknown_channels") or safety.get("delete_unknown_roles")) and not allow_delete:
        raise ValueError("Deletion was requested by the blueprint but --allow-delete was not provided.")
    if safety.get("allow_admin_roles") and not allow_admin:
        raise ValueError("Administrator roles were requested but --allow-admin was not provided.")
    if safety.get("allow_privileged_permissions") and not allow_privileged:
        raise ValueError("Privileged permissions were requested but --allow-privileged was not provided.")

    if progress:
        await progress("Creating and updating roles")
    roles_by_name = {role.name: role for role in guild.roles}
    for role_spec in blueprint.get("roles", []):
        role = roles_by_name.get(role_spec["name"])
        permissions = _permissions(role_spec.get("permissions", []))
        color = _color(role_spec.get("color"))
        payload = {
            "permissions": permissions,
            "colour": color,
            "hoist": bool(role_spec.get("hoist", False)),
            "mentionable": bool(role_spec.get("mentionable", False)),
            "reason": "discord-server-builder-mcp apply",
        }
        if role:
            await role.edit(**payload)
        else:
            role = await guild.create_role(name=role_spec["name"], **payload)
        roles_by_name[role_spec["name"]] = role

    if progress:
        await progress("Creating and updating categories")
    categories_by_name = {category.name: category for category in guild.categories}
    for category_spec in blueprint.get("categories", []):
        overwrites = _overwrites(guild, roles_by_name, category_spec.get("overwrites", []))
        category = categories_by_name.get(category_spec["name"])
        if category:
            await category.edit(overwrites=overwrites, reason="discord-server-builder-mcp apply")
        else:
            category = await guild.create_category(
                name=category_spec["name"],
                overwrites=overwrites,
                reason="discord-server-builder-mcp apply",
            )
        categories_by_name[category_spec["name"]] = category

    if progress:
        await progress("Creating and updating channels")
    channels_by_name = {channel.name: channel for channel in guild.channels if not _is_category(channel)}
    desired_channel_names: set[str] = set()
    for category_spec in blueprint.get("categories", []):
        category = categories_by_name[category_spec["name"]]
        for channel_spec in category_spec.get("channels", []):
            desired_channel_names.add(channel_spec["name"])
            channel = await _upsert_channel(guild, roles_by_name, channels_by_name, channel_spec, category)
            channels_by_name[channel_spec["name"]] = channel

    for channel_spec in blueprint.get("top_level_channels", []) or []:
        desired_channel_names.add(channel_spec["name"])
        channel = await _upsert_channel(guild, roles_by_name, channels_by_name, channel_spec, None)
        channels_by_name[channel_spec["name"]] = channel

    if safety.get("delete_unknown_channels") and allow_delete:
        if progress:
            await progress("Deleting channels not present in blueprint")
        for channel in list(guild.channels):
            if _is_category(channel):
                continue
            if channel.name not in desired_channel_names:
                await channel.delete(reason="discord-server-builder-mcp delete_unknown_channels")

        desired_category_names = {category["name"] for category in blueprint.get("categories", [])}
        for category in list(guild.categories):
            if category.name not in desired_category_names:
                await category.delete(reason="discord-server-builder-mcp delete_unknown_channels")

    if safety.get("delete_unknown_roles") and allow_delete:
        if progress:
            await progress("Deleting roles not present in blueprint")
        desired_role_names = {role["name"] for role in blueprint.get("roles", [])}
        for role in list(guild.roles):
            if role.is_default() or role.managed:
                continue
            if role.name not in desired_role_names:
                await role.delete(reason="discord-server-builder-mcp delete_unknown_roles")

    if progress:
        await progress("Apply complete")
    return serialize_guild(guild)


async def _upsert_channel(guild, roles_by_name, channels_by_name, channel_spec, category):
    channel = channels_by_name.get(channel_spec["name"])
    overwrites = _overwrites(guild, roles_by_name, channel_spec.get("overwrites", []))
    channel_type = str(channel_spec.get("type", "text")).lower()
    common = {
        "category": category,
        "overwrites": overwrites,
        "reason": "discord-server-builder-mcp apply",
    }
    if "topic" in channel_spec:
        common["topic"] = channel_spec.get("topic")
    if "description" in channel_spec and "topic" not in common:
        common["topic"] = channel_spec.get("description")
    if "nsfw" in channel_spec:
        common["nsfw"] = bool(channel_spec.get("nsfw"))
    if "slowmode_seconds" in channel_spec:
        common["slowmode_delay"] = int(channel_spec.get("slowmode_seconds") or 0)

    if channel:
        await channel.edit(**_edit_payload(channel, common))
        return channel

    if channel_type == "text":
        return await guild.create_text_channel(name=channel_spec["name"], **common)
    if channel_type == "forum":
        return await guild.create_forum(name=channel_spec["name"], **common)
    if channel_type == "stage":
        return await guild.create_stage_channel(
            name=channel_spec["name"],
            category=category,
            overwrites=overwrites,
            reason="discord-server-builder-mcp apply",
        )
    if channel_type == "voice":
        voice_payload = {
            "category": category,
            "overwrites": overwrites,
            "reason": "discord-server-builder-mcp apply",
        }
        if channel_spec.get("bitrate"):
            voice_payload["bitrate"] = int(channel_spec["bitrate"])
        if channel_spec.get("user_limit") is not None:
            voice_payload["user_limit"] = int(channel_spec["user_limit"])
        return await guild.create_voice_channel(name=channel_spec["name"], **voice_payload)
    raise ValueError(f"Unsupported channel type: {channel_type}")


def _edit_payload(channel, payload):
    channel_type_name = channel.__class__.__name__.lower()
    if "voice" in channel_type_name or "stage" in channel_type_name:
        payload = {key: value for key, value in payload.items() if key not in {"topic", "nsfw", "slowmode_delay"}}
    return payload


def _permissions(permission_names):
    import discord

    permissions = discord.Permissions.none()
    for raw_name in permission_names or []:
        name = normalize_permission(raw_name)
        if hasattr(permissions, name):
            setattr(permissions, name, True)
    return permissions


def _color(value):
    import discord

    if not value:
        return discord.Colour.default()
    return discord.Colour(int(str(value).lstrip("#"), 16))


def _overwrites(guild, roles_by_name, overwrites):
    import discord

    result = {}
    for overwrite_spec in overwrites or []:
        target_name = overwrite_spec.get("target") or overwrite_spec.get("role")
        if target_name in {"@everyone", "everyone"}:
            target = guild.default_role
        else:
            target = roles_by_name.get(target_name)
        if target is None:
            continue
        overwrite = discord.PermissionOverwrite()
        for raw_name in overwrite_spec.get("allow", []):
            name = normalize_permission(raw_name)
            if hasattr(overwrite, name):
                setattr(overwrite, name, True)
        for raw_name in overwrite_spec.get("deny", []):
            name = normalize_permission(raw_name)
            if hasattr(overwrite, name):
                setattr(overwrite, name, False)
        result[target] = overwrite
    return result


def _is_category(channel) -> bool:
    return channel.__class__.__name__ == "CategoryChannel"
