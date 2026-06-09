"""Direct Discord administration helpers used by the MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .backup import write_backup
from .diff import build_plan, format_plan, plan_summary
from .discord_api import (
    serialize_channel,
    serialize_forum_tag,
    serialize_guild,
    serialize_onboarding,
    serialize_overwrites,
    serialize_welcome_screen,
)
from .loader import load_document
from .permissions import ADMIN_PERMISSIONS, DISCORD_PERMISSIONS, PRIVILEGED_PERMISSIONS, normalize_permission

ADMIN_REASON = "discord-server-builder-mcp admin"
BackupWriter = Callable[[int | str, dict[str, Any], str | Path], Path]
Snapshotter = Callable[[Any], dict[str, Any]]


class ResolveError(ValueError):
    """Raised when a Discord object reference cannot be resolved uniquely."""


def ok(**values: Any) -> dict[str, Any]:
    return {"ok": True, **values}


def error_response(error: str, **values: Any) -> dict[str, Any]:
    return {"ok": False, "error": error, **values}


def unsupported_response(reason: str, **values: Any) -> dict[str, Any]:
    return error_response(reason, api_supported=False, reason=reason, **values)


def exception_response(exc: Exception) -> dict[str, Any]:
    try:
        import discord
    except ImportError:
        discord = None

    if discord and isinstance(exc, discord.Forbidden):
        return error_response(
            "Discord API rejected the request because the bot is missing permissions.",
            status=getattr(exc, "status", None),
            code=getattr(exc, "code", None),
            text=getattr(exc, "text", None),
        )
    if discord and isinstance(exc, discord.HTTPException):
        return error_response(
            "Discord API rejected the request.",
            status=getattr(exc, "status", None),
            code=getattr(exc, "code", None),
            text=getattr(exc, "text", None),
        )
    return error_response(str(exc))


def require_confirmation(guild_id: str, confirmation: str, *, action: str = "APPLY") -> dict[str, Any] | None:
    expected = f"{action}:{guild_id}"
    if confirmation != expected:
        return error_response(f"Confirmation must be exactly {expected}.", expected_confirmation=expected)
    return None


def require_delete_allowed(allow_delete: bool) -> dict[str, Any] | None:
    if not allow_delete:
        return error_response("This destructive tool requires allow_delete=True.")
    return None


def write_pre_mutation_backup(
    guild_id: int | str,
    guild,
    *,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> str:
    current = snapshotter(guild)
    return str(backup_writer(guild_id, current, backup_dir))


def list_backup_files(guild_id: str, backup_dir: str | Path = "backups") -> dict[str, Any]:
    directory = Path(backup_dir)
    if not directory.exists():
        return ok(guild_id=str(guild_id), backups=[])

    backups = []
    for path in sorted(directory.glob(f"{guild_id}-*.json"), reverse=True):
        entry: dict[str, Any] = {"path": str(path), "name": path.name}
        try:
            document = load_document(path)
            entry["created_at"] = document.get("created_at")
            entry["guild_id"] = str(document.get("guild_id", guild_id))
            entry["backup_version"] = document.get("backup_version")
        except Exception as exc:
            entry["load_error"] = str(exc)
        backups.append(entry)
    return ok(guild_id=str(guild_id), backups=backups)


def show_backup_file(path: str) -> dict[str, Any]:
    try:
        return ok(path=path, document=load_document(path))
    except Exception as exc:
        return exception_response(exc)


def diff_backup_document_vs_live(current: dict[str, Any], backup_document: dict[str, Any]) -> dict[str, Any]:
    blueprint = backup_document.get("blueprint", backup_document)
    plan = build_plan(current, blueprint)
    return ok(
        plan=format_plan(plan),
        summary=plan_summary(plan),
        operations=[operation.__dict__ for operation in plan],
    )


def resolve_category(guild, category_ref: str):
    ref = _clean_ref(category_ref)
    channel = _resolve_by_getter(guild, "get_channel", ref)
    if channel is not None:
        if _is_category(channel):
            return channel
        raise ResolveError(f"Channel {ref} is not a category.")
    return _resolve_by_name(getattr(guild, "categories", []), ref, "category")


def resolve_channel(guild, channel_ref: str, *, include_categories: bool = False):
    ref = _clean_ref(channel_ref)
    channel = _resolve_by_getter(guild, "get_channel", ref)
    if channel is not None:
        if include_categories or not _is_category(channel):
            return channel
        raise ResolveError(f"Channel {ref} is a category; a non-category channel is required.")
    channels = getattr(guild, "channels", [])
    if not include_categories:
        channels = [channel for channel in channels if not _is_category(channel)]
    return _resolve_by_name(channels, ref, "channel")


def resolve_voice_channel(guild, channel_ref: str):
    channel = resolve_channel(guild, channel_ref)
    if not _is_voice_channel(channel):
        raise ResolveError(f"Channel {channel_ref} is not a voice channel.")
    return channel


def resolve_forum_channel(guild, channel_ref: str):
    channel = resolve_channel(guild, channel_ref)
    if not _is_forum_channel(channel):
        raise ResolveError(f"Channel {channel_ref} is not a forum channel.")
    return channel


def resolve_text_channel(guild, channel_ref: str):
    channel = resolve_channel(guild, channel_ref)
    if not _is_text_channel(channel):
        raise ResolveError(f"Channel {channel_ref} is not a text channel.")
    return channel


def resolve_role(guild, role_ref: str):
    ref = _clean_ref(role_ref)
    if ref in {"@everyone", "everyone"}:
        return guild.default_role
    role = _resolve_by_getter(guild, "get_role", ref)
    if role is not None:
        return role
    return _resolve_by_name(getattr(guild, "roles", []), ref, "role")


def resolve_member(guild, member_ref: str):
    ref = _clean_ref(member_ref)
    member = _resolve_by_getter(guild, "get_member", ref)
    if member is not None:
        return member
    members = getattr(guild, "members", [])
    return _resolve_by_name(members, ref, "member")


def list_channels_in_category_result(guild, category_ref: str) -> dict[str, Any]:
    try:
        category = resolve_category(guild, category_ref)
        channels = sorted(getattr(category, "channels", []), key=lambda item: getattr(item, "position", 0))
        return ok(category=snowflake_summary(category), channels=[channel_summary(channel) for channel in channels])
    except Exception as exc:
        return exception_response(exc)


def get_guild_features_result(guild) -> dict[str, Any]:
    return ok(
        guild=snowflake_summary(guild),
        features=sorted(getattr(guild, "features", []) or []),
        premium_tier=getattr(guild, "premium_tier", None),
        premium_subscription_count=getattr(guild, "premium_subscription_count", None),
        community_enabled="COMMUNITY" in (getattr(guild, "features", []) or []),
    )


def get_system_channel_result(guild) -> dict[str, Any]:
    return ok(
        system_channel=channel_summary(getattr(guild, "system_channel", None)),
        system_channel_flags=system_channel_flags(getattr(guild, "system_channel_flags", None)),
        rules_channel=channel_summary(getattr(guild, "rules_channel", None)),
        public_updates_channel=channel_summary(getattr(guild, "public_updates_channel", None)),
        afk_channel=channel_summary(getattr(guild, "afk_channel", None)),
        afk_timeout=getattr(guild, "afk_timeout", None),
    )


async def create_category_in_guild(
    guild,
    guild_id: str,
    *,
    name: str,
    overwrites: list[dict[str, Any]] | None = None,
    position: int | None = None,
    allow_privileged: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        permission_overwrites = build_permission_overwrites(guild, overwrites or [], allow_privileged=allow_privileged)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        payload: dict[str, Any] = {"name": name, "overwrites": permission_overwrites, "reason": ADMIN_REASON}
        if position is not None:
            payload["position"] = int(position)
        category = await guild.create_category(**payload)
        return ok(backup=backup, category=channel_summary(category))
    except Exception as exc:
        return exception_response(exc)


async def delete_category_in_guild(
    guild,
    guild_id: str,
    *,
    category_ref: str,
    allow_delete: bool,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    blocked = require_delete_allowed(allow_delete)
    if blocked:
        return blocked
    try:
        category = resolve_category(guild, category_ref)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        await category.delete(reason=ADMIN_REASON)
        return ok(backup=backup, deleted_category=channel_summary(category))
    except Exception as exc:
        return exception_response(exc)


async def move_channel_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    category_ref: str | None = None,
    position: int | None = None,
    sync_permissions: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        channel = resolve_channel(guild, channel_ref)
        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if category_ref is not None:
            payload["category"] = None if _is_clear_ref(category_ref) else resolve_category(guild, category_ref)
            payload["sync_permissions"] = bool(sync_permissions)
        if position is not None:
            payload["position"] = int(position)
        if len(payload) == 1:
            return error_response("Set category_ref or position to move a channel.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await channel.edit(**payload)
        return ok(backup=backup, channel=channel_summary(updated or channel))
    except Exception as exc:
        return exception_response(exc)


async def rename_channel_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    new_name: str,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        channel = resolve_channel(guild, channel_ref, include_categories=True)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await channel.edit(name=new_name, reason=ADMIN_REASON)
        return ok(backup=backup, channel=channel_summary(updated or channel))
    except Exception as exc:
        return exception_response(exc)


async def create_voice_channel_in_guild(
    guild,
    guild_id: str,
    *,
    name: str,
    category_ref: str | None = None,
    bitrate: int | None = None,
    user_limit: int | None = None,
    overwrites: list[dict[str, Any]] | None = None,
    position: int | None = None,
    allow_privileged: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = {
            "name": name,
            "category": None if category_ref is None else resolve_category(guild, category_ref),
            "overwrites": build_permission_overwrites(guild, overwrites or [], allow_privileged=allow_privileged),
            "reason": ADMIN_REASON,
        }
        if bitrate is not None:
            _validate_bitrate(guild, bitrate)
            payload["bitrate"] = int(bitrate)
        if user_limit is not None:
            payload["user_limit"] = _validate_user_limit(user_limit)
        if position is not None:
            payload["position"] = int(position)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        channel = await guild.create_voice_channel(**payload)
        return ok(backup=backup, channel=channel_summary(channel))
    except Exception as exc:
        return exception_response(exc)


async def set_voice_channel_limit_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    user_limit: int,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        channel = resolve_voice_channel(guild, channel_ref)
        limit = _validate_user_limit(user_limit)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await channel.edit(user_limit=limit, reason=ADMIN_REASON)
        return ok(backup=backup, channel=channel_summary(updated or channel), user_limit=limit)
    except Exception as exc:
        return exception_response(exc)


async def set_voice_channel_bitrate_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    bitrate: int,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        channel = resolve_voice_channel(guild, channel_ref)
        _validate_bitrate(guild, bitrate)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await channel.edit(bitrate=int(bitrate), reason=ADMIN_REASON)
        return ok(backup=backup, channel=channel_summary(updated or channel), bitrate=int(bitrate))
    except Exception as exc:
        return exception_response(exc)


async def set_afk_channel_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str | None = None,
    timeout_seconds: int | None = None,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if channel_ref is not None:
            payload["afk_channel"] = None if _is_clear_ref(channel_ref) else resolve_voice_channel(guild, channel_ref)
        if timeout_seconds is not None:
            payload["afk_timeout"] = int(timeout_seconds)
        if len(payload) == 1:
            return error_response("Set channel_ref or timeout_seconds to change AFK settings.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await guild.edit(**payload)
        return ok(backup=backup, guild=snowflake_summary(updated or guild))
    except Exception as exc:
        return exception_response(exc)


async def edit_role_in_guild(
    guild,
    guild_id: str,
    *,
    role_ref: str,
    name: str | None = None,
    color: str | None = None,
    permissions: list[str] | None = None,
    hoist: bool | None = None,
    mentionable: bool | None = None,
    allow_admin: bool = False,
    allow_privileged: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        role = resolve_role(guild, role_ref)
        _ensure_role_mutable(role)
        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if name is not None:
            payload["name"] = name
        if color is not None:
            payload["colour"] = discord_colour(color)
        if permissions is not None:
            _raise_permission_errors(
                validate_permission_names(
                    permissions,
                    path="permissions",
                    allow_admin=allow_admin,
                    allow_privileged=allow_privileged,
                )
            )
            payload["permissions"] = discord_permissions(permissions)
        if hoist is not None:
            payload["hoist"] = bool(hoist)
        if mentionable is not None:
            payload["mentionable"] = bool(mentionable)
        if len(payload) == 1:
            return error_response("No role fields were provided.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await role.edit(**payload)
        return ok(backup=backup, role=snowflake_summary(updated or role))
    except Exception as exc:
        return exception_response(exc)


async def set_role_position_in_guild(
    guild,
    guild_id: str,
    *,
    role_ref: str,
    position: int,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        role = resolve_role(guild, role_ref)
        _ensure_role_mutable(role)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await role.edit(position=int(position), reason=ADMIN_REASON)
        return ok(backup=backup, role=snowflake_summary(updated or role), position=int(position))
    except Exception as exc:
        return exception_response(exc)


def list_role_members_result(guild, role_ref: str) -> dict[str, Any]:
    try:
        role = resolve_role(guild, role_ref)
        members = sorted(getattr(role, "members", []) or [], key=lambda item: getattr(item, "display_name", getattr(item, "name", "")))
        return ok(
            role=snowflake_summary(role),
            members=[member_summary(member) for member in members],
            count=len(members),
            possibly_incomplete=True,
            note="discord.py only exposes cached role members unless the bot uses member intents.",
        )
    except Exception as exc:
        return exception_response(exc)


def set_default_role_result() -> dict[str, Any]:
    return unsupported_response(
        "Discord does not expose a general bot API for changing the server's default role assignment."
    )


async def restrict_channel_to_role_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    role_ref: str,
    allow_permissions: list[str] | None = None,
    deny_everyone_permissions: list[str] | None = None,
    allow_privileged: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        channel = resolve_channel(guild, channel_ref)
        role = resolve_role(guild, role_ref)
        allow_permissions = allow_permissions or ["view_channel", "read_message_history"]
        deny_everyone_permissions = deny_everyone_permissions or ["view_channel"]
        _raise_permission_errors(
            validate_permission_names(
                allow_permissions,
                path="allow_permissions",
                allow_admin=False,
                allow_privileged=allow_privileged,
            )
            + validate_permission_names(
                deny_everyone_permissions,
                path="deny_everyone_permissions",
                allow_admin=False,
                allow_privileged=True,
            )
        )
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        everyone_overwrite = make_permission_overwrite(allow=[], deny=deny_everyone_permissions)
        role_overwrite = make_permission_overwrite(allow=allow_permissions, deny=[])
        await channel.set_permissions(guild.default_role, overwrite=everyone_overwrite, reason=ADMIN_REASON)
        await channel.set_permissions(role, overwrite=role_overwrite, reason=ADMIN_REASON)
        return ok(backup=backup, channel=channel_summary(channel), role=snowflake_summary(role))
    except Exception as exc:
        return exception_response(exc)


async def sync_channel_to_category_in_guild(
    guild,
    guild_id: str,
    *,
    channel_ref: str,
    category_ref: str | None = None,
    allow_delete: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    blocked = require_delete_allowed(allow_delete)
    if blocked:
        return blocked
    try:
        channel = resolve_channel(guild, channel_ref)
        payload: dict[str, Any] = {"sync_permissions": True, "reason": ADMIN_REASON}
        if category_ref is not None:
            payload["category"] = resolve_category(guild, category_ref)
        elif getattr(channel, "category", None) is None:
            return error_response("Channel has no category. Provide category_ref to move and sync it.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await channel.edit(**payload)
        return ok(backup=backup, channel=channel_summary(updated or channel))
    except Exception as exc:
        return exception_response(exc)


async def copy_channel_overwrites_in_guild(
    guild,
    guild_id: str,
    *,
    source_channel_ref: str,
    target_channel_ref: str,
    allow_delete: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    blocked = require_delete_allowed(allow_delete)
    if blocked:
        return blocked
    try:
        source = resolve_channel(guild, source_channel_ref, include_categories=True)
        target = resolve_channel(guild, target_channel_ref, include_categories=True)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await target.edit(overwrites=getattr(source, "overwrites", {}), reason=ADMIN_REASON)
        return ok(backup=backup, source=channel_summary(source), target=channel_summary(updated or target))
    except Exception as exc:
        return exception_response(exc)


def validate_overwrites_result(
    guild,
    overwrites: list[dict[str, Any]] | None,
    *,
    allow_privileged: bool = False,
) -> dict[str, Any]:
    try:
        return validate_overwrite_specs(guild, overwrites or [], allow_privileged=allow_privileged)
    except Exception as exc:
        return exception_response(exc)


async def create_forum_channel_in_guild(
    guild,
    guild_id: str,
    *,
    name: str,
    category_ref: str | None = None,
    topic: str | None = None,
    tags: list[dict[str, Any]] | None = None,
    overwrites: list[dict[str, Any]] | None = None,
    allow_privileged: bool = False,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = {
            "name": name,
            "category": None if category_ref is None else resolve_category(guild, category_ref),
            "overwrites": build_permission_overwrites(guild, overwrites or [], allow_privileged=allow_privileged),
            "reason": ADMIN_REASON,
        }
        if topic is not None:
            payload["topic"] = topic
        if tags is not None:
            payload["available_tags"] = forum_tags_from_specs(tags)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        channel = await guild.create_forum(**payload)
        return ok(backup=backup, channel=channel_summary(channel))
    except Exception as exc:
        return exception_response(exc)


async def set_forum_tags_in_guild(
    guild,
    guild_id: str,
    *,
    forum_ref: str,
    tags: list[dict[str, Any]],
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        forum = resolve_forum_channel(guild, forum_ref)
        tag_objects = forum_tags_from_specs(tags)
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await forum.edit(available_tags=tag_objects, reason=ADMIN_REASON)
        forum = updated or forum
        return ok(backup=backup, forum=channel_summary(forum), tags=[serialize_forum_tag(tag) for tag in getattr(forum, "available_tags", tag_objects)])
    except Exception as exc:
        return exception_response(exc)


def get_forum_tags_result(guild, forum_ref: str) -> dict[str, Any]:
    try:
        forum = resolve_forum_channel(guild, forum_ref)
        return ok(forum=channel_summary(forum), tags=[serialize_forum_tag(tag) for tag in getattr(forum, "available_tags", [])])
    except Exception as exc:
        return exception_response(exc)


async def edit_guild_settings_in_guild(
    guild,
    guild_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    default_notifications: str | None = None,
    verification_level: str | None = None,
    explicit_content_filter: str | None = None,
    preferred_locale: str | None = None,
    system_channel_ref: str | None = None,
    rules_channel_ref: str | None = None,
    public_updates_channel_ref: str | None = None,
    premium_progress_bar_enabled: bool | None = None,
    invites_disabled: bool | None = None,
    raid_alerts_disabled: bool | None = None,
    system_channel_flags: dict[str, bool] | None = None,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        import discord

        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if default_notifications is not None:
            payload["default_notifications"] = enum_value(discord.NotificationLevel, default_notifications, "default_notifications")
        if verification_level is not None:
            payload["verification_level"] = enum_value(discord.VerificationLevel, verification_level, "verification_level")
        if explicit_content_filter is not None:
            payload["explicit_content_filter"] = enum_value(discord.ContentFilter, explicit_content_filter, "explicit_content_filter")
        if preferred_locale is not None:
            payload["preferred_locale"] = discord.Locale(preferred_locale)
        if system_channel_ref is not None:
            payload["system_channel"] = None if _is_clear_ref(system_channel_ref) else resolve_text_channel(guild, system_channel_ref)
        if rules_channel_ref is not None:
            payload["rules_channel"] = None if _is_clear_ref(rules_channel_ref) else resolve_text_channel(guild, rules_channel_ref)
        if public_updates_channel_ref is not None:
            payload["public_updates_channel"] = None if _is_clear_ref(public_updates_channel_ref) else resolve_text_channel(guild, public_updates_channel_ref)
        if premium_progress_bar_enabled is not None:
            payload["premium_progress_bar_enabled"] = bool(premium_progress_bar_enabled)
        if invites_disabled is not None:
            payload["invites_disabled"] = bool(invites_disabled)
        if raid_alerts_disabled is not None:
            payload["raid_alerts_disabled"] = bool(raid_alerts_disabled)
        if system_channel_flags is not None:
            payload["system_channel_flags"] = updated_system_channel_flags(guild, system_channel_flags)
        if len(payload) == 1:
            return error_response("No guild settings were provided.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        updated = await guild.edit(**payload)
        return ok(backup=backup, guild=snowflake_summary(updated or guild))
    except Exception as exc:
        return exception_response(exc)


async def get_welcome_screen_result(guild) -> dict[str, Any]:
    try:
        screen = await guild.welcome_screen()
        return ok(welcome_screen=serialize_welcome_screen(screen))
    except Exception as exc:
        return exception_response(exc)


async def edit_welcome_screen_in_guild(
    guild,
    guild_id: str,
    *,
    description: str | None = None,
    enabled: bool | None = None,
    welcome_channels: list[dict[str, Any]] | None = None,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if description is not None:
            payload["description"] = description
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if welcome_channels is not None:
            payload["welcome_channels"] = welcome_channels_from_specs(guild, welcome_channels)
        if len(payload) == 1:
            return error_response("No welcome screen fields were provided.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        screen = await guild.edit_welcome_screen(**payload)
        return ok(backup=backup, welcome_screen=serialize_welcome_screen(screen))
    except Exception as exc:
        return exception_response(exc)


async def get_onboarding_result(guild) -> dict[str, Any]:
    try:
        onboarding = await guild.onboarding()
        return ok(onboarding=serialize_onboarding(onboarding))
    except Exception as exc:
        return exception_response(exc)


async def edit_onboarding_in_guild(
    guild,
    guild_id: str,
    *,
    prompts: list[dict[str, Any]] | None = None,
    default_channels: list[str] | None = None,
    enabled: bool | None = None,
    mode: str | None = None,
    backup_dir: str | Path = "backups",
    backup_writer: BackupWriter = write_backup,
    snapshotter: Snapshotter = serialize_guild,
) -> dict[str, Any]:
    try:
        import discord

        payload: dict[str, Any] = {"reason": ADMIN_REASON}
        if prompts is not None:
            payload["prompts"] = onboarding_prompts_from_specs(guild, prompts)
        if default_channels is not None:
            payload["default_channels"] = [resolve_channel(guild, channel_ref) for channel_ref in default_channels]
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if mode is not None:
            payload["mode"] = enum_value(discord.OnboardingMode, mode, "mode")
        if len(payload) == 1:
            return error_response("No onboarding fields were provided.")
        backup = write_pre_mutation_backup(
            guild_id,
            guild,
            backup_dir=backup_dir,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )
        onboarding = await guild.edit_onboarding(**payload)
        return ok(backup=backup, onboarding=serialize_onboarding(onboarding))
    except Exception as exc:
        return exception_response(exc)


def get_new_member_welcome_result() -> dict[str, Any]:
    return unsupported_response(
        "New Member Welcome is not exposed as a general bot-manageable Discord API surface. Use get_welcome_screen or get_onboarding for supported guild entry settings."
    )


def validate_permission_names(
    permission_names: list[str],
    *,
    path: str,
    allow_admin: bool,
    allow_privileged: bool,
) -> list[dict[str, str]]:
    messages = []
    for index, raw_permission in enumerate(permission_names or []):
        permission = normalize_permission(raw_permission)
        permission_path = f"{path}[{index}]"
        if permission not in DISCORD_PERMISSIONS:
            messages.append({"severity": "error", "path": permission_path, "message": f"Unknown Discord permission: {raw_permission}"})
        if permission in ADMIN_PERMISSIONS and not allow_admin:
            messages.append({"severity": "error", "path": permission_path, "message": "Administrator permission is blocked unless allow_admin=True."})
        if permission in PRIVILEGED_PERMISSIONS and permission not in ADMIN_PERMISSIONS and not allow_privileged:
            messages.append({"severity": "error", "path": permission_path, "message": f"Privileged permission '{permission}' is blocked unless allow_privileged=True."})
    return messages


def validate_overwrite_specs(
    guild,
    overwrites: list[dict[str, Any]],
    *,
    allow_privileged: bool = False,
) -> dict[str, Any]:
    messages: list[dict[str, str]] = []
    normalized = []
    if not isinstance(overwrites, list):
        return error_response("Overwrites must be a list.")

    for index, overwrite in enumerate(overwrites):
        path = f"overwrites[{index}]"
        if not isinstance(overwrite, dict):
            messages.append({"severity": "error", "path": path, "message": "Overwrite must be an object."})
            continue
        target = overwrite.get("target") or overwrite.get("role")
        target_type = str(overwrite.get("type", "role")).lower()
        if not isinstance(target, str) or not target.strip():
            messages.append({"severity": "error", "path": f"{path}.target", "message": "Overwrite target is required."})
            continue
        try:
            resolved = _resolve_overwrite_target(guild, target, target_type)
        except ResolveError as exc:
            messages.append({"severity": "error", "path": f"{path}.target", "message": str(exc)})
            resolved = None

        allow = [normalize_permission(permission) for permission in overwrite.get("allow", []) or []]
        deny = [normalize_permission(permission) for permission in overwrite.get("deny", []) or []]
        messages.extend(
            validate_permission_names(
                allow,
                path=f"{path}.allow",
                allow_admin=False,
                allow_privileged=allow_privileged,
            )
        )
        messages.extend(
            validate_permission_names(
                deny,
                path=f"{path}.deny",
                allow_admin=False,
                allow_privileged=True,
            )
        )
        normalized.append(
            {
                "target": target,
                "type": "member" if target_type == "member" else "role",
                "target_id": str(getattr(resolved, "id", "")) if resolved is not None else None,
                "allow": sorted(set(allow)),
                "deny": sorted(set(deny)),
            }
        )

    valid = not any(message["severity"] == "error" for message in messages)
    return {"ok": valid, "messages": messages, "normalized": normalized, "valid": valid}


def build_permission_overwrites(
    guild,
    overwrites: list[dict[str, Any]],
    *,
    allow_privileged: bool = False,
):
    validation = validate_overwrite_specs(guild, overwrites, allow_privileged=allow_privileged)
    if not validation.get("ok") or not validation.get("valid"):
        _raise_permission_errors(validation.get("messages", [{"message": validation.get("error", "Invalid overwrites.")}]))

    result = {}
    for overwrite in overwrites or []:
        target_name = overwrite.get("target") or overwrite.get("role")
        target_type = str(overwrite.get("type", "role")).lower()
        target = _resolve_overwrite_target(guild, target_name, target_type)
        result[target] = make_permission_overwrite(
            allow=overwrite.get("allow", []) or [],
            deny=overwrite.get("deny", []) or [],
        )
    return result


def make_permission_overwrite(*, allow: list[str], deny: list[str]):
    import discord

    overwrite = discord.PermissionOverwrite()
    for raw_name in allow or []:
        name = normalize_permission(raw_name)
        if hasattr(overwrite, name):
            setattr(overwrite, name, True)
    for raw_name in deny or []:
        name = normalize_permission(raw_name)
        if hasattr(overwrite, name):
            setattr(overwrite, name, False)
    return overwrite


def discord_permissions(permission_names: list[str]):
    import discord

    permissions = discord.Permissions.none()
    for raw_name in permission_names or []:
        name = normalize_permission(raw_name)
        if hasattr(permissions, name):
            setattr(permissions, name, True)
    return permissions


def discord_colour(value: str):
    import discord

    return discord.Colour(int(str(value).strip().lstrip("#"), 16))


def forum_tags_from_specs(tags: list[dict[str, Any]]):
    import discord

    if not isinstance(tags, list):
        raise ValueError("tags must be a list.")
    result = []
    for index, tag in enumerate(tags):
        if not isinstance(tag, dict):
            raise ValueError(f"tags[{index}] must be an object.")
        name = tag.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"tags[{index}].name is required.")
        result.append(
            discord.ForumTag(
                name=name.strip(),
                emoji=tag.get("emoji"),
                moderated=bool(tag.get("moderated", False)),
            )
        )
    return result


def welcome_channels_from_specs(guild, channel_specs: list[dict[str, Any]]):
    import discord

    if not isinstance(channel_specs, list):
        raise ValueError("welcome_channels must be a list.")
    result = []
    for index, spec in enumerate(channel_specs):
        if not isinstance(spec, dict):
            raise ValueError(f"welcome_channels[{index}] must be an object.")
        channel_ref = spec.get("channel") or spec.get("channel_ref") or spec.get("channel_id")
        if not isinstance(channel_ref, str) or not channel_ref.strip():
            raise ValueError(f"welcome_channels[{index}].channel is required.")
        description = spec.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"welcome_channels[{index}].description is required.")
        result.append(
            discord.WelcomeChannel(
                channel=resolve_channel(guild, channel_ref),
                description=description,
                emoji=spec.get("emoji"),
            )
        )
    return result


def onboarding_prompts_from_specs(guild, prompts: list[dict[str, Any]]):
    import discord

    if not isinstance(prompts, list):
        raise ValueError("prompts must be a list.")
    result = []
    for index, prompt in enumerate(prompts):
        if not isinstance(prompt, dict):
            raise ValueError(f"prompts[{index}] must be an object.")
        title = prompt.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"prompts[{index}].title is required.")
        options = [onboarding_option_from_spec(guild, option, f"prompts[{index}].options[{option_index}]") for option_index, option in enumerate(prompt.get("options", []) or [])]
        if not options:
            raise ValueError(f"prompts[{index}].options must contain at least one option.")
        result.append(
            discord.OnboardingPrompt(
                type=enum_value(discord.OnboardingPromptType, prompt.get("type", "multiple_choice"), f"prompts[{index}].type"),
                title=title,
                options=options,
                single_select=bool(prompt.get("single_select", True)),
                required=bool(prompt.get("required", True)),
                in_onboarding=bool(prompt.get("in_onboarding", True)),
            )
        )
    return result


def onboarding_option_from_spec(guild, spec: dict[str, Any], path: str):
    import discord

    if not isinstance(spec, dict):
        raise ValueError(f"{path} must be an object.")
    title = spec.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{path}.title is required.")
    kwargs: dict[str, Any] = {"title": title}
    if spec.get("description") is not None:
        kwargs["description"] = spec.get("description")
    if spec.get("emoji") is not None:
        kwargs["emoji"] = spec.get("emoji")
    if spec.get("channels") is not None:
        kwargs["channels"] = [resolve_channel(guild, channel_ref) for channel_ref in spec.get("channels", [])]
    if spec.get("roles") is not None:
        kwargs["roles"] = [resolve_role(guild, role_ref) for role_ref in spec.get("roles", [])]
    return discord.OnboardingPromptOption(**kwargs)


def enum_value(enum_cls, raw_value: str, field_name: str):
    if not isinstance(raw_value, str):
        raise ValueError(f"{field_name} must be a string.")
    value = raw_value.strip()
    if hasattr(enum_cls, value):
        return getattr(enum_cls, value)
    for item in enum_cls:
        if item.name == value or str(getattr(item, "value", "")) == value:
            return item
    valid = ", ".join(item.name for item in enum_cls)
    raise ValueError(f"{field_name} must be one of: {valid}.")


def updated_system_channel_flags(guild, values: dict[str, bool]):
    flags = getattr(guild, "system_channel_flags", None)
    if flags is None:
        raise ValueError("Guild does not expose system channel flags.")
    for name, value in values.items():
        if not hasattr(flags, name):
            raise ValueError(f"Unknown system channel flag: {name}")
        setattr(flags, name, bool(value))
    return flags


def system_channel_flags(flags) -> dict[str, bool]:
    if flags is None:
        return {}
    result = {}
    for name in getattr(flags, "VALID_FLAGS", {}):
        try:
            result[name] = bool(getattr(flags, name))
        except Exception:
            pass
    return result


def snowflake_summary(item) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "id": str(getattr(item, "id", "")),
        "name": getattr(item, "name", None),
        "position": getattr(item, "position", None),
    }


def member_summary(member) -> dict[str, Any]:
    return {
        "id": str(getattr(member, "id", "")),
        "name": getattr(member, "name", None),
        "display_name": getattr(member, "display_name", None),
        "bot": bool(getattr(member, "bot", False)),
    }


def channel_summary(channel) -> dict[str, Any] | None:
    if channel is None:
        return None
    return {
        **snowflake_summary(channel),
        "type": channel_type(channel),
        "category_id": str(getattr(getattr(channel, "category", None), "id", "")) if getattr(channel, "category", None) is not None else None,
        "bitrate": getattr(channel, "bitrate", None),
        "user_limit": getattr(channel, "user_limit", None),
    }


def channel_type(channel) -> str:
    name = channel.__class__.__name__
    if name == "CategoryChannel":
        return "category"
    if name == "VoiceChannel":
        return "voice"
    if name == "StageChannel":
        return "stage"
    if name == "ForumChannel":
        return "forum"
    if name == "TextChannel":
        return "text"
    return name.lower()


def serialized_channel_document(guild, channel) -> dict[str, Any]:
    return serialize_channel(guild, channel)


def serialized_overwrites_document(guild, channel) -> list[dict[str, Any]]:
    return serialize_overwrites(guild, getattr(channel, "overwrites", {}))


def _raise_permission_errors(messages: list[dict[str, str]]) -> None:
    errors = [message for message in messages if message.get("severity", "error") == "error"]
    if errors:
        raise ValueError("; ".join(f"{message.get('path')}: {message.get('message')}" for message in errors))


def _resolve_overwrite_target(guild, target_name: str, target_type: str):
    if target_type == "member":
        return resolve_member(guild, target_name)
    return resolve_role(guild, target_name)


def _ensure_role_mutable(role) -> None:
    if getattr(role, "managed", False):
        raise ValueError(f"Role {role.name} is managed by an integration and cannot be edited.")
    if getattr(role, "is_default", lambda: False)():
        raise ValueError("@everyone cannot be edited with role mutation tools.")


def _validate_user_limit(user_limit: int) -> int:
    value = int(user_limit)
    if value < 0 or value > 99:
        raise ValueError("user_limit must be between 0 and 99.")
    return value


def _validate_bitrate(guild, bitrate: int) -> None:
    value = int(bitrate)
    if value <= 0:
        raise ValueError("bitrate must be greater than zero.")
    limit = getattr(guild, "bitrate_limit", None)
    if limit is not None and value > int(limit):
        raise ValueError(f"bitrate exceeds this guild's limit of {limit}.")


def _resolve_by_getter(parent, getter_name: str, ref: str):
    if not ref.isdigit():
        return None
    getter = getattr(parent, getter_name, None)
    if getter is None:
        return None
    try:
        return getter(int(ref))
    except (TypeError, ValueError):
        return None


def _resolve_by_name(items, ref: str, kind: str):
    collection = list(items or [])
    exact = [item for item in collection if str(getattr(item, "id", "")) == ref or getattr(item, "name", None) == ref]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise ResolveError(f"Multiple {kind}s match {ref!r}; use an ID.")
    folded = [item for item in collection if str(getattr(item, "name", "")).casefold() == ref.casefold()]
    if len(folded) == 1:
        return folded[0]
    if len(folded) > 1:
        raise ResolveError(f"Multiple {kind}s match {ref!r}; use an ID.")
    raise ResolveError(f"No {kind} matches {ref!r}.")


def _clean_ref(ref: str) -> str:
    if not isinstance(ref, str) or not ref.strip():
        raise ResolveError("Reference must be a non-empty string.")
    return ref.strip()


def _is_clear_ref(ref: str) -> bool:
    return str(ref).strip().lower() in {"", "none", "null", "top", "top_level", "top-level"}


def _is_category(channel) -> bool:
    return channel.__class__.__name__ == "CategoryChannel"


def _is_voice_channel(channel) -> bool:
    return channel.__class__.__name__ == "VoiceChannel"


def _is_forum_channel(channel) -> bool:
    return channel.__class__.__name__ == "ForumChannel"


def _is_text_channel(channel) -> bool:
    return channel.__class__.__name__ == "TextChannel"
